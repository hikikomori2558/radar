"""Async enrichment: UniProt REST (human), AlphaFold DB, RCSB PDB, CIViC
GraphQL — all cached in the ``api_cache`` SQLite table with a TTL, so a
cohort analysed once never re-downloads the same annotations and an offline
VM still serves previously fetched knowledge (the UI degrades gracefully).
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

import httpx

from . import database as db

UNIPROT_SEARCH = "https://rest.uniprot.org/uniprotkb/search"
ALPHAFOLD_API = "https://alphafold.ebi.ac.uk/api/prediction/{acc}"
RCSB_SEARCH = "https://search.rcsb.org/rcsbsearch/v2/query"
CIVIC_GRAPHQL = "https://civicdb.org/api/graphql"
CACHE_TTL_DAYS = 7
REF_ORGANISM_ID = 9606  # Homo sapiens


def _location_value(loc: dict) -> str:
    """UniProt subcellular location: {'location': {'value': ...}} (a dict,
    not a list, despite the field name)."""
    inner = loc.get("location") or {}
    if isinstance(inner, dict):
        return inner.get("value", "")
    if isinstance(inner, list) and inner:
        first = inner[0]
        return first.get("value", "") if isinstance(first, dict) else str(first)
    return ""


class EnrichmentClient:
    def __init__(self, structures_dir: Path, concurrency: int = 4, log=None):
        self.structures_dir = structures_dir
        self.structures_dir.mkdir(parents=True, exist_ok=True)
        self.log = log or (lambda msg, level="info": None)
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=True,
            headers={"User-Agent": "OncoCoreWorkbench/1.0"},
            limits=httpx.Limits(max_connections=concurrency))
        self.semaphore = asyncio.Semaphore(concurrency)

    async def close(self) -> None:
        await self.client.aclose()

    # ------------------------------------------------------------- cache
    @staticmethod
    def _cache_get(conn, url: str) -> Optional[str]:
        row = conn.execute("SELECT body, cached_at FROM api_cache WHERE url=?",
                           (url,)).fetchone()
        if row is None:
            return None
        cached_at = datetime.fromisoformat(row["cached_at"])
        if datetime.now(timezone.utc) - cached_at > timedelta(days=CACHE_TTL_DAYS):
            return None
        return row["body"]

    @staticmethod
    def _cache_put(conn, url: str, body: str, kind: str) -> None:
        conn.execute(
            "INSERT INTO api_cache (url, body, kind, cached_at) VALUES (?,?,?,?) "
            "ON CONFLICT(url) DO UPDATE SET body=excluded.body, "
            "cached_at=excluded.cached_at",
            (url, body, kind, datetime.now(timezone.utc).isoformat(timespec="seconds")))
        conn.commit()

    async def _get_json(self, url: str, params: dict | None = None,
                        conn=None, kind: str = "json") -> Optional[dict]:
        from urllib.parse import urlencode
        cache_key = url + ("?" + urlencode(sorted((params or {}).items()))
                           if params else "")
        cached = self._cache_get(conn, cache_key) if conn is not None else None
        if cached is not None:
            try:
                return json.loads(cached)
            except json.JSONDecodeError:
                pass
        try:
            async with self.semaphore:
                resp = await self.client.get(url, params=params)
            if resp.status_code == 404:
                if conn is not None:
                    self._cache_put(conn, cache_key, json.dumps({"_empty": True}), kind)
                return None
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            self.log(f"enrichment fetch failed {url[:110]}: {exc}", "warn")
            return None
        if conn is not None:
            self._cache_put(conn, cache_key, json.dumps(data), kind)
        return data

    async def _post_json(self, url: str, payload: dict, conn=None,
                         kind: str = "json") -> Optional[dict]:
        """POST JSON with the same api_cache treatment (CIViC GraphQL)."""
        from urllib.parse import urlencode
        cache_key = url + "::" + urlencode(sorted(
            {"q": json.dumps(payload, sort_keys=True, default=str)}.items()))
        cached = self._cache_get(conn, cache_key) if conn is not None else None
        if cached is not None:
            try:
                return json.loads(cached)
            except json.JSONDecodeError:
                pass
        try:
            async with self.semaphore:
                resp = await self.client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, json.JSONDecodeError, ValueError) as exc:
            self.log(f"enrichment POST failed {url[:110]}: {exc}", "warn")
            return None
        if conn is not None:
            self._cache_put(conn, cache_key, json.dumps(data), kind)
        return data

    # ------------------------------------------------------------ uniprot
    async def uniprot_for_gene(self, gene_symbol: str, conn=None) -> Optional[dict]:
        """Look up the human gene product in reviewed UniProtKB.

        MANDATORY: returns the canonical ``sequence`` — the WT -> Mutant
        protein assembly depends on it.
        """
        query = {
            "query": (f"gene_exact:{gene_symbol} AND organism_id:{REF_ORGANISM_ID}"
                      " AND reviewed:true"),
            "format": "json", "size": "3",
            "fields": ("accession,id,protein_name,gene_names,go,cc_function,"
                       "cc_subcellular_location,xref_pfam,xref_interpro,"
                       "xref_pdb,sequence"),
        }
        data = await self._get_json(UNIPROT_SEARCH, params=query, conn=conn)
        if not data:
            return None
        results = data.get("results", [])
        if not results:
            return None
        entry = results[0]
        go_terms = []
        for g in entry.get("go", []) or []:
            go_terms.append({"id": g.get("id"), "name": g.get("name", ""),
                             "category": (g.get("category") or "").split(":")[-1]})
        pfam, interpro = [], []
        for x in entry.get("uniProtKBCrossReferences", []) or []:
            if x.get("database") == "Pfam":
                pfam.append(x.get("id"))
            elif x.get("database") == "InterPro":
                interpro.append(x.get("id"))
        pdb_xrefs = [x.get("id") for x in entry.get("uniProtKBCrossReferences", [])
                     if x.get("database") == "PDB"]
        sequence = (entry.get("sequence") or {}).get("value") or ""
        return {
            "accession": entry.get("primaryAccession"),
            "name": entry.get("uniProtkbId"),
            "protein_name": ((((entry.get("proteinDescription") or {})
                               .get("recommendedName") or {})
                              .get("fullName") or {}).get("value"))
            or gene_symbol,
            "gene": gene_symbol,
            "function": "\n".join(
                ((t.get("texts") or [{}])[0].get("value") or "")
                for t in entry.get("comments", [])
                if t.get("commentType") == "FUNCTION"),
            "subcellular": "\n".join(
                _location_value(loc)
                for c in entry.get("comments", [])
                if c.get("commentType") == "SUBCELLULAR LOCATION"
                for loc in c.get("subcellularLocations", [])[:1]),
            "go": go_terms[:30], "pfam": pfam[:12], "interpro": interpro[:12],
            "pdb_xrefs": pdb_xrefs[:12],
            "length": entry.get("sequence", {}).get("length"),
            "mass": entry.get("sequence", {}).get("molWeight"),
            "sequence": sequence,
        }

    # ---------------------------------------------------------- alphafold
    async def alphafold_structure(self, uniprot_acc: str, conn=None
                                  ) -> Optional[dict]:
        """Fetch AlphaFold DB model metadata + cache the mmCIF locally."""
        if not uniprot_acc:
            return None
        url = ALPHAFOLD_API.format(acc=uniprot_acc)
        data = await self._get_json(url, conn=conn)
        if not isinstance(data, list) or not data:
            return None
        model = data[0]
        if not isinstance(model, dict):
            return None
        local_path = self.structures_dir / f"AF-{uniprot_acc}.cif"
        if not local_path.exists():
            cif_url = model.get("cifUrl") or f"https://alphafold.ebi.ac.uk/files/AF-{uniprot_acc}-model_v4.cif"
            try:
                async with self.semaphore:
                    resp = await self.client.get(cif_url)
                resp.raise_for_status()
                local_path.write_bytes(resp.content)
            except httpx.HTTPError as exc:
                self.log(f"AlphaFold cif fetch failed {uniprot_acc}: {exc}", "warn")
                return {"model_id": model.get("entryId", uniprot_acc),
                        "url": cif_url, "local": None,
                        "plddt": model.get("plddt"),
                        "resolution": model.get("resolution")}
        return {"model_id": model.get("entryId", uniprot_acc),
                "url": model.get("cifUrl", ""),
                "local": str(local_path),
                "plddt": model.get("plddt"),  # mean pLDDT if provided by API
                "resolution": model.get("resolution")}

    # ---------------------------------------------------------------- pdb
    async def pdb_entries_for_uniprot(self, uniprot_acc: str, conn=None
                                      ) -> List[dict]:
        if not uniprot_acc:
            return []
        query = {
            "query": {
                "type": "terminal", "service": "text",
                "parameters": {
                    "attribute": "rcsb_polymer_entity_container_identifiers."
                                 "reference_sequence_identifiers.database_accession",
                    "operator": "exact_match", "value": uniprot_acc},
            },
            "request_options": {"paginate": {"start": 0, "rows": 10},
                                "results_verbosity": "verbose"},
            "return_type": "polymer_entity",
        }
        cached = self._cache_get(conn, RCSB_SEARCH + "?" + uniprot_acc) \
            if conn is not None else None
        if cached is not None:
            try:
                return json.loads(cached)
            except json.JSONDecodeError:
                pass
        try:
            async with self.semaphore:
                resp = await self.client.post(RCSB_SEARCH, json=query)
            if resp.status_code == 204:
                entries = []
            else:
                resp.raise_for_status()
                payload = resp.json()
                entries = [
                    {"id": hit.get("identifier", ""),
                     "score": hit.get("score", 0),
                     "entry_id": hit.get("identifier", "").split("_")[0]}
                    for hit in payload.get("result_set", [])[:10]
                ]
        except httpx.HTTPError as exc:
            self.log(f"PDB search failed {uniprot_acc}: {exc}", "warn")
            return []
        if conn is not None:
            self._cache_put(conn, RCSB_SEARCH + "?" + uniprot_acc,
                            json.dumps(entries), "pdb_search")
        return entries

    # -------------------------------------------------------------- civic
    CIVIC_QUERY = """
    query GeneVariants($gene: String!) {
      gene(name: $gene) {
        name
        variants(first: 8) {
          nodes {
            name
            evidenceItems(first: 6, status: accepted) {
              nodes {
                id
                evidenceType { name }
                evidenceLevel
                evidenceDirection
                evidenceRating
                significance
                disease { name }
                therapies { name }
                molecularProfileName
                source { citation }
              }
            }
          }
        }
      }
    }
    """

    async def civic_for_gene_variant(self, gene: str, variant_label: str = "",
                                     conn=None) -> dict:
        """CIViC GraphQL evidence lookup; soft-offline safe.

        Returns ``{"items": [...], "offline": bool}`` — ``offline`` is True
        (with an empty item list) whenever the API is unreachable or the gene
        has no CIViC entry, so the UI degrades gracefully.
        """
        if not gene:
            return {"items": [], "offline": True}
        data = await self._post_json(CIVIC_GRAPHQL,
                                     {"query": self.CIVIC_QUERY,
                                      "variables": {"gene": gene}},
                                     conn=conn, kind="civic")
        if not data:
            return {"items": [], "offline": True}
        gene_node = (data.get("data") or {}).get("gene") or {}
        items: List[dict] = []
        for var in (gene_node.get("variants") or {}).get("nodes", []) or []:
            vname = var.get("name", "")
            for ev in ((var.get("evidenceItems") or {}).get("nodes", []) or []):
                items.append({
                    "gene": gene,
                    "variant": vname,
                    "evidence_id": ev.get("id"),
                    "evidence_type": (ev.get("evidenceType") or {}).get("name"),
                    "evidence_level": ev.get("evidenceLevel"),
                    "evidence_direction": ev.get("evidenceDirection"),
                    "significance": ev.get("significance"),
                    "disease": ((ev.get("disease") or {}) or {}).get("name", ""),
                    "therapies": [t.get("name") for t in
                                  (ev.get("therapies") or {}).get("items", []) or []]
                    or [t.get("name") for t in (ev.get("therapies") or []) or []],
                    "molecular_profile": ev.get("molecularProfileName"),
                    "citation": ((ev.get("source") or {}) or {}).get("citation", ""),
                })
        return {"items": items[:40], "offline": False}


async def enrich_proteins(db_path: Path, structures_dir: Path,
                          protein_ids: List[int], log=None,
                          do_alphafold: bool = False) -> dict:
    """Fetch UniProt (+AlphaFold/PDB/CIViC) for the given protein row ids."""
    client = EnrichmentClient(structures_dir, log=log)
    stats = {"uniprot": 0, "alphafold": 0, "pdb": 0, "civic": 0, "errors": 0}
    try:
        with db.get_db(db_path) as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, gene, mutation_label FROM proteins WHERE id IN "
                f"({','.join('?' * len(protein_ids))})", protein_ids)]
            for row in rows:
                # per-protein fault tolerance: one bad entry must not kill
                # the whole enrichment stage
                try:
                    gene = row["gene"]
                    uni = await client.uniprot_for_gene(gene, conn=conn)
                    await asyncio.sleep(0.05)  # be polite to the public APIs
                    if uni is None:
                        continue
                    stats["uniprot"] += 1
                    af = None
                    if do_alphafold:
                        af = await client.alphafold_structure(uni["accession"],
                                                              conn=conn)
                        if af:
                            stats["alphafold"] += 1
                        await asyncio.sleep(0.05)
                    pdb_entries = await client.pdb_entries_for_uniprot(
                        uni["accession"], conn=conn)
                    if pdb_entries:
                        stats["pdb"] += 1
                    civic = await client.civic_for_gene_variant(
                        gene, row.get("mutation_label") or "", conn=conn)
                    if not civic.get("offline") and civic.get("items"):
                        stats["civic"] += 1
                    conn.execute(
                        "UPDATE proteins SET uniprot_acc=?, uniprot_json=?, "
                        "af_model_id=?, structure_path=?, pdb_entries=?, "
                        "civic_json=? WHERE id=?",
                        (uni["accession"], json.dumps(uni),
                         (af or {}).get("model_id"), (af or {}).get("local"),
                         json.dumps(pdb_entries),
                         json.dumps(civic, ensure_ascii=False), row["id"]))
                    conn.commit()
                except Exception as exc:  # noqa: BLE001
                    stats["errors"] += 1
                    if log:
                        log(f"enrichment failed for {row.get('gene')}: {exc}",
                            "warn")
    finally:
        await client.close()
    return stats
