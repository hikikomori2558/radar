"""Клинико-генетический интерпретационный слой для онкологии по КР МЗ РФ
(профильные нозологии) / RUSSCO / ESCAT / CIViC — RUO (research use only).

Правила загружаются из backend/assets/minzdrav_ru_onco.json, который был
составлен ПО БУКВЕ профильных клинических рекомендаций (источник истины —
только документы КР / RUSSCO; CIViC — живой фоллбэк уровня 3).

Юридическая гигиена: модуль носит строго информационно-справочный характер.
Никаких императивных врачебных назначений и дозировок — только нейтральные
аналитические формулировки со ссылками на разделы КР.

Трёхуровневый роутер:
  Уровень 1 — тканенезависимые (tumor-agnostic) маркеры;
  Уровень 2 — нозологические правила по КР МЗ РФ / RUSSCO (чувствительность
              + первичная/приобретённая резистентность);
  Уровень 3 — живой фоллбэк на CIViC (уровни доказательности A–E -> ESCAT I–V).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

ASSET_PATH = Path(__file__).resolve().parent / "assets" / "minzdrav_ru_onco.json"

ESCATA_RANK_DEFAULT = ["I-A", "I-B", "I-C", "II", "III", "IV", "V", "NONE"]

# Нозологические псевдонимы: правила уровня 2 применяются к кодам-синонимам.
NOSOLOGY_ALIASES: Dict[str, str] = {
    "LUAD": "LUAD", "LUSC": "LUAD", "NSCLC": "LUAD",
    "BRCA": "BRCA",
    "COAD": "CRC", "READ": "CRC", "CRC": "CRC",
    "SKCM": "SKCM",
    "STAD": "STAD", "PAAD": "PAAD",
    "KIRC": "KIRC", "KIRP": "KIRC",
    "PRAD": "PRAD",
    "OV": "OV",
    "UCEC": "UCEC",
    "GBM": "GBM", "LGG": "GBM",
    "THCA": "THCA",
    "BLCA": "BLCA",
    "HNSC": "HNSC",
    "GIST": "GIST", "SARC": "SARC",
    "LAML": "LAML", "AML": "LAML",
    "CML": "CML",
    "CLL": "CLL",
    "DLBC": "DLBC", "NHL": "DLBC",
    "OTHER": "OTHER",
}

RUO_DISCLAIMER = ("Информационно-аналитический модуль (RUO). Не является "
                  "медицинским изделием и системой поддержки принятия врачебных "
                  "решений, не содержит дозировок и врачебных назначений; "
                  "окончательная тактика определяется онкологическим консилиумом.")
CONFIRM_NOTE = ("Требуется подтверждение валидированным методом (NGS/ПЦР/IHC/"
                "FISH) и решение онкологического консилиума.")


@lru_cache(maxsize=1)
def load_guideline() -> dict:
    """Load and structurally validate the versioned JSON rules asset."""
    with open(ASSET_PATH, encoding="utf-8") as fh:
        data = json.load(fh)
    _validate(data)
    return data


def _validate(data: dict) -> None:
    required_top = ("asset_version", "metadata", "escat_rank",
                    "civic_level_to_escat", "tumor_agnostic", "nosology_rules")
    for key in required_top:
        if key not in data:
            raise ValueError(f"minzdrav_ru_onco.json: missing section '{key}'")
    if not data["metadata"].get("ruo_disclaimer"):
        raise ValueError("minzdrav_ru_onco.json: ruo_disclaimer missing")
    for i, rule in enumerate(data["tumor_agnostic"]):
        for key in ("id", "biomarker", "match", "effect"):
            if key not in rule:
                raise ValueError(f"tumor_agnostic[{i}]: missing '{key}'")
    seen = set()
    for block in data["nosology_rules"]:
        for rule in block.get("rules", []):
            rid = rule.get("id")
            if not rid:
                raise ValueError(f"nosology {block.get('cancer_type')}: rule id missing")
            if rid in seen:
                raise ValueError(f"minzdrav_ru_onco.json: duplicate rule id {rid}")
            seen.add(rid)


def guideline_meta() -> dict:
    m = load_guideline()["metadata"]
    return {"title": m["title"], "doc_type": m["doc_type"],
            "approval_year": m["approval_year"], "developers": m["developers"],
            "icd10": m["icd10"], "asset_version": load_guideline()["asset_version"],
            "ruo_disclaimer": m["ruo_disclaimer"],
            "classification_note": m.get("classification_note"),
            "source_asset": ASSET_PATH.name}


def kb_summary() -> dict:
    """Справочник правил для GET /api/kb/minzdrav (RUO)."""
    g = load_guideline()
    return {
        "meta": guideline_meta(),
        "escat_rank": g["escat_rank"],
        "n_tumor_agnostic": len(g["tumor_agnostic"]),
        "n_nosology_rules": sum(len(b.get("rules", [])) for b in g["nosology_rules"]),
        "tumor_agnostic": g["tumor_agnostic"],
        "nosology_rules": g["nosology_rules"],
        "civic_level_to_escat": g["civic_level_to_escat"],
        "ruo": {"disclaimer": RUO_DISCLAIMER, "confirm_note": CONFIRM_NOTE},
    }


# ---------------------------------------------------------------------------
# Rule matching engine
# ---------------------------------------------------------------------------
def _lof(vclass: str) -> bool:
    return (vclass or "").lower() in ("nonsense", "frameshift", "splice")


def _variants_for(ctx: dict, genes: List[str]) -> List[dict]:
    out = []
    for g in genes:
        out.extend(ctx["variants_by_gene"].get(g.upper(), []))
    return out


def _match(match: dict, ctx: dict) -> bool:
    """Evaluate one rule ``match`` clause against the sample context."""
    mtype = match.get("type")
    if mtype == "flag":
        return ctx["flags"].get(match.get("flag")) == match.get("equals")
    if mtype == "flag_or":
        return any(_match(m, ctx) for m in match.get("any", []))
    if mtype == "cnv":
        for c in ctx["cnvs"]:
            if (c.get("gene") or "").upper() == match.get("gene", "").upper() \
                    and (c.get("cn_state") or "") == match.get("state"):
                return True
        return False
    if mtype == "fusion":
        pairs = match.get("pair")
        for f in ctx["fusions"]:
            g5 = (f.get("gene_5p") or "").upper()
            g3 = (f.get("gene_3p") or "").upper()
            if pairs:
                if {g5, g3} == set(p.upper() for p in pairs):
                    return True
            p5 = [p.upper() for p in (match.get("partner_5p") or [])]
            p3 = [p.upper() for p in (match.get("partner_3p") or [])]
            genes = [g.upper() for g in (match.get("genes") or [])]
            if genes and (g5 in genes or g3 in genes):
                return True
            if p3 and g3 in p3:
                return True
            if p5 and g5 in p5:
                return True
        return False
    if mtype == "variant_or_cnv_lof":
        genes = [g.upper() for g in match.get("genes", [])]
        for v in _variants_for(ctx, genes):
            if _lof(v.get("variant_class")):
                return True
            if match.get("aa_pos_in") and v.get("aa_pos") in match["aa_pos_in"]:
                return True
            if match.get("hotspot_ok") and v.get("is_hotspot"):
                return True
        for c in ctx["cnvs"]:
            if (c.get("gene") or "").upper() in genes \
                    and (c.get("cn_state") or "") == "HOMDEL":
                return True
        return False
    if mtype in ("variant", "variant_or_flag"):
        gene = match.get("gene", "")
        genes = match.get("gene_in") or ([gene] if gene else [])
        vs = _variants_for(ctx, [g.upper() for g in genes])
        aa_in = match.get("aa_pos_in")
        mut_in = [m.upper() for m in (match.get("mut_aa_in") or [])]
        for v in vs:
            if aa_in is not None and v.get("aa_pos") not in aa_in:
                continue
            if mut_in and (v.get("mut_aa") or "").upper() not in mut_in:
                continue
            if match.get("hotspot_ok") and not (v.get("is_hotspot")
                                                or v.get("is_driver")):
                continue
            return True
        if mtype == "variant_or_flag":
            rx = match.get("hgvsp_regex")
            if rx:
                for v in vs:
                    if re.search(rx, (v.get("hgvsp") or ""), re.I):
                        return True
        return False
    if mtype == "hgvsp_regex":
        gene = match.get("gene", "")
        rx = re.compile(match.get("regex", ""), re.I)
        for v in ctx["variants_by_gene"].get(gene.upper(), []):
            if rx.search(v.get("hgvsp") or ""):
                return True
        return False
    if mtype == "fusion_or_variant":
        genes = [g.upper() for g in (match.get("genes") or [match.get("gene")])]
        for v in _variants_for(ctx, genes):
            if v.get("aa_pos") in (match.get("aa_pos_in") or []) or v.get("is_hotspot"):
                return True
        if _match({"type": "fusion", "genes": match.get("partner_3p",
                                                       match.get("genes"))}, ctx):
            return True
        return False
    return False


def _rule_context(rule: dict) -> dict:
    return {
        "id": rule.get("id"),
        "gene": rule.get("gene") or rule.get("biomarker") or "—",
        "biomarker": rule.get("biomarker")
        or f"{rule.get('gene', '')} {rule.get('match', {}).get('note', '')}".strip(),
        "effect": rule.get("effect", "sensitivity"),
        "therapy_class": rule.get("therapy_class", ""),
        "drugs_ru": rule.get("drugs_ru", []),
        "escat_tier": rule.get("escat_tier", "IV"),
        "kr_ref": rule.get("kr_ref", ""),
        "note_ru": rule.get("note_ru") or rule.get("alternative_note_ru", ""),
        "compromised_class": rule.get("compromised_class", ""),
    }


def _matched_positions(rule_match: dict, ctx: dict) -> Optional[int]:
    """First matching aa_pos (for the «Открыть в 3D» deep link)."""
    aa_in = rule_match.get("aa_pos_in")
    if aa_in:
        genes = rule_match.get("gene_in") or (
            [rule_match["gene"]] if rule_match.get("gene") else [])
        for g in genes:
            for v in ctx["variants_by_gene"].get(g.upper(), []):
                if v.get("aa_pos") in aa_in:
                    return v.get("aa_pos")
    gene = rule_match.get("gene")
    if gene:
        for v in ctx["variants_by_gene"].get(gene.upper(), []):
            if v.get("aa_pos"):
                return v.get("aa_pos")
    return None


# ---------------------------------------------------------------------------
# Main entry: interpret_sample
# ---------------------------------------------------------------------------
def interpret_sample(sample_meta: dict, variants: List[dict],
                     cnvs: List[dict], fusions: List[dict],
                     proteins_by_gene: Optional[Dict[str, int]] = None,
                     civic_by_gene: Optional[Dict[str, dict]] = None) -> dict:
    """Полная карточка 3-уровневой интерпретации одного образца (RUO)."""
    guideline = load_guideline()
    escat_rank = guideline.get("escat_rank", ESCATA_RANK_DEFAULT)

    ctx = {
        "flags": {
            "msi_status": sample_meta.get("msi_status"),
            "hrd_status": sample_meta.get("hrd_status"),
            "tmb_status": sample_meta.get("tmb_status"),
        },
        "variants_by_gene": {},
        "cnvs": cnvs or [],
        "fusions": fusions or [],
    }
    for v in variants or []:
        g = (v.get("gene") or "").upper()
        if g:
            ctx["variants_by_gene"].setdefault(g, []).append(v)

    cancer_code = (sample_meta.get("cancer_type") or "OTHER").upper()
    nosology_key = NOSOLOGY_ALIASES.get(cancer_code, "OTHER")

    sensitivity_matches: List[dict] = []
    resistance_alerts: List[dict] = []
    matched_ids = set()
    proteins_by_gene = proteins_by_gene or {}

    def add_rule(rule: dict, router_tier: str) -> None:
        if rule["id"] in matched_ids:
            return
        matched_ids.add(rule["id"])
        info = _rule_context(rule)
        gene = rule.get("gene") or (ctx["fusions"][0].get("gene_3p")
                                    if ctx["fusions"] else "") or ""
        protein_id = proteins_by_gene.get(gene.upper()) \
            if gene and gene != "—" else None
        aa_pos = _matched_positions(rule.get("match", {}), ctx)
        entry = {
            "router_tier": router_tier,
            "gene": info["gene"],
            "biomarker": info["biomarker"],
            "aa_pos": aa_pos,
            "protein_id": protein_id,
            "therapy_class": info["therapy_class"],
            "drugs_ru": info["drugs_ru"],
            "escat_tier": info["escat_tier"],
            "kr_ref": info["kr_ref"],
            "note_ru": info["note_ru"],
            "evidence_level": info["escat_tier"],
        }
        if info["effect"] == "resistance":
            entry.update({
                "compromised_class": info["compromised_class"],
                "alternative_note_ru": info["note_ru"],
            })
            resistance_alerts.append(entry)
        else:
            sensitivity_matches.append(entry)

    # ---- Уровень 1: тканенезависимые ---------------------------------------
    for rule in guideline["tumor_agnostic"]:
        if _match(rule["match"], ctx):
            add_rule({**rule, "gene": rule.get("match", {}).get("gene",
                                                                rule.get("biomarker"))},
                     "1 (tumor-agnostic)")

    # ---- Уровень 2: нозологические -------------------------------------------
    for block in guideline["nosology_rules"]:
        if block.get("cancer_type") != nosology_key:
            continue
        for rule in block.get("rules", []):
            if _match(rule["match"], ctx):
                add_rule(rule, "2 (КР МЗ РФ / RUSSCO)")

    # ---- Уровень 3: живой фоллбэк CIViC ---------------------------------------
    civic_fallback_items: List[dict] = []
    level_to_escat = guideline.get("civic_level_to_escat", {})
    covered_genes = {(s.get("gene") or "").upper() for s in sensitivity_matches} | \
                   {(r.get("gene") or "").upper() for r in resistance_alerts} | \
                   {rule.get("match", {}).get("gene", "").upper()
                    for rule in guideline["tumor_agnostic"]}
    for gene, civic in (civic_by_gene or {}).items():
        items = civic.get("items") if isinstance(civic, dict) else None
        if not items or civic.get("offline"):
            continue
        if gene.upper() in covered_genes:
            continue
        for it in items[:4]:
            civic_level = (it.get("evidence_level") or "E")
            escat = level_to_escat.get(str(civic_level), "V")
            civic_fallback_items.append({
                "router_tier": "3 (CIViC)",
                "gene": gene,
                "variant": it.get("variant", ""),
                "evidence_level": civic_level,
                "escat_tier": escat,
                "significance": it.get("significance"),
                "disease": it.get("disease", ""),
                "therapies_ru": it.get("therapies") or [],
                "citation": it.get("citation", ""),
                "protein_id": proteins_by_gene.get(gene.upper()),
            })

    def escat_rank_of(entry: dict) -> int:
        return escat_rank.index(entry.get("escat_tier", "NONE")) \
            if entry.get("escat_tier") in escat_rank else len(escat_rank) - 1

    all_entries = sensitivity_matches + resistance_alerts + civic_fallback_items
    highest_escat = min((e.get("escat_tier", "NONE") for e in all_entries),
                        key=lambda t: escat_rank.index(t) if t in escat_rank
                        else len(escat_rank) - 1) if all_entries else "NONE"

    notice = ("Выявленные маркеры соотнесены с уровнями доказательности ESCAT / "
              "КР МЗ РФ / RUSSCO справочно. Для маркеров уровня 3 данные "
              "подтянуты из CIViC (не из КР). "
              + CONFIRM_NOTE) if all_entries else (
        "Терапевтически значимых маркеров по КР МЗ РФ / RUSSCO / CIViC "
        "не выявлено. " + CONFIRM_NOTE)

    return {
        "sample_id": sample_meta.get("sample_id"),
        "cancer_type": cancer_code,
        "cancer_type_ru": sample_meta.get("cancer_type_ru") or cancer_code,
        "nosology_key": nosology_key,
        "highest_escat": highest_escat,
        "biomarkers_summary": {
            "tmb": sample_meta.get("tmb"),
            "tmb_status": sample_meta.get("tmb_status"),
            "msi_status": sample_meta.get("msi_status"),
            "hrd_status": sample_meta.get("hrd_status"),
        },
        "sensitivity_matches": sensitivity_matches,
        "resistance_alerts": resistance_alerts,
        "civic_fallback_items": civic_fallback_items,
        "guideline": guideline_meta(),
        "ruo": {
            "disclaimer": RUO_DISCLAIMER,
            "notice": notice,
            "confirm_note": CONFIRM_NOTE,
        },
    }
