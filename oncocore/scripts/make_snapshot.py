#!/usr/bin/env python3
"""Эмиттер снапшота знаний OncoCore (контракт P0 / ADR-0012, schema v1).

Полностью офлайн: только KB-модуль, asset minzdrav_ru_onco.json и локальный
кэш структур. Детерминирован: один вход -> байт-в-байт один выход при одном
--now; snapshot_id = sha256 канонической сериализации payload без generated_at
и с пустыми provenance.snapshot_id (после вычисления подставляется).

Запуск: venv/bin/python scripts/make_snapshot.py --out data/snapshot.json
        [--now 2026-11-29T00:00:00+00:00] [--genes EGFR,KRAS] [--pretty]
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend import onco_knowledge as mk  # noqa: E402

TOOL_VERSION = "1.0.0"
STRUCTURES_DIR = PROJECT_ROOT / "data" / "structures"


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
def build_resistance_rules(guideline: dict) -> list[dict]:
    rules: list[dict] = []
    for rule in guideline.get("tumor_agnostic", []):
        rules.append({
            "rule_id": rule.get("id"),
            "scope": "agnostic",
            "gene": rule.get("match", {}).get("gene")
            or rule.get("match", {}).get("genes", [None])[0]
            if rule.get("match", {}).get("genes") else rule.get("match", {}).get("gene"),
            "biomarker": rule.get("biomarker"),
            "effect": rule.get("effect"),
            "therapy_class": rule.get("therapy_class"),
            "drugs_ru": rule.get("drugs_ru", []),
            "escat_tier": rule.get("escat_tier"),
            "router_tier": "1 (tumor-agnostic)",
            "kr_ref": rule.get("kr_ref"),
            "note_ru": rule.get("note_ru"),
        })
    for block in guideline.get("nosology_rules", []):
        for rule in block.get("rules", []):
            rules.append({
                "rule_id": rule.get("id"),
                "scope": "nosology",
                "cancer_type": block.get("cancer_type"),
                "gene": rule.get("gene") or
                        ",".join(rule.get("match", {}).get("gene_in", [])) or None,
                "biomarker": rule.get("biomarker") or rule.get("gene"),
                "effect": rule.get("effect"),
                "therapy_class": rule.get("therapy_class"),
                "drugs_ru": rule.get("drugs_ru", []),
                "escat_tier": rule.get("escat_tier"),
                "router_tier": "2 (КР МЗ РФ / RUSSCO)",
                "kr_ref": rule.get("kr_ref"),
                "note_ru": rule.get("note_ru") or rule.get("alternative_note_ru"),
            })
    # детерминированный порядок + выброс None-полей (schema strict)
    cleaned = []
    for r in sorted(rules, key=lambda x: canonical(x)):
        cleaned.append({k: v for k, v in r.items() if v is not None})
    return cleaned


def gene_rules_index(rules: list[dict]) -> dict[str, list[str]]:
    idx: dict[str, list[str]] = {}
    for r in rules:
        gene_field = r.get("gene") or ""
        genes = set()
        for chunk in str(gene_field).replace(" ", "").split(","):
            for part in chunk.split("/"):
                if part:
                    genes.add(part.upper())
        for g in genes:
            idx.setdefault(g, []).append(r["rule_id"])
    return idx


# ---------------------------------------------------------------------------
def fact(key: str, value, method: str, now: str, snapshot_id: str,
         provenance: list[dict], *, unit=None, n=None, note=None,
         status="known") -> dict:
    f = {
        "key": key,
        "value": value,
        "unit": unit,
        "method": method,
        "tool_version": TOOL_VERSION,
        "computed_at": now,
        "status": status,
        "provenance": [{**p, "snapshot_id": snapshot_id} for p in provenance],
    }
    if n is not None:
        f["n"] = n
    if note is not None:
        f["note"] = note
    if status in ("unknown", "unavailable"):
        f["value"] = None  # инвариант радара: недоступное значение не несёт value
    return f


def kb_provenance(record_locator: str, ingest_date: str, rules_sha: str,
                  kb_sha: str) -> list[dict]:
    return [
        {"source_id": "oncocore_kb", "record_locator": record_locator,
         "ingest_date": ingest_date, "raw_sha256": kb_sha},
        {"source_id": "kr_rf_russco",
         "record_locator": f"backend/assets/minzdrav_ru_onco.json@{guideline_version()}",
         "ingest_date": ingest_date, "raw_sha256": rules_sha},
    ]


def guideline_version() -> str:
    from backend import minzdrav_onco_interpreter as mi
    return mi.load_guideline().get("asset_version", "unknown")


# ---------------------------------------------------------------------------
def build_target(gene: str, now: str, snapshot_id: str, ingest_date: str,
                 rules_sha: str, kb_sha: str, structures_dir: Path,
                 rule_idx: dict[str, list[str]]) -> dict:
    kb = mk.CANCER_DRIVERS[gene]
    prov = kb_provenance(f"oncocore://kb/drivers/{gene}", ingest_date,
                         rules_sha, kb_sha)
    facts: list[dict] = []

    facts.append(fact("target.role", kb.get("role"), "onco_knowledge.CANCER_DRIVERS",
                      now, snapshot_id, prov))
    facts.append(fact("target.pathway", kb.get("pathway"),
                      "onco_knowledge.PATHWAY_TCGA", now, snapshot_id, prov))
    if kb.get("chrom") and kb.get("start") and kb.get("end"):
        facts.append(fact("target.locus.grch38", [kb["start"], kb["end"]],
                          "onco_knowledge.GRCH38 loci", now, snapshot_id, prov,
                          unit="bp",
                          note="approx gene span" if kb.get("precision") == "approx" else None))
    if kb.get("hotspots"):
        facts.append(fact("target.hotspots.canonical", kb["hotspots"],
                          "onco_knowledge.CANCER_DRIVERS.hotspots", now,
                          snapshot_id, prov))
    if kb.get("uniprot_acc"):
        facts.append(fact("target.uniprot.accession", kb["uniprot_acc"],
                          "onco_knowledge.CANCER_DRIVERS", now, snapshot_id, prov))
    if kb.get("length_aa"):
        facts.append(fact("target.length.aa", kb["length_aa"],
                          "onco_knowledge.CANCER_DRIVERS", now, snapshot_id,
                          prov, unit="aa"))
    if kb.get("domains"):
        facts.append(fact("target.domains", kb["domains"],
                          "onco_knowledge.CANCER_DRIVERS.domains", now,
                          snapshot_id, prov))
    acc = kb.get("uniprot_acc")
    cif = structures_dir / f"AF-{acc}.cif" if acc else None
    if cif and cif.exists():
        facts.append(fact("target.structure.alphafold", f"AF-{acc}-F1",
                          "alphafold_structure (local cache)", now,
                          snapshot_id,
                          provenance=[{
                              "source_id": "alphafold",
                              "source_url": f"https://alphafold.ebi.ac.uk/entry/{acc}",
                              "record_locator": f"AF-{acc}-F1",
                              "ingest_date": ingest_date,
                              "raw_sha256": sha256_file(cif)}],
                          note="mmCIF закэширован офлайн"))
    else:
        facts.append(fact("target.structure.alphafold", None,
                          "alphafold_structure (local cache)", now,
                          snapshot_id, prov, status="unavailable",
                          note="структура не в кэше — артефактный режим без сети"))
    matched = rule_idx.get(gene.upper())
    if matched:
        facts.append(fact("target.resistance.rules", sorted(matched),
                          "minzdrav_onco_interpreter.kb_summary (levels 1+2)",
                          now, snapshot_id, prov,
                          note="rule_id из resistance_rules снапшота"))
    facts.sort(key=lambda f: f["key"])
    return {"gene": gene, "facts": facts}


# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description="OncoCore KB snapshot emitter (schema v1)")
    ap.add_argument("--out", default=str(PROJECT_ROOT / "data" / "oncocore-snapshot-v1.json"))
    ap.add_argument("--now", default=None,
                    help="ISO datetime для детерминизма тестов (default: сейчас UTC)")
    ap.add_argument("--genes", default=None,
                    help="запятая-список символов; default: вся KB")
    ap.add_argument("--pretty", action="store_true")
    ap.add_argument("--prevalence", default=None,
                    help="путь к biomarker_prevalence_ru.json (default: backend/assets/…)")
    args = ap.parse_args()

    now_dt = datetime.fromisoformat(args.now) if args.now \
        else datetime.now(timezone.utc).replace(microsecond=0)
    now = now_dt.isoformat()
    ingest_date = now_dt.date().isoformat()

    rules_path = PROJECT_ROOT / "backend" / "assets" / "minzdrav_ru_onco.json"
    from backend import minzdrav_onco_interpreter as mi
    guideline = mi.load_guideline()

    rules_sha = sha256_file(rules_path)
    kb_sha = sha256_text(canonical(mk.CANCER_DRIVERS))
    input_hashes = {
        "kb_assets:minzdrav_ru_onco.json": rules_sha,
        "kb:cancer_drivers": kb_sha,
        "kb:pathways": sha256_text(canonical(mk.PATHWAYS_TCGA)),
        "kb:grch38": sha256_text(canonical(mk.GRCH38_CHROMS)),
        "kb:sbs_signatures": sha256_text(canonical(mk.SBS_SIGNATURE_ORDER)),
    }

    genes = sorted(args.genes.split(",")) if args.genes \
        else sorted(mk.CANCER_DRIVERS)
    unknown = [g for g in genes if g not in mk.CANCER_DRIVERS]
    if unknown:
        print(f"не из KB (пропущены): {unknown}", file=sys.stderr)
        genes = [g for g in genes if g in mk.CANCER_DRIVERS]

    rules = build_resistance_rules(guideline)
    rule_idx = gene_rules_index(rules)

    prevalence_path = Path(args.prevalence) if args.prevalence \
        else PROJECT_ROOT / "backend" / "assets" / "biomarker_prevalence_ru.json"
    biomarkers: list[dict] = []
    if prevalence_path.exists():
        pdata = json.loads(prevalence_path.read_text(encoding="utf-8"))
        if pdata.get("schema_version") != "1.0":
            print(f"prevalence: schema_version != 1.0 — раздел пропущен",
                  file=sys.stderr)
        else:
            for e in pdata.get("entries", []):
                if e.get("status") == "placeholder" and e.get("value") is not None:
                    print(f"prevalence: placeholder с value отброшен "
                          f"({e.get('biomarker_code')}/{e.get('cancer_type')})",
                          file=sys.stderr)
                    continue
                biomarkers.append(e)
            biomarkers.sort(key=canonical)
            input_hashes["kb_assets:biomarker_prevalence_ru.json"] = \
                sha256_file(prevalence_path)
    structures_dir = Path(args.structures_dir) if hasattr(args, "structures_dir") \
        else STRUCTURES_DIR

    targets: dict[str, dict] = {}
    for gene in genes:
        rec = build_target(gene, now, "", ingest_date, rules_sha, kb_sha,
                           structures_dir, rule_idx)
        targets[gene] = rec

    payload = {
        "schema_version": "1.0",
        "generated_at": None,          # исключается из hash
        "tool": {"name": "oncocore", "version": TOOL_VERSION,
                 "kb_version": mk.KB_VERSION, "kb_date": mk.KB_DATE},
        "input_hashes": input_hashes,
        "licenses": {
            "uniprot": {"name": "UniProtKB", "license": "CC-BY 4.0",
                        "source_url": "https://www.uniprot.org"},
            "alphafold": {"name": "AlphaFold DB", "license": "CC-BY 4.0",
                          "source_url": "https://alphafold.ebi.ac.uk"},
            "pdb": {"name": "RCSB PDB", "license": "CC0 1.0",
                    "source_url": "https://www.rcsb.org"},
            "civic": {"name": "CIViC", "license": "CC-BY 4.0",
                      "source_url": "https://civicdb.org"},
            "kb_assets": {"name": "OncoCore curatorial KB",
                          "license": "proprietary-curated (RUO)",
                          "source_url": "oncocore://kb",
                          "attribution": "источники см. backend/onco_knowledge.py docstring"},
        },
        "targets": targets,
        "resistance_rules": rules,
        "biomarkers": biomarkers,
        "lexicon_drafts": [],
        "counts": {},
    }

    # --- snapshot_id: канонический payload без generated_at, пустой snapshot_id
    hashable = json.loads(json.dumps(payload, ensure_ascii=False))
    hashable.pop("generated_at")

    def scrub(node):
        if isinstance(node, dict):
            node.pop("snapshot_id", None)
            for v in node.values():
                scrub(v)
        elif isinstance(node, list):
            for v in node:
                scrub(v)

    scrub(hashable)
    snapshot_id = sha256_text(canonical(hashable))
    payload["snapshot_id"] = snapshot_id
    payload["generated_at"] = now
    # подставляем snapshot_id во все provenance
    def fill(node):
        if isinstance(node, dict):
            if node.get("source_id") and "ingest_date" in node and "raw_sha256" in node:
                node["snapshot_id"] = snapshot_id
            for v in node.values():
                fill(v)
        elif isinstance(node, list):
            for v in node:
                fill(v)
    fill(payload)

    counts = {"targets_total": len(payload["targets"]), "facts_total": 0,
              "facts_known": 0, "facts_unavailable": 0,
              "resistance_rules_total": len(rules)}
    for rec in payload["targets"].values():
        for f in rec["facts"]:
            counts["facts_total"] += 1
            counts["facts_known" if f["status"] == "known"
                   else "facts_unavailable"] += 1
    payload["counts"] = counts

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False,
                              indent=2 if args.pretty else None,
                              sort_keys=True) + "\n", encoding="utf-8")
    print(f"snapshot: {out} | id {snapshot_id[:16]}… | targets {counts['targets_total']} | "
          f"facts {counts['facts_total']} (unavailable {counts['facts_unavailable']}) | "
          f"rules {counts['resistance_rules_total']}")


if __name__ == "__main__":
    main()
