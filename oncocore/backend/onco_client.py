"""Pan-oncological data client: cBioPortal REST + NCI GDC/TCGA + local files.

Channel 1 (primary): cBioPortal REST API ``https://www.cbioportal.org/api``.
Channel 2 (fallback): NCI GDC ``https://api.gdc.cancer.gov``.
Channel 3 (offline): deterministic built-in reference pan-cancer cohort of
24 realistic clinico-genomic profiles — used by the ``pancancer_reference``
preset so the app is always demonstrable without network access.

Also provides patient-file parsers: VCF (.vcf/.vcf.gz), TCGA/cBioPortal MAF
and free-text manual alterations (HGVS / CNV / fusion / global markers).
"""
from __future__ import annotations

import asyncio
import gzip
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

CBIO_BASE = "https://www.cbioportal.org/api"
GDC_BASE = "https://api.gdc.cancer.gov"

RETRYABLE = {429, 500, 502, 503, 504}


class OncoClientError(Exception):
    pass


# ---------------------------------------------------------------------------
# Async client (semaphore + retry, pattern inherited from the NCBI client)
# ---------------------------------------------------------------------------
class OncoClient:
    def __init__(self, cbioportal_token: str = "", gdc_token: str = "",
                 concurrency: int = 3, log=None):
        self.cbioportal_token = cbioportal_token
        self.gdc_token = gdc_token
        self.log = log or (lambda msg, level="info": None)
        self.semaphore = asyncio.Semaphore(max(1, concurrency))
        headers = {
            "User-Agent": "OncoCoreWorkbench/1.0 (pan-cancer genomics workbench)",
            "Accept": "application/json",
        }
        if cbioportal_token:
            headers["Authorization"] = f"Bearer {cbioportal_token}"
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=20.0),
                                        headers=headers, follow_redirects=True,
                                        limits=httpx.Limits(max_connections=8))

    async def close(self) -> None:
        await self.client.aclose()

    # ------------------------------------------------------------ plumbing
    async def _get(self, url: str, *, max_retries: int = 6, **kwargs) -> httpx.Response:
        delay = 1.5
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            try:
                async with self.semaphore:
                    resp = await self.client.get(url, **kwargs)
                if resp.status_code in RETRYABLE:
                    last_exc = OncoClientError(f"HTTP {resp.status_code} for {url}")
                    self.log(f"HTTP {resp.status_code} on {url[:120]} — retry in "
                             f"{delay:.1f}s", "warn")
                else:
                    return resp
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                self.log(f"network error ({type(exc).__name__}) — retry in {delay:.1f}s",
                         "warn")
            await asyncio.sleep(delay)
            delay = min(delay * 1.8, 45.0)
        raise OncoClientError(f"giving up on {url[:160]}: {last_exc}")

    async def _post(self, url: str, payload: dict, *, max_retries: int = 5,
                    **kwargs) -> httpx.Response:
        delay = 1.5
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            try:
                async with self.semaphore:
                    resp = await self.client.post(url, json=payload, **kwargs)
                if resp.status_code in RETRYABLE:
                    last_exc = OncoClientError(f"HTTP {resp.status_code} for {url}")
                    self.log(f"HTTP {resp.status_code} on {url[:120]} — retry in "
                             f"{delay:.1f}s", "warn")
                else:
                    return resp
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                self.log(f"network error ({type(exc).__name__}) — retry in {delay:.1f}s",
                         "warn")
            await asyncio.sleep(delay)
            delay = min(delay * 1.8, 45.0)
        raise OncoClientError(f"giving up on POST {url[:160]}: {last_exc}")

    # ------------------------------------------------------- cBioPortal
    async def list_cancer_types(self) -> List[dict]:
        resp = await self._get(f"{CBIO_BASE}/cancer-types",
                               params={"pageSize": "100000"})
        if resp.status_code != 200:
            raise OncoClientError(f"cancer-types HTTP {resp.status_code}")
        return resp.json()

    async def list_studies(self, cancer_type_id: Optional[str] = None,
                           q: str = "", limit: int = 50) -> List[dict]:
        params: Dict[str, str] = {"pageSize": str(min(limit, 1000)),
                                  "pageNumber": "0",
                                  "direction": "ASC"}
        if q:
            params["keyword"] = q
        if cancer_type_id:
            params["cancerTypeId"] = cancer_type_id  # filter client-side below too
        resp = await self._get(f"{CBIO_BASE}/studies", params=params)
        if resp.status_code != 200:
            raise OncoClientError(f"studies HTTP {resp.status_code}")
        studies = resp.json()
        if cancer_type_id:
            studies = [s for s in studies
                       if (s.get("cancerTypeIdentifier") or "") == cancer_type_id
                       or (s.get("cancerType") or {}).get("cancerTypeId") == cancer_type_id]
        return studies[:limit]

    async def fetch_study_cohort(self, study_id: str, max_samples: int = 50) -> dict:
        """Pull mutations + CNA + fusions + clinical data for a cBioPortal study."""
        resp = await self._get(f"{CBIO_BASE}/studies/{study_id}/molecular-profiles",
                               params={"pageSize": "1000"})
        if resp.status_code != 200:
            raise OncoClientError(f"molecular-profiles HTTP {resp.status_code} "
                                  f"for {study_id}")
        profiles = resp.json()
        mp_mut = next((p["molecularProfileId"] for p in profiles
                       if p.get("molecularProfileType") == "MUTATION_EXTENDED"), None)
        mp_cna = next((p["molecularProfileId"] for p in profiles
                       if p.get("molecularProfileType") == "COPY_NUMBER_ALTERATION"
                       and p.get("datatype") == "DISCRETE"), None)
        mp_sv = next((p["molecularProfileId"] for p in profiles
                      if p.get("molecularProfileType") == "STRUCTURAL_VARIANT"), None)

        resp = await self._get(f"{CBIO_BASE}/studies/{study_id}/samples",
                               params={"pageSize": str(max(100, max_samples)),
                                       "pageNumber": "0"})
        if resp.status_code != 200:
            raise OncoClientError(f"samples HTTP {resp.status_code} for {study_id}")
        samples_raw = resp.json()[:max_samples]
        sample_ids = [s["sampleId"] for s in samples_raw]

        # --- mutations (POST fetch) -------------------------------------
        variants_by_sample: Dict[str, List[dict]] = {s: [] for s in sample_ids}
        if mp_mut and sample_ids:
            payload = {"sampleMolecularIdentifiers": [
                {"molecularProfileId": mp_mut, "sampleId": s} for s in sample_ids],
                "projection": "SUMMARY",
                "pageSize": 100000}
            resp = await self._post(f"{CBIO_BASE}/molecular-profiles/{mp_mut}/"
                                    "mutations/fetch", payload)
            if resp.status_code == 200:
                for m in resp.json():
                    sid = (m.get("sampleId") or m.get("uniqueSampleKey") or "")
                    gene = (m.get("gene") or {}).get("hugoGeneSymbol", "")
                    mut_type = m.get("mutationType", "") or ""
                    vclass = self._classify_cbio(mut_type, m.get("proteinChange", ""))
                    variants_by_sample.setdefault(sid, []).append({
                        "gene": gene,
                        "chrom": (m.get("chr") or "").strip(),
                        "pos": m.get("startPosition"),
                        "ref_allele": m.get("referenceAllele", ""),
                        "alt_allele": m.get("variantAllele", ""),
                        "hgvsp": m.get("proteinChange", ""),
                        "hgvsc": "",
                        "variant_class": vclass,
                        "vaf": self._vaf_from_counts(m.get("tumorAltCount"),
                                                     m.get("tumorRefCount")),
                        "depth": m.get("tumorDepth"),
                    })

        # --- CNA ----------------------------------------------------------
        cnv_by_sample: Dict[str, List[dict]] = {s: [] for s in sample_ids}
        if mp_cna and sample_ids:
            payload = {"sampleMolecularIdentifiers": [
                {"molecularProfileId": mp_cna, "sampleId": s} for s in sample_ids],
                "projection": "SUMMARY", "pageSize": 200000}
            resp = await self._post(f"{CBIO_BASE}/molecular-profiles/{mp_cna}/"
                                    "mutations/fetch", payload)
            if resp.status_code == 200:
                state_map = {"-2": "HOMDEL", "-1": "LOSS", "1": "GAIN", "2": "AMP"}
                for c in resp.json():
                    st = state_map.get(str(c.get("alteration")))
                    if not st:
                        continue
                    cnv_by_sample.setdefault(c.get("sampleId", ""), []).append({
                        "gene": (c.get("gene") or {}).get("hugoGeneSymbol", ""),
                        "chrom": (c.get("chr") or "").strip(),
                        "cn_state": st,
                    })

        # --- structural variants -------------------------------------------
        fusion_by_sample: Dict[str, List[dict]] = {s: [] for s in sample_ids}
        if mp_sv and sample_ids:
            payload = {"sampleMolecularIdentifiers": [
                {"molecularProfileId": mp_sv, "sampleId": s} for s in sample_ids],
                "projection": "SUMMARY", "pageSize": 50000}
            resp = await self._post(f"{CBIO_BASE}/molecular-profiles/{mp_sv}/"
                                    "mutations/fetch", payload)
            if resp.status_code == 200:
                for sv in resp.json():
                    g5 = (sv.get("gene1") or {}).get("hugoGeneSymbol", "")
                    g3 = (sv.get("gene2") or {}).get("hugoGeneSymbol", "")
                    if not g5 or not g3:
                        continue
                    fusion_by_sample.setdefault(sv.get("sampleId", ""), []).append({
                        "gene_5p": g5, "gene_3p": g3,
                        "chrom_5p": (sv.get("site1") or {}).get("chromosome", ""),
                        "pos_5p": (sv.get("site1") or {}).get("position"),
                        "chrom_3p": (sv.get("site2") or {}).get("chromosome", ""),
                        "pos_3p": (sv.get("site2") or {}).get("position"),
                        "fusion_name": f"{g5}-{g3}",
                    })

        # --- clinical data --------------------------------------------------
        resp = await self._get(f"{CBIO_BASE}/studies/{study_id}/clinical-data",
                               params={"clinicalDataType": "SAMPLE",
                                       "projection": "SUMMARY",
                                       "pageSize": "100000"})
        clinical: Dict[str, dict] = {}
        if resp.status_code == 200:
            for row in resp.json():
                sid = row.get("sampleId") or ""
                clinical.setdefault(sid, {})[row.get("clinicalAttributeId", "")] = \
                    row.get("value", "")

        cohort = {
            "study_id": study_id,
            "name": study_id,
            "source": "cbioportal",
            "samples": [],
        }
        for s in samples_raw:
            sid = s["sampleId"]
            vtype = (s.get("cancerType") or s.get("patient") or {}).get("cancerType", "")
            cohort["samples"].append({
                "sample_id": sid,
                "patient_id": s.get("patientId", ""),
                "study_id": study_id,
                "cancer_type": vtype or study_id.split("_")[0].upper(),
                "source": "cbioportal",
                "sex": clinical.get(sid, {}).get("SEX", ""),
                "age": self._to_int(clinical.get(sid, {}).get("AGE")),
                "stage": clinical.get(sid, {}).get("CANCER_TYPE_DETAILED", "")
                or clinical.get(sid, {}).get("TUMOR_STAGE", ""),
                "tumor_purity": self._to_float(clinical.get(sid, {})
                                               .get("TUMOR_PURITY")),
                "variants": variants_by_sample.get(sid, []),
                "cnvs": cnv_by_sample.get(sid, []),
                "fusions": fusion_by_sample.get(sid, []),
            })
        return cohort

    # ------------------------------------------------------- NCI GDC/TCGA
    async def fetch_gdc_project(self, project_id: str, max_samples: int = 50) -> dict:
        """Fallback harvest channel: GDC /cases + /ssm_occurrences."""
        proj = project_id.upper()
        if not proj.startswith("TCGA-"):
            proj = f"TCGA-{proj}"
        # cases
        payload = {
            "filters": {"op": "=", "content": {"field": "project.project_id",
                                               "value": proj}},
            "fields": "case_id,submitter_id,demographic.gender,demographic.year_of_birth",
            "size": max_samples,
        }
        resp = await self._post(f"{GDC_BASE}/cases", payload)
        if resp.status_code != 200:
            raise OncoClientError(f"GDC cases HTTP {resp.status_code}")
        cases = resp.json().get("data", {}).get("hits", [])
        case_map = {}
        order: List[str] = []
        for hit in cases:
            case_id = hit.get("case_id", "")
            demo = hit.get("demographic") or {}
            case_map[case_id] = {
                "patient_id": hit.get("submitter_id", ""),
                "sex": {"male": "M", "female": "F"}.get(demo.get("gender"), ""),
                "age": None,
                "variants": [], "cnvs": [], "fusions": [],
            }
            order.append(case_id)

        # somatic mutations
        mpayload = {
            "filters": {"op": "in", "content": {"field": "case.case_id",
                                                "value": order}},
            "fields": "genomic_dna_change,gene.symbol,case.case_id,mutation_subtype,consequence_type",
            "size": 100000,
        }
        resp = await self._post(f"{GDC_BASE}/ssm_occurrences", mpayload)
        if resp.status_code == 200:
            for hit in resp.json().get("data", {}).get("hits", []):
                case_id = (hit.get("case") or [{}])[0].get("case_id", "") \
                    if isinstance(hit.get("case"), list) else ""
                if not case_id and case_id not in case_map:
                    continue
                ssm = hit.get("ssm") or {}
                gene = ((hit.get("gene") or [{}])[0].get("symbol", "")
                        if isinstance(hit.get("gene"), list) else "")
                gdc = ssm.get("genomic_dna_change", "")  # e.g. 7:g.55259515T>G
                chrom, pos, ref, alt = self._parse_gdc_change(gdc)
                hgvsp = ((hit.get("gene") or [{}])[0].get("gene_aa_change", "")
                         if isinstance(hit.get("gene"), list) else "")
                case_map[case_id]["variants"].append({
                    "gene": gene, "chrom": chrom, "pos": pos,
                    "ref_allele": ref, "alt_allele": alt,
                    "hgvsp": hgvsp, "variant_class": "somatic",
                    "vaf": None, "depth": None,
                })

        code = proj.replace("TCGA-", "")
        return {
            "study_id": proj.lower(),
            "name": f"{proj} (NCI GDC)",
            "source": "gdc",
            "samples": [{
                "sample_id": f"{code}-{i+1:03d}",
                "patient_id": data["patient_id"],
                "study_id": proj.lower(),
                "cancer_type": code,
                "source": "gdc",
                "sex": data["sex"], "age": data["age"], "stage": "",
                "tumor_purity": None,
                "variants": data["variants"],
                "cnvs": data["cnvs"],
                "fusions": data["fusions"],
            } for i, (_cid, data) in enumerate(case_map.items())][:max_samples],
        }

    # ----------------------------------------------------------- helpers
    @staticmethod
    def _classify_cbio(mut_type: str, protein_change: str) -> str:
        mt = (mut_type or "").lower()
        if "nonsense" in mt:
            return "nonsense"
        if "frameshift" in mt:
            return "frameshift"
        if "splice" in mt:
            return "splice"
        if "in_frame" in mt:
            return "inframe_del"
        if "nonstart" in mt or "start_codon" in mt:
            return "start_lost"
        if "missense" in mt or mt == "somatic":
            return "missense"
        pc = protein_change or ""
        if "*" in pc:
            return "nonsense"
        if "del" in pc or "ins" in pc or "fs" in pc:
            return "inframe_del"
        return "missense"

    @staticmethod
    def _vaf_from_counts(alt, ref) -> Optional[float]:
        try:
            alt_i, ref_i = int(alt), int(ref)
            total = alt_i + ref_i
            return round(alt_i / total, 4) if total > 0 else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_int(v: Any) -> Optional[int]:
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_float(v: Any) -> Optional[float]:
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _parse_gdc_change(change: str) -> tuple:
        m = re.match(r"^(\w+):[gc]\.(\d+)([ACGT])>([ACGT])$", change or "")
        if not m:
            return "", None, "", ""
        chrom = m.group(1)
        if chrom.isdigit():
            chrom = f"chr{chrom}"
        elif chrom == "X":
            chrom = "chrX"
        elif chrom == "Y":
            chrom = "chrY"
        return chrom, int(m.group(2)), m.group(3), m.group(4)


# ===========================================================================
# Built-in deterministic reference pan-cancer cohort (offline fallback)
# ===========================================================================
def _v(sample_id: str, gene: str, hgvsp: str, *, aa_pos=None, wt=None, mut=None,
       vclass="missense", vaf=None, depth=None, context=None) -> dict:
    return {"sample_id": sample_id, "gene": gene, "hgvsp": hgvsp,
            "hgvsc": "", "aa_pos": aa_pos, "wt_aa": wt, "mut_aa": mut,
            "variant_class": vclass, "vaf": vaf, "depth": depth,
            "trinuc_context": context}


def _c(sample_id: str, gene: str, state: str, chrom: str, *, log2=None,
       cn=None, start=None, end=None) -> dict:
    return {"sample_id": sample_id, "gene": gene, "cn_state": state,
            "chrom": chrom, "log2_ratio": log2, "copy_number": cn,
            "start": start, "end": end}


def _f(sample_id: str, g5: str, c5: str, p5: int, g3: str, c3: str, p3: int,
       *, in_frame=1) -> dict:
    return {"sample_id": sample_id, "gene_5p": g5, "chrom_5p": c5, "pos_5p": p5,
            "gene_3p": g3, "chrom_3p": c3, "pos_3p": p3,
            "fusion_name": f"{g5}-{g3}", "in_frame": in_frame}


def build_builtin_pancancer_cohort() -> dict:
    """Deterministic 24-sample reference cohort.

    Balanced across solid tumours and haemato-oncology with the canonical
    therapeutically relevant alterations (EGFR L858R/T790M, KRAS G12C/V/D,
    EML4-ALK, ERBB2 amp, ESR1 D538G + BRCA1, BRAF V600E ± MSI-H, BRCA2/HRD,
    IDH1 R132H, RET fusions, PDGFRA D842V, FLT3/NPM1/DNMT3A, BCR-ABL1/T315I,
    BTK C481S, NTRK fusions, MYD88 L265P). Trinucleotide contexts are filled
    in so the COSMIC SBS NNLS decomposition yields meaningful signatures.
    """
    S: List[dict] = []

    def add(sample_id, cancer_type, variants=(), cnvs=(), fusions=(), *,
            purity=None, sex="", age=None, stage="", tmb=None,
            msi="MSS", hrd="HRP"):
        S.append({
            "sample_id": sample_id, "patient_id": f"PT-{sample_id}",
            "study_id": "oncocore_builtin", "cancer_type": cancer_type,
            "source": "builtin", "sex": sex, "age": age, "stage": stage,
            "tumor_purity": purity,
            "variants": list(variants), "cnvs": list(cnvs),
            "fusions": list(fusions),
            "markers": {"tmb": tmb, "msi_status": msi, "hrd_status": hrd},
        })

    # ---- NSCLC (LUAD/LUSC) -------------------------------------------------
    add("LUAD-001", "LUAD", [
        _v("LUAD-001", "EGFR", "L858R", aa_pos=858, wt="L", mut="R", vaf=0.31,
           depth=420, context="CCA"),
        _v("LUAD-001", "EGFR", "T790M", aa_pos=790, wt="T", mut="M", vaf=0.18,
           depth=410, context="ACA"),
        _v("LUAD-001", "TP53", "R273H", aa_pos=273, wt="R", mut="H", vaf=0.29,
           depth=380, context="CGC"),
    ], purity=0.55, sex="F", age=64, stage="IIIB", tmb=6.2)
    add("LUAD-002", "LUAD", [
        _v("LUAD-002", "KRAS", "G12C", aa_pos=12, wt="G", mut="C", vaf=0.24,
           depth=510, context="TGT"),
        _v("LUAD-002", "STK11", "W332*", aa_pos=332, wt="W", mut="*",
           vclass="nonsense", vaf=0.41, depth=180, context="TGA"),
        _v("LUAD-002", "TP53", "R175H", aa_pos=175, wt="R", mut="H", vaf=0.35,
           depth=390, context="CGC"),
    ], purity=0.6, sex="M", age=59, stage="IIA", tmb=8.1)
    add("LUAD-003", "LUAD", [
        _v("LUAD-003", "TP53", "C242Y", aa_pos=242, wt="C", mut="Y", vaf=0.28,
           depth=350, context="TGT"),
        _v("LUAD-003", "SETD2", "R1900*", aa_pos=1900, wt="R", mut="*",
           vclass="nonsense", vaf=0.22, depth=140, context="CGA"),
    ], fusions=[_f("LUAD-003", "EML4", "chr2", 42458109, "ALK", "chr2", 29446390)],
       purity=0.5, sex="F", age=48, stage="IB", tmb=2.4)
    add("LUSC-001", "LUSC", [
        _v("LUSC-001", "NFE2L2", "E79Q", aa_pos=79, wt="E", mut="Q", vaf=0.33,
           depth=300, context="GAG"),
        _v("LUSC-001", "PIK3CA", "H1047R", aa_pos=1047, wt="H", mut="R",
           vaf=0.27, depth=460, context="CAC"),
    ], cnvs=[_c("LUSC-001", "CDKN2A", "HOMDEL", "chr9", log2=-1.6, cn=0,
                start=21867880, end=21893711),
             _c("LUSC-001", "SOX2", "AMP", "chr3", log2=1.9, cn=8,
                start=181429514, end=181434406)],
       purity=0.62, sex="M", age=67, stage="IIB", tmb=9.4)

    # ---- breast -----------------------------------------------------------
    add("BRCA-001", "BRCA", [
        _v("BRCA-001", "PIK3CA", "H1047R", aa_pos=1047, wt="H", mut="R",
           vaf=0.35, depth=520, context="CAC"),
        _v("BRCA-001", "TP53", "Y163C", aa_pos=163, wt="Y", mut="C", vaf=0.30,
           depth=410, context="TAC"),
    ], cnvs=[_c("BRCA-001", "ERBB2", "AMP", "chr17", log2=2.4, cn=12,
                start=39688113, end=39728661)],
       purity=0.58, sex="F", age=52, stage="IIIA", tmb=3.6, hrd="HRP")
    add("BRCA-002", "BRCA", [
        _v("BRCA-002", "ESR1", "D538G", aa_pos=538, wt="D", mut="G", vaf=0.29,
           depth=600, context="GAT"),
        _v("BRCA-002", "BRCA1", "R1443*", aa_pos=1443, wt="R", mut="*",
           vclass="nonsense", vaf=0.48, depth=260, context="CGA"),
        _v("BRCA-002", "RUNX1", "P298del", aa_pos=298, wt="P", mut="",
           vclass="inframe_del", vaf=0.12, depth=310, context="CCA"),
    ], purity=0.54, sex="F", age=61, stage="IV", tmb=5.1, hrd="HRD+")

    # ---- colorectal ---------------------------------------------------------
    add("CRC-001", "COAD", [
        _v("CRC-001", "KRAS", "G12D", aa_pos=12, wt="G", mut="D", vaf=0.28,
           depth=640, context="GGT"),
        _v("CRC-001", "APC", "R1114*", aa_pos=1114, wt="R", mut="*",
           vclass="nonsense", vaf=0.52, depth=220, context="CGA"),
        _v("CRC-001", "TP53", "R248Q", aa_pos=248, wt="R", mut="Q", vaf=0.44,
           depth=430, context="CGG"),
    ], purity=0.63, sex="M", age=68, stage="III", tmb=7.0)
    add("CRC-002", "READ", [
        _v("CRC-002", "BRAF", "V600E", aa_pos=600, wt="V", mut="E", vaf=0.38,
           depth=590, context="GTC"),
        _v("CRC-002", "MLH1", "K618Rfs*12", aa_pos=618, wt="K", mut="",
           vclass="frameshift", vaf=0.46, depth=180, context="AAG"),
    ], purity=0.6, sex="F", age=71, stage="II", tmb=48.0, msi="MSI-H")
    add("CRC-003", "COAD", [
        _v("CRC-003", "APC", "Q1338*", aa_pos=1338, wt="Q", mut="*",
           vclass="nonsense", vaf=0.49, depth=210, context="CAA"),
        _v("CRC-003", "KRAS", "G13D", aa_pos=13, wt="G", mut="D", vaf=0.26,
           depth=580, context="GGC"),
        _v("CRC-003", "SMAD4", "D351H", aa_pos=351, wt="D", mut="H", vaf=0.18,
           depth=330, context="GAC"),
    ], purity=0.65, sex="M", age=55, stage="IIIA", tmb=6.5)

    # ---- melanoma -----------------------------------------------------------
    add("SKCM-001", "SKCM", [
        _v("SKCM-001", "BRAF", "V600E", aa_pos=600, wt="V", mut="E", vaf=0.42,
           depth=710, context="GTC"),
        _v("SKCM-001", "NRAS", "Q61L", aa_pos=61, wt="Q", mut="L", vaf=0.14,
           depth=520, context="CAA"),
        _v("SKCM-001", "CDKN2A", "R80*", aa_pos=80, wt="R", mut="*",
           vclass="nonsense", vaf=0.23, depth=190, context="CGA"),
    ], purity=0.68, sex="M", age=57, stage="IIIC", tmb=15.2)

    # ---- ovary / pancreas ---------------------------------------------------
    add("OV-001", "OV", [
        _v("OV-001", "BRCA2", "S1982Rfs*22", aa_pos=1982, wt="S", mut="",
           vclass="frameshift", vaf=0.45, depth=240, context="TCT"),
        _v("OV-001", "TP53", "R248W", aa_pos=248, wt="R", mut="W", vaf=0.58,
           depth=560, context="CGG"),
    ], purity=0.7, sex="F", age=63, stage="IIIC", tmb=6.8, hrd="HRD+")
    add("PAAD-001", "PAAD", [
        _v("PAAD-001", "KRAS", "G12V", aa_pos=12, wt="G", mut="V", vaf=0.36,
           depth=680, context="GGT"),
        _v("PAAD-001", "SMAD4", "R361*", aa_pos=361, wt="R", mut="*",
           vclass="nonsense", vaf=0.30, depth=250, context="CGA"),
        _v("PAAD-001", "CDKN2A", "D108fs", aa_pos=108, wt="D", mut="",
           vclass="frameshift", vaf=0.28, depth=200, context="GAC"),
    ], purity=0.45, sex="F", age=66, stage="III", tmb=4.8)

    # ---- CNS ----------------------------------------------------------------
    add("GBM-001", "GBM", [
        _v("GBM-001", "IDH1", "R132H", aa_pos=132, wt="R", mut="H", vaf=0.27,
           depth=480, context="CGC"),
        _v("GBM-001", "ATRX", "R2456*", aa_pos=2456, wt="R", mut="*",
           vclass="nonsense", vaf=0.24, depth=160, context="CGA"),
        _v("GBM-001", "TP53", "R273C", aa_pos=273, wt="R", mut="C", vaf=0.33,
           depth=420, context="CGC"),
    ], purity=0.5, sex="M", age=41, stage="IV", tmb=4.2)

    # ---- thyroid --------------------------------------------------------------
    add("THCA-001", "THCA", [
        _v("THCA-001", "BRAF", "K601I", aa_pos=601, wt="K", mut="I", vaf=0.19,
           depth=390, context="AAA"),
    ], fusions=[_f("THCA-001", "CCDC6", "chr10", 77846000, "RET", "chr10", 43077000)],
       purity=0.4, sex="F", age=39, stage="II", tmb=1.8)

    # ---- sarcoma / GIST -------------------------------------------------------
    add("GIST-001", "GIST", [
        _v("GIST-001", "PDGFRA", "D842V", aa_pos=842, wt="D", mut="V", vaf=0.44,
           depth=560, context="GAC"),
    ], purity=0.6, sex="M", age=58, stage="IA", tmb=1.2)
    add("SARC-001", "SARC", [
        _v("SARC-001", "TP53", "G245S", aa_pos=245, wt="G", mut="S", vaf=0.31,
           depth=380, context="GGC"),
    ], fusions=[_f("SARC-001", "EWSR1", "chr22", 29662400, "FLI1", "chr11",
                   128236000)],
       purity=0.55, sex="F", age=23, stage="II", tmb=1.0)

    # ---- haemato-oncology ------------------------------------------------------
    add("LAML-001", "LAML", [
        _v("LAML-001", "FLT3", "D835Y", aa_pos=835, wt="D", mut="Y", vaf=0.21,
           depth=830, context="GAC"),
        _v("LAML-001", "NPM1", "W288Cfs*12", aa_pos=288, wt="W", mut="",
           vclass="frameshift", vaf=0.42, depth=900, context="TGG"),
        _v("LAML-001", "DNMT3A", "R882H", aa_pos=882, wt="R", mut="H", vaf=0.39,
           depth=850, context="CGC"),
    ], purity=0.8, sex="M", age=54, stage="de novo", tmb=6.0)
    add("CML-001", "CML", [
        _v("CML-001", "ABL1", "T315I", aa_pos=315, wt="T", mut="I", vaf=0.34,
           depth=1050, context="ACT"),
    ], fusions=[_f("CML-001", "BCR", "chr22", 23183063, "ABL1", "chr9", 133589771)],
       purity=0.82, sex="F", age=49, stage="CP", tmb=1.4)
    add("CLL-001", "CLL", [
        _v("CLL-001", "BTK", "C481S", aa_pos=481, wt="C", mut="S", vaf=0.17,
           depth=760, context="TGC"),
        _v("CLL-001", "TP53", "Q165*", aa_pos=165, wt="Q", mut="*",
           vclass="nonsense", vaf=0.33, depth=520, context="CAG"),
    ], purity=0.62, sex="M", age=69, stage="Binet C", tmb=3.9)
    add("DLBC-001", "DLBC", [
        _v("DLBC-001", "MYD88", "L265P", aa_pos=265, wt="L", mut="P", vaf=0.41,
           depth=640, context="CTC"),
        _v("DLBC-001", "EZH2", "Y646N", aa_pos=646, wt="Y", mut="N", vaf=0.26,
           depth=610, context="TAT"),
        _v("DLBC-001", "CD79B", "Y196H", aa_pos=196, wt="Y", mut="H", vaf=0.22,
           depth=590, context="TAT"),
    ], purity=0.58, sex="F", age=63, stage="IV", tmb=7.7)

    # ---- stomach / bladder / HNSC / rare ----------------------------------------
    add("STAD-001", "STAD", [
        _v("STAD-001", "MSH6", "R978*", aa_pos=978, wt="R", mut="*",
           vclass="nonsense", vaf=0.37, depth=230, context="CGA"),
        _v("STAD-001", "ARID1A", "Q1244*", aa_pos=1244, wt="Q", mut="*",
           vclass="nonsense", vaf=0.29, depth=200, context="CAG"),
    ], cnvs=[_c("STAD-001", "ERBB2", "AMP", "chr17", log2=2.1, cn=10,
                start=39688113, end=39728661)],
       purity=0.5, sex="M", age=61, stage="IV", tmb=12.8, msi="MSI-H")
    add("BLCA-001", "BLCA", [
        _v("BLCA-001", "FGFR3", "S249C", aa_pos=249, wt="S", mut="C", vaf=0.34,
           depth=540, context="TCC"),
        _v("BLCA-001", "PIK3CA", "E542K", aa_pos=542, wt="E", mut="K", vaf=0.19,
           depth=500, context="GAG"),
    ], purity=0.6, sex="M", age=72, stage="II", tmb=8.8)
    add("HNSC-001", "HNSC", [
        _v("HNSC-001", "NOTCH1", "Q2206*", aa_pos=2206, wt="Q", mut="*",
           vclass="nonsense", vaf=0.28, depth=210, context="CAG"),
        _v("HNSC-001", "PIK3CA", "H1047R", aa_pos=1047, wt="H", mut="R",
           vaf=0.25, depth=470, context="CAC"),
    ], purity=0.57, sex="M", age=63, stage="IVA", tmb=6.3)
    add("OTHER-001", "OTHER", [
        _v("OTHER-001", "TERT", "C228T", aa_pos=None, wt="C", mut="T",
           vclass="promoter", vaf=0.21, depth=310, context="CCC"),
    ], fusions=[_f("OTHER-001", "TPM3", "chr1", 154145000, "NTRK1", "chr1",
                   156244000)],
       purity=0.42, sex="F", age=35, stage="IV", tmb=2.2)

    return _attach_demo_spectra({
        "study_id": "oncocore_builtin",
        "name": "Эталонная пан-онкологическая панель (встроенный набор, 24 образца)",
        "source": "builtin",
        "samples": S,
    })


# Demo mutational spectra: each offline sample draws its substitution contexts
# from a specific COSMIC SBS signature vector, so the NNLS decomposition of the
# demo cohort reconstructs the intended aetiology with high cosine similarity
# (UV SBS7a for melanoma, APOBEC SBS13 for BLCA, tobacco SBS4 for smokers,
# dMMR SBS6 for MSI cases, ageing SBS1 elsewhere).
_DEMO_SIG_OF_SAMPLE = {
    "SKCM-001": "SBS7a",   # УФ-меланома
    "CRC-002": "SBS6",     # MSI-H/dMMR
    "STAD-001": "SBS6",
    "OV-001": "SBS3",      # HRD
    "BRCA-002": "SBS3",
    "BLCA-001": "SBS13",   # APOBEC
    "DLBC-001": "SBS13",
    "LUAD-002": "SBS4",    # табак
    "LUSC-001": "SBS4",
    "HNSC-001": "SBS4",
    "LAML-001": "SBS1",
    "PAAD-001": "SBS1",
}


def _attach_demo_spectra(cohort: dict) -> dict:
    """Assign ref/alt/context to demo variants by sampling from the COSMIC SBS
    vector assigned to each sample (deterministic per sample)."""
    import bisect
    import random

    from . import onco_knowledge as mk

    for s in cohort.get("samples", []):
        sig_name = _DEMO_SIG_OF_SAMPLE.get(s.get("sample_id", ""), "SBS1")
        vector = mk.COSMIC_SBS_SIGNATURES[sig_name]["vector"]
        labels = mk.SBS96_LABELS
        cum: List[float] = []
        total = 0.0
        for p in vector:
            total += p
            cum.append(total)
        if total <= 0:
            continue
        rnd = random.Random(f"oncocore-demo::{s.get('sample_id', '')}")
        for v in s.get("variants", []):
            if (v.get("variant_class") or "") not in ("missense", "nonsense"):
                continue
            x = rnd.random() * total
            idx = min(bisect.bisect_left(cum, x), len(labels) - 1)
            label = labels[idx]               # e.g. "A[C>T]G"
            v["trinuc_context"] = label[0] + label[2] + label[6]
            v["ref_allele"] = label[2]
            v["alt_allele"] = label[4]

        # Пассажирные интергенные SNV из того же вектора сигнатуры —
        # реалистичный TMB, плотная карта генома и статистически значимый
        # 96-спектр для NNLS-декомпозиции.
        markers = s.get("markers") or {}
        try:
            tmb = float(markers.get("tmb") or 3.0)
        except (TypeError, ValueError):
            tmb = 3.0
        n_passengers = min(900, max(40, int(tmb * 38)))
        chrom_names = [c["name"] for c in mk.GRCH38_CHROMS]
        chrom_lens = {c["name"]: c["length"] for c in mk.GRCH38_CHROMS}
        for i in range(n_passengers):
            x = rnd.random() * total
            idx = min(bisect.bisect_left(cum, x), len(labels) - 1)
            label = labels[idx]
            chrom = chrom_names[int(rnd.random() * len(chrom_names))]
            pos = int(rnd.random() * (chrom_lens[chrom] - 2000)) + 1000
            s["variants"].append({
                "gene": "", "hgvsp": "", "hgvsc": "",
                "variant_class": "missense",          # соматическая SNV
                "chrom": chrom, "pos": pos,
                "trinuc_context": label[0] + label[2] + label[6],
                "ref_allele": label[2], "alt_allele": label[4],
                "vaf": round(0.10 + rnd.random() * 0.35, 3),
                "depth": int(40 + rnd.random() * 260),
            })
    return cohort


# ===========================================================================
# Local patient-file parsers: VCF / MAF / manual alterations
# ===========================================================================
_CHROM_MAP = {"23": "chrX", "24": "chrY", "X": "chrX", "Y": "chrY", "M": "chrMT",
              "MT": "chrMT"}
AA3_TO_1 = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C", "GLN": "Q",
    "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I", "LEU": "L", "LYS": "K",
    "MET": "M", "PHE": "F", "PRO": "P", "SER": "S", "THR": "T", "TRP": "W",
    "TYR": "Y", "VAL": "V", "TER": "*", "STOP": "*",
}
_AA1_SET = set("ARNDCQEGHILKMFPSTWYV*")
_AA3_RE = re.compile(
    r"(ALA|ARG|ASN|ASP|CYS|GLN|GLU|GLY|HIS|ILE|LEU|LYS|MET|PHE|PRO|SER|THR|"
    r"TRP|TYR|VAL|TER|STOP)")
_GENE_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,9}$")


def _norm_chrom(raw: str) -> str:
    c = str(raw).strip()
    if not c:
        return ""
    if c.lower().startswith("chr"):
        return c
    return _CHROM_MAP.get(c.upper(), f"chr{c}")


def _parse_mutation_label(label: str) -> Optional[dict]:
    """Parse a bare protein-change label into (wt_aa, aa_pos, mut_aa, class).

    Supports: ``L858R`` / ``p.L858R`` / ``p.Leu858Arg``, ``R248*``, ``K117fs``,
    ``E746_A750del``, ``W288Cfs*12``, ``D108fs``, ``del19``, ``ex14``.
    """
    lab = (label or "").strip()
    if lab.lower().startswith("p."):
        lab = lab[2:]
    if not lab:
        return None
    # normalise three-letter amino-acid codes to one-letter
    lab = _AA3_RE.sub(lambda m: AA3_TO_1.get(m.group(0).upper(), m.group(0)), lab)
    lab_upper = lab.upper()

    # exon deletion shorthand / exon skipping: del19, ex14, EX14
    m = re.match(r"^(?:DEL|EX|EXON)(\d+)$", lab_upper)
    if m:
        exon = int(m.group(1))
        return {"wt_aa": "", "aa_pos": None, "mut_aa": "",
                "variant_class": "splice" if lab_upper.startswith("EX")
                else "inframe_del",
                "hgvsp": f"p.ex{exon}{'skip' if lab_upper.startswith('EX') else 'del'}"}

    # frameshift: K117fs, W288Cfs*12, D108fs
    if "fs" in lab.lower():
        m = re.match(r"^([A-Z*])(\d+)", lab)
        if m:
            return {"wt_aa": m.group(1), "aa_pos": int(m.group(2)), "mut_aa": "",
                    "variant_class": "frameshift",
                    "hgvsp": f"p.{m.group(1)}{m.group(2)}fs"}

    # in-frame range deletion: E746_A750del(+ins…)
    m = re.match(r"^([A-Z])(\d+)_([A-Z])(\d+)DEL(?:ins([A-Z]+))?$", lab_upper)
    if m:
        return {"wt_aa": m.group(1), "aa_pos": int(m.group(2)),
                "mut_aa": "", "variant_class": "inframe_del",
                "hgvsp": f"p.{m.group(1)}{m.group(2)}_{m.group(3)}{m.group(4)}del"
                + (f"ins{m.group(5)}" if m.group(5) else "")}

    # in-frame insertion: V600_insK / A750_insYV
    m = re.match(r"^([A-Z])(\d+)_?INS([A-Z]+)$", lab_upper)
    if m:
        return {"wt_aa": m.group(1), "aa_pos": int(m.group(2)), "mut_aa": "",
                "variant_class": "inframe_insertion",
                "hgvsp": f"p.{m.group(1)}{m.group(2)}ins{m.group(3)}"}

    # single-residue deletion / duplication
    m = re.match(r"^([A-Z])(\d+)DEL$", lab_upper)
    if m:
        return {"wt_aa": m.group(1), "aa_pos": int(m.group(2)), "mut_aa": "",
                "variant_class": "inframe_del",
                "hgvsp": f"p.{m.group(1)}{m.group(2)}del"}

    # substitution / nonsense: L858R, R248*, G12C
    m = re.match(r"^([A-Z*])(\d+)([A-Z*])$", lab_upper)
    if m:
        wt, pos, mut = m.group(1), int(m.group(2)), m.group(3)
        if wt in _AA1_SET and mut in _AA1_SET:
            vclass = "nonsense" if mut == "*" else "missense"
            return {"wt_aa": wt, "aa_pos": pos, "mut_aa": mut,
                    "variant_class": vclass, "hgvsp": f"p.{wt}{pos}{mut}"}
    return None


_FUSION_RE = re.compile(r"^([A-Z0-9]+)[\-–]([A-Z0-9]+)(?:\s+(fusion|fusion.*))?$",
                        re.I)
_CNV_RE = re.compile(
    r"^([A-Z][A-Z0-9]{0,9})\s+(amp|amplification|gain|loss|del|deletion|homdel)$",
    re.I)
_MARKER_RE = re.compile(r"^(MSI-H|MSI|dMMR|MSS|HRD\+?|HRD|TMB[\s:=]?(\d+(\.\d+)?))$",
                        re.I)


def parse_hgvs_variant(token: str, sample_id: str) -> Optional[dict]:
    """Parse one alteration token into a variant/CNV/fusion/markers dict.

    Supported: ``EGFR p.L858R``, ``KRAS G12C``, ``TP53 R248Q``, ``FLT3 D835Y``,
    ``EGFR del19`` / ``EGFR E746_A750del``, CNV (``ERBB2 amp``,
    ``CDKN2A homdel``), fusions (``EML4-ALK fusion``, ``BCR-ABL1``), global
    markers (``MSI-H``, ``dMMR``, ``TMB 16.4``, ``HRD+``).
    """
    from . import onco_knowledge as mk
    token = token.strip().rstrip(",;").replace(":", " ")
    if not token:
        return None
    up = token.upper()

    # global markers
    mm = _MARKER_RE.match(up)
    if mm:
        kind = mm.group(1).upper()
        if kind.startswith("TMB"):
            return {"kind": "marker", "marker": "tmb",
                    "value": float(mm.group(2))}
        return {"kind": "marker",
                "marker": "msi_status" if kind.startswith(("MSI", "DMMR"))
                else "hrd_status",
                "value": "MSI-H/dMMR" if kind in ("MSI-H", "MSI", "DMMR")
                else "HRD+"}

    # fusion: GENE5P-GENE3P [fusion]
    fm = _FUSION_RE.match(up)
    if fm:
        g5, g3 = fm.group(1).upper(), fm.group(2).upper()
        d5, d3 = mk.CANCER_DRIVERS.get(g5, {}), mk.CANCER_DRIVERS.get(g3, {})
        return {"kind": "fusion", "gene_5p": g5, "gene_3p": g3,
                "chrom_5p": d5.get("chrom", ""), "chrom_3p": d3.get("chrom", ""),
                "pos_5p": d5.get("start"), "pos_3p": d3.get("start"),
                "fusion_name": f"{g5}-{g3}"}

    # CNV: GENE amp/gain/loss/del/homdel
    cm = _CNV_RE.match(up)
    if cm:
        gene, state_raw = cm.group(1).upper(), cm.group(2).lower()
        state = {"amp": "AMP", "amplification": "AMP", "gain": "GAIN",
                 "loss": "LOSS", "del": "HOMDEL", "deletion": "HOMDEL",
                 "homdel": "HOMDEL"}[state_raw]
        d = mk.CANCER_DRIVERS.get(gene, {})
        return {"kind": "cnv", "gene": gene, "cn_state": state,
                "chrom": d.get("chrom", ""), "start": d.get("start"),
                "end": d.get("end")}

    # protein variant: "GENE label" or bare "label"
    label = None
    gene = None
    parts = token.split(None, 1)
    if len(parts) == 2 and _GENE_TOKEN_RE.match(parts[0]):
        gene, label = parts[0].upper(), parts[1].strip()
    else:
        label = token.strip()
    parsed = _parse_mutation_label(label)
    if parsed is None:
        return None
    parsed.update({"kind": "variant", "sample_id": sample_id, "gene": gene})
    return parsed


def parse_manual_alterations(text: str, sample_meta: dict) -> dict:
    """Parse multi-line / comma-separated free-text alterations for one sample."""
    out: Dict[str, list] = {"variants": [], "cnvs": [], "fusions": [], "markers": []}
    sample_id = sample_meta.get("sample_id", "")
    tokens = [c.strip() for c in re.split(r"[\n;,]+", text or "") if c.strip()]

    for tok in tokens:
        parsed = parse_hgvs_variant(tok, sample_id)
        if parsed is None:
            continue
        kind = parsed.pop("kind")
        parsed["sample_id"] = sample_id
        out[{"variant": "variants", "cnv": "cnvs", "fusion": "fusions",
             "marker": "markers"}[kind]].append(parsed)
    return out


def parse_vcf(content_bytes: bytes, filename: str, sample_meta: dict) -> List[dict]:
    """Parse .vcf or .vcf.gz somatic calls into variant dicts.

    Extracts CHROM/POS/REF/ALT, annotation INFO tags (SnpEff ``ANN``, VEP
    ``CSQ``, generic GENE/AA/HGVS keys) and FORMAT/SAMPLE genotypes
    (AF/VAF/AD/DP -> VAF).
    """
    sample_id = sample_meta.get("sample_id", "")
    if filename.lower().endswith(".gz"):
        text = gzip.decompress(content_bytes).decode("utf-8", "replace")
    else:
        text = content_bytes.decode("utf-8", "replace")

    sample_col_idx: Optional[int] = None
    variants: List[dict] = []
    for line in text.splitlines():
        if line.startswith("##"):
            continue
        if line.startswith("#CHROM"):
            cols = line.lstrip("#").split("\t")
            if len(cols) > 9:
                sample_col_idx = 9
            continue
        if not line or line.startswith("#"):
            continue
        f = line.split("\t")
        if len(f) < 5:
            continue
        chrom, pos, _id, ref, alt = f[0], f[1], f[2], f[3], f[4]
        alt = alt.split(",")[0]  # keep the first ALT for simplicity
        if "<" in alt or "*" in alt or not ref or not alt:
            continue
        info_str = f[7] if len(f) > 7 else ""
        fmt_str = f[8] if len(f) > 8 else ""
        sample_str = f[sample_col_idx] if sample_col_idx is not None and \
            len(f) > sample_col_idx else ""

        gene, hgvsp, hgvsc, vclass, ctx = "", "", "", "somatic", ""
        # SnpEff ANN=ALT|impact|gene|…|HGVS.c(9)|HGVS.p(10)|…  (0-based fields)
        ann = re.search(r"(?:^|;)ANN=([^;]+)", info_str)
        csq = re.search(r"(?:^|;)CSQ=([^;]+)", info_str)
        _pfx = re.compile(r"^p\.[A-Za-z]")
        if ann:
            af = ann.group(1).split(";")[0].split("|")
            gene = af[3] if len(af) > 3 else ""
            hgvsc = af[9] if len(af) > 9 else ""
            hgvsp = af[10] if len(af) > 10 else ""
            if not _pfx.match(hgvsp):  # compact/non-standard ANN layouts
                for val in af[6:]:
                    if _pfx.match(val or ""):
                        hgvsp = val
                        break
        elif csq:
            cf = csq.group(1).split(";")[0].split("|")
            # standard VEP layout: Allele|Consequence|IMPACT|SYMBOL|…|HGVSc|HGVSp
            vclass = cf[1] if len(cf) > 1 else vclass
            gene = cf[3] if len(cf) > 3 else ""
            hgvsc = cf[10] if len(cf) > 10 else ""
            hgvsp = cf[11] if len(cf) > 11 else ""
            if not _pfx.match(hgvsp):
                for val in cf[4:]:
                    if _pfx.match(val or ""):
                        hgvsp = val
                        break
        else:
            g = re.search(r"(?:^|;)GENE=([^;]+)", info_str)
            h = re.search(r"(?:^|;)AA=([^;]+)", info_str) or \
                re.search(r"(?:^|;)HGVS(?:_P)?=([^;]+)", info_str)
            gene = g.group(1) if g else ""
            hgvsp = h.group(1) if h else ""
        # trinucleotide context (optional INFO key CONTEXT)
        cm = re.search(r"(?:^|;)CONTEXT=([ACGTacgt]{3})(?:;|$)", info_str)
        if cm:
            ctx = cm.group(1).upper()

        vaf, depth = None, None
        if fmt_str and sample_str:
            kv = dict(zip(fmt_str.split(":"), sample_str.split(":")))
            try:
                if kv.get("AF") not in (None, "", "."):
                    vaf = float(kv["AF"])
                elif kv.get("VAF") not in (None, "", "."):
                    vaf = float(kv["VAF"])
            except ValueError:
                vaf = None
            try:
                if kv.get("DP") not in (None, "", "."):
                    depth = int(float(kv["DP"]))
            except ValueError:
                depth = None
            if vaf is None and kv.get("AD") and "," in kv["AD"]:
                try:
                    ref_c, alt_c = [int(x) for x in kv["AD"].split(",")[:2]]
                    if ref_c + alt_c > 0:
                        vaf = round(alt_c / (ref_c + alt_c), 4)
                except ValueError:
                    pass

        variants.append({
            "sample_id": sample_id, "chrom": _norm_chrom(chrom),
            "pos": int(pos) if str(pos).isdigit() else None,
            "ref_allele": ref, "alt_allele": alt, "gene": gene,
            "hgvsp": hgvsp or "", "hgvsc": hgvsc or "",
            "variant_class": vclass or "somatic", "vaf": vaf, "depth": depth,
            "trinuc_context": ctx,
        })
    return variants


_MAF_COLUMNS = {
    "gene": ["Hugo_Symbol", "HUGO_SYMBOL", "gene"],
    "chrom": ["Chromosome", "CHROMOSOME", "chrom"],
    "pos": ["Start_Position", "START_POSITION", "pos"],
    "ref": ["Reference_Allele", "REFERENCE_ALLELE", "ref"],
    "alt": ["Tumor_Seq_Allele2", "TUMOR_SEQ_ALLELE2", "alt"],
    "vclass": ["Variant_Classification", "VARIANT_CLASSIFICATION",
               "Consequence", "consequence"],
    "hgvsp": ["HGVSp_Short", "HGVSP_SHORT", "HGVSp", "Protein_Change",
              "AMINO_ACID_CHANGE"],
    "hgvsc": ["HGVSc", "HGVSC"],
    "sample": ["Tumor_Sample_Barcode", "TUMOR_SAMPLE_BARCODE", "sample_id"],
    "depth": ["t_depth", "T_DEPTH"],
    "vaf": ["t_vaf", "VAF", "T_VAF"],
    "transcript": ["Transcript_ID", "TRANSCRIPT_ID"],
}


def parse_maf(content_text: str, sample_meta: dict) -> List[dict]:
    """Parse a TCGA/cBioPortal MAF (or tabular VCF-like TSV)."""
    default_sample = sample_meta.get("sample_id", "")
    variants: List[dict] = []
    header: Optional[List[str]] = None
    col_idx: Dict[str, int] = {}
    for line in content_text.splitlines():
        line = line.rstrip("\n")
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if header is None:
            header = cols
            for key, aliases in _MAF_COLUMNS.items():
                for alias in aliases:
                    if alias in header:
                        col_idx[key] = header.index(alias)
                        break
            continue

        def cell(key):
            i = col_idx.get(key)
            return cols[i] if i is not None and i < len(cols) else ""

        ref, alt = cell("ref").upper(), cell("alt").upper()
        hgvsp = cell("hgvsp")
        if (not alt or alt == "-") and not hgvsp:
            continue
        sample = (cell("sample") or default_sample).split("|")[0]  # TCGA barcode
        vaf_raw = cell("vaf")
        try:
            vaf = float(vaf_raw) if vaf_raw not in ("", ".") else None
            if vaf is not None and vaf > 1.0:
                vaf = vaf / 100.0
        except ValueError:
            vaf = None
        depth = None
        try:
            depth_raw = cell("depth")
            depth = int(float(depth_raw)) if depth_raw not in ("", ".") else None
        except ValueError:
            depth = None
        vclass = cell("vclass").strip()
        if not vclass:
            hgvsp_l = hgvsp.lower()
            if "*" in hgvsp or "*" in alt:
                vclass = "nonsense"
            elif "fs" in hgvsp_l:
                vclass = "frameshift"
            elif "del" in hgvsp_l or "ins" in hgvsp_l:
                vclass = "inframe_del"
            else:
                vclass = "missense" if len(ref) == 1 and len(alt) == 1 else "indel"
        pos_raw = cell("pos")
        variants.append({
            "sample_id": sample,
            "gene": cell("gene"),
            "chrom": _norm_chrom(cell("chrom")),
            "pos": int(float(pos_raw)) if pos_raw.replace(".", "", 1).isdigit()
            else None,
            "ref_allele": ref, "alt_allele": alt,
            "transcript_id": cell("transcript"),
            "hgvsp": hgvsp or "", "hgvsc": cell("hgvsc") or "",
            "variant_class": vclass, "vaf": vaf, "depth": depth,
        })
    return variants
