"""Pan-oncological cohort statistics: TMB, co-mutation / mutual exclusivity
(Fisher + Benjamini-Hochberg), TCGA pathway damage, OncoPrint, therapy
matrix, PCA (drivers / COSMIC SBS basis) and the virtual 2D proteome gel.

All functions read committed analysis tables and return plain-JSON-able
payloads stored as ``stats_snapshots`` rows and served to Plotly/D3.
"""
from __future__ import annotations

import json
import math
from itertools import combinations
from typing import Dict, List, Optional

import numpy as np

from . import onco_knowledge as mk
from .config import ANALYSIS_DEFAULTS

# Therapy classes for the sample x therapy matrix (column order = UI order)
THERAPY_CLASSES_RU = [
    "ИТК EGFR/ALK/ROS1/RET", "BRAF/MEK", "Анти-HER2", "PI3K/AKT/mTOR",
    "PARP/HRD", "Иммунотерапия PD-1", "KRAS G12C", "TRK",
    "Гемато-ИТК FLT3/ABL/BTK", "Анти-EGFR (КРР)", "Резистентность",
]


def _samples(conn) -> List[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM samples WHERE included=1 ORDER BY sample_id")]


# ---------------------------------------------------------------------------
# 1. Cohort overview
# ---------------------------------------------------------------------------
def cohort_snapshot(conn) -> dict:
    samples = _samples(conn)
    tmb_vals = [s["tmb"] for s in samples if s["tmb"] is not None]

    def dist(values):
        arr = np.array([v for v in values if v is not None], dtype=float)
        if not len(arr):
            return {}
        q1, med, q3 = np.percentile(arr, [25, 50, 75])
        return {"min": float(arr.min()), "q1": round(float(q1), 1),
                "median": round(float(med), 1), "q3": round(float(q3), 1),
                "max": float(arr.max()), "mean": round(float(arr.mean()), 2),
                "iqr": round(float(q3 - q1), 1)}

    by_type: Dict[str, int] = {}
    by_group: Dict[str, int] = {}
    for s in samples:
        key = s["cancer_type_ru"] or s["cancer_type"] or "Не указано"
        by_type[key] = by_type.get(key, 0) + 1
        group = mk.CANCER_TYPES_RU.get((s["cancer_type"] or "").upper(), {}) \
            .get("tissue_group", "rare")
        by_group[group] = by_group.get(group, 0) + 1

    n = max(1, len(samples))
    totals = {
        "variants": conn.execute(
            "SELECT COUNT(*) FROM variants v JOIN samples s ON "
            "s.sample_id=v.sample_id WHERE s.included=1").fetchone()[0],
        "drivers": conn.execute(
            "SELECT COUNT(*) FROM variants v JOIN samples s ON "
            "s.sample_id=v.sample_id WHERE s.included=1 AND v.is_driver=1"
        ).fetchone()[0],
        "cnv": conn.execute("SELECT COUNT(*) FROM cnv_calls c JOIN samples s "
                            "ON s.sample_id=c.sample_id WHERE s.included=1"
                            ).fetchone()[0],
        "fusions": conn.execute("SELECT COUNT(*) FROM fusion_calls f JOIN "
                                "samples s ON s.sample_id=f.sample_id "
                                "WHERE s.included=1").fetchone()[0],
    }
    return {
        "n_samples": len(samples),
        "n_variants": totals["variants"],
        "n_drivers": totals["drivers"],
        "n_cnv": totals["cnv"],
        "n_fusions": totals["fusions"],
        "cancer_type_distribution": by_type,
        "tissue_groups": by_group,
        "tmb": dist(tmb_vals),
        "tmb_high_pct": round(100.0 * sum(1 for s in samples
                                          if s["tmb_status"] == "TMB-H") / n, 1),
        "msi_high_pct": round(100.0 * sum(1 for s in samples
                                          if s["msi_status"] == "MSI-H/dMMR") / n, 1),
        "hrd_pos_pct": round(100.0 * sum(1 for s in samples
                                         if s["hrd_status"] == "HRD+") / n, 1),
    }


# ---------------------------------------------------------------------------
# 2. TMB per nosology + mutational spectrum + signatures
# ---------------------------------------------------------------------------
def tmb_snapshot(conn) -> dict:
    samples = _samples(conn)
    per_type: Dict[str, List[float]] = {}
    for s in samples:
        key = s["cancer_type_ru"] or s["cancer_type"] or "Не указано"
        if s["tmb"] is not None:
            per_type.setdefault(key, []).append(float(s["tmb"]))

    box_data = []
    for key, vals in sorted(per_type.items()):
        arr = np.array(vals, dtype=float)
        box_data.append({
            "cancer_type_ru": key, "tmb_values": [round(v, 2) for v in vals],
            "median": round(float(np.median(arr)), 2) if len(arr) else None,
        })

    # 6-class substitution spectrum (canonical order) + Ti/Tv
    transitions = {("A", "G"), ("G", "A"), ("C", "T"), ("T", "C")}
    spectrum_6 = {cl: 0 for cl in mk._CLASSES}
    ti = tv = 0
    for row in conn.execute(
            "SELECT v.ref_allele, v.alt_allele FROM variants v "
            "JOIN samples s ON s.sample_id=v.sample_id WHERE s.included=1"):
        ref, alt = (row["ref_allele"] or "").upper(), (row["alt_allele"] or "").upper()
        if len(ref) != 1 or len(alt) != 1 or ref not in "ACGT" or alt not in "ACGT" \
                or ref == alt:
            continue
        if (ref, alt) in transitions:
            ti += 1
        else:
            tv += 1
        comp = str.maketrans("ACGT", "TGCA")
        r2 = ref if ref in "CT" else ref.translate(comp)
        a2 = alt if ref in "CT" else alt.translate(comp)
        klass = f"{r2}>{a2}"
        if klass in spectrum_6:
            spectrum_6[klass] += 1

    # cohort-aggregated COSMIC SBS weights (mean of per-sample normalised)
    agg: Dict[str, List[float]] = {}
    for s in samples:
        try:
            w = json.loads(s.get("sbs_weights_json") or "{}")
        except json.JSONDecodeError:
            w = {}
        for name, val in w.items():
            agg.setdefault(name, []).append(float(val))
    sbs_weights = {name: round(float(np.mean(v)), 4) for name, v in sorted(agg.items())}

    return {
        "box_data": box_data,
        "titv": {"transition": ti, "transversion": tv,
                 "ratio": round(ti / tv, 3) if tv else None},
        "spectrum_6": spectrum_6,
        "sbs_weights": sbs_weights,
        "threshold": ANALYSIS_DEFAULTS.get("tmb_high_threshold", 10.0),
    }


# ---------------------------------------------------------------------------
# 3. Co-mutation / mutual exclusivity (Fisher exact + BH)
# ---------------------------------------------------------------------------
def _fisher_2x2(a: int, b: int, c: int, d: int) -> tuple:
    from scipy.stats import fisher_exact
    odds, p = fisher_exact([[a, b], [c, d]])
    return float(odds), float(p)


def _bh_correct(pvals: List[float]) -> List[float]:
    n = len(pvals)
    order = sorted(range(n), key=lambda i: pvals[i])
    ranked = [pvals[i] for i in order]
    q = [1.0] * n
    prev = 1.0
    for rank in range(n, 0, -1):
        idx = order[rank - 1]
        val = min(prev, ranked[rank - 1] * n / rank)
        q[idx] = val
        prev = val
    return q


def comutation_snapshot(conn, top_n: int = 20) -> dict:
    samples = _samples(conn)
    if len(samples) < 3:
        return {"error": "недостаточно образцов (нужно >= 3)"}
    sample_ids = [s["sample_id"] for s in samples]

    drivers = [dict(r) for r in conn.execute(
        "SELECT gene, mutated_samples FROM gene_drivers "
        "ORDER BY mutated_samples DESC, driver_score DESC LIMIT ?", (top_n,))]
    genes = [d["gene"] for d in drivers]
    if len(genes) < 2:
        return {"error": "недостаточно драйверов"}

    alt_by_gene: Dict[str, set] = {g: set() for g in genes}
    for row in conn.execute(
            "SELECT DISTINCT v.sample_id, v.gene FROM variants v "
            "JOIN samples s ON s.sample_id=v.sample_id "
            "WHERE s.included=1 AND v.is_driver=1"):
        g = row["gene"]
        if g in alt_by_gene:
            alt_by_gene[g].add(row["sample_id"])
    for row in conn.execute(
            "SELECT sample_id, gene, cn_state FROM cnv_calls WHERE "
            "cn_state IN ('AMP','HOMDEL') AND is_driver=1"):
        g = row["gene"]
        if g in alt_by_gene:
            alt_by_gene[g].add(row["sample_id"])

    n = len(sample_ids)
    pairs = []
    pvals: List[float] = []
    for g1, g2 in combinations(genes, 2):
        a_set = alt_by_gene[g1]
        b_set = alt_by_gene[g2]
        both = len(a_set & b_set)
        only1 = len(a_set) - both
        only2 = len(b_set) - both
        neither = n - both - only1 - only2
        odds, p = _fisher_2x2(both, only1, only2, neither)
        pvals.append(p)
        pairs.append({"gene1": g1, "gene2": g2, "both": both,
                      "only1": only1, "only2": only2, "neither": max(0, neither),
                      "log2_or": round(math.log2(max(min(odds, 32.0), 1 / 32.0)), 3)
                      if odds > 0 else -5.0,
                      "p_value": p})

    qvals = _bh_correct(pvals)
    for pair, q in zip(pairs, qvals):
        pair["q_value"] = round(q, 5)
        if q < 0.05 and pair["log2_or"] > 0:
            pair["relation"] = "co_occurring"
        elif q < 0.05 and pair["log2_or"] < 0:
            pair["relation"] = "mutually_exclusive"
        else:
            pair["relation"] = "neutral"

    return {
        "genes": genes,
        "pairs": pairs,
        "n_samples": n,
        "note": "log2 OR ограничен [-5, 5]; значимость Фишера с поправкой Бенджамини-Хохберга",
    }


# ---------------------------------------------------------------------------
# 4. Pathway damage matrix
# ---------------------------------------------------------------------------
def pathways_snapshot(conn) -> dict:
    samples = _samples(conn)
    pathway_ids = list(mk.PATHWAYS_TCGA.keys())
    pathway_ru = {pid: mk.PATHWAYS_TCGA[pid]["name_ru"] for pid in pathway_ids}
    matrix = []
    hit_counts: Dict[str, int] = {pid: 0 for pid in pathway_ids}
    for s in samples:
        try:
            hits = json.loads(s.get("pathways_json") or "{}")
        except json.JSONDecodeError:
            hits = {}
        row = {"sample_id": s["sample_id"],
               "cancer_type_ru": s["cancer_type_ru"] or s["cancer_type"]}
        for pid in pathway_ids:
            damaged = bool((hits.get(pid) or {}).get("genes"))
            row[pid] = 1 if damaged else 0
            if damaged:
                hit_counts[pid] += 1
        matrix.append(row)
    n = max(1, len(samples))
    return {
        "pathway_ids": pathway_ids,
        "pathway_ru": pathway_ru,
        "matrix": matrix,
        "cohort_pct": {pid: round(100.0 * hit_counts[pid] / n, 1)
                       for pid in pathway_ids},
    }


# ---------------------------------------------------------------------------
# 5. OncoPrint data
# ---------------------------------------------------------------------------
def oncoprint_snapshot(conn, top_n: int = 25) -> dict:
    samples = _samples(conn)
    drivers = [dict(r) for r in conn.execute(
        "SELECT gene FROM gene_drivers ORDER BY mutated_samples DESC, "
        "driver_score DESC LIMIT ?", (top_n,))]
    genes = [d["gene"] for d in drivers]

    cells: Dict[str, Dict[str, str]] = {s["sample_id"]: {g: "none" for g in genes}
                                        for s in samples}
    for row in conn.execute(
            "SELECT v.sample_id, v.gene, v.variant_class FROM variants v "
            "JOIN samples s ON s.sample_id=v.sample_id "
            "WHERE s.included=1 AND v.is_driver=1"):
        srow = cells.get(row["sample_id"])
        if srow is None or row["gene"] not in srow:
            continue
        vc = (row["variant_class"] or "")
        state = ("truncating" if vc in ("nonsense", "frameshift", "splice")
                 else "missense")
        if srow[row["gene"]] not in ("none",):
            srow[row["gene"]] = "multi"
        else:
            srow[row["gene"]] = state
    for row in conn.execute(
            "SELECT sample_id, gene, cn_state FROM cnv_calls WHERE "
            "cn_state IN ('AMP','HOMDEL')"):
        srow = cells.get(row["sample_id"])
        if srow is None or row["gene"] not in srow:
            continue
        cur = srow[row["gene"]]
        new = "amp" if row["cn_state"] == "AMP" else "homdel"
        srow[row["gene"]] = "multi" if cur not in ("none",) else new
    for row in conn.execute(
            "SELECT sample_id, gene_5p, gene_3p FROM fusion_calls"):
        srow = cells.get(row["sample_id"])
        if srow is None:
            continue
        for g in ((row["gene_5p"] or "").upper(), (row["gene_3p"] or "").upper()):
            if g in srow:
                srow[g] = "fusion" if srow[g] == "none" else "multi"

    meta = [{"sample_id": s["sample_id"],
             "cancer_type_ru": s["cancer_type_ru"] or s["cancer_type"],
             "tmb": s["tmb"], "tmb_status": s["tmb_status"],
             "msi_status": s["msi_status"], "hrd_status": s["hrd_status"]}
            for s in samples]
    return {"genes": genes, "samples": [s["sample_id"] for s in samples],
            "cells": cells, "meta": meta}


# ---------------------------------------------------------------------------
# 6. Therapy matrix (from therapy_calls written by the КР МЗ РФ stage)
# ---------------------------------------------------------------------------
def therapy_snapshot(conn) -> dict:
    samples = _samples(conn)
    escat_rank = ["I-A", "I-B", "I-C", "II", "III", "IV", "V", "NONE"]

    def therapy_class_bucket(tc: str, drugs: str, effect: str) -> Optional[str]:
        tc_l = (tc or "").lower()
        if effect == "resistance":
            return "Резистентность"
        if "pd-1" in tc_l or "иммунотер" in tc_l:
            return "Иммунотерапия PD-1"
        if "trk" in tc_l:
            return "TRK"
        if "flt3" in tc_l or "abl" in tc_l or "btk" in tc_l:
            return "Гемато-ИТК FLT3/ABL/BTK"
        if "anti-egfr" in tc_l or "анти-egfr" in tc_l.lower():
            return "Анти-EGFR (КРР)"
        if "egfr" in tc_l or "alk" in tc_l or "ros1" in tc_l or "ret" in tc_l:
            return "ИТК EGFR/ALK/ROS1/RET"
        if "braf" in tc_l or "mek" in tc_l:
            return "BRAF/MEK"
        if "her2" in tc_l:
            return "Анти-HER2"
        if "pi3k" in tc_l or "akt" in tc_l or "mtor" in tc_l:
            return "PI3K/AKT/mTOR"
        if "parp" in tc_l or "hrd" in tc_l:
            return "PARP/HRD"
        if "kras g12c" in tc_l:
            return "KRAS G12C"
        return None

    cells: Dict[str, Dict[str, int]] = {s["sample_id"]: {c: 0 for c in THERAPY_CLASSES_RU}
                                        for s in samples}
    escat_counts: Dict[str, int] = {t: 0 for t in escat_rank}
    per_sample: Dict[str, dict] = {}
    for row in conn.execute("SELECT * FROM therapy_calls"):
        bucket = therapy_class_bucket(row["therapy_class"], row["drugs_ru"] or "",
                                      row["effect"] or "")
        srow = cells.get(row["sample_id"])
        if srow is not None and bucket:
            srow[bucket] = 1
        escat = row["escat_tier"] or "NONE"
        escat_counts[escat] = escat_counts.get(escat, 0) + 1
        ps = per_sample.setdefault(row["sample_id"], {"n_sensitivity": 0,
                                                      "n_resistance": 0,
                                                      "highest_escat": "NONE"})
        if (row["effect"] or "") == "resistance":
            ps["n_resistance"] += 1
        else:
            ps["n_sensitivity"] += 1
        rank = escat_rank.index(escat) if escat in escat_rank else len(escat_rank) - 1
        cur_rank = escat_rank.index(ps["highest_escat"]) \
            if ps["highest_escat"] in escat_rank else len(escat_rank) - 1
        if rank < cur_rank:
            ps["highest_escat"] = escat

    from . import minzdrav_onco_interpreter as mi
    return {
        "therapy_classes": THERAPY_CLASSES_RU,
        "samples": [s["sample_id"] for s in samples],
        "cells": cells,
        "escat_counts": escat_counts,
        "per_sample": per_sample,
        "guideline_meta": mi.guideline_meta(),
        "ruo": {"disclaimer": mi.RUO_DISCLAIMER,
                "confirm_note": mi.CONFIRM_NOTE},
    }


# ---------------------------------------------------------------------------
# 7. PCA (binary driver alterations OR COSMIC SBS weights)
# ---------------------------------------------------------------------------
def pca_snapshot(conn, basis: str = "drivers") -> dict:
    from sklearn.decomposition import PCA as SkPCA
    samples = _samples(conn)
    if len(samples) < 3:
        return {"error": "недостаточно образцов для PCA", "basis": basis}

    labels = [{"sample_id": s["sample_id"],
               "cancer_type_ru": s["cancer_type_ru"] or s["cancer_type"]}
              for s in samples]

    if basis == "sbs":
        names = mk.SBS_SIGNATURE_ORDER
        X = np.zeros((len(samples), len(names)), dtype=np.float32)
        for i, s in enumerate(samples):
            try:
                w = json.loads(s.get("sbs_weights_json") or "{}")
            except json.JSONDecodeError:
                w = {}
            for j, name in enumerate(names):
                X[i, j] = float(w.get(name, 0.0))
    else:
        drivers = [r["gene"] for r in conn.execute(
            "SELECT gene FROM gene_drivers ORDER BY mutated_samples DESC LIMIT 40")]
        X = np.zeros((len(samples), len(drivers)), dtype=np.float32)
        for row in conn.execute(
                "SELECT DISTINCT v.sample_id, v.gene FROM variants v "
                "JOIN samples s ON s.sample_id=v.sample_id "
                "WHERE s.included=1 AND v.is_driver=1"):
            if row["gene"] in drivers:
                X[sample_ids_idx(row["sample_id"], samples), drivers.index(row["gene"])] = 1.0
        for row in conn.execute(
                "SELECT sample_id, gene, cn_state FROM cnv_calls WHERE "
                "cn_state IN ('AMP','HOMDEL')"):
            if row["gene"] in drivers:
                X[sample_ids_idx(row["sample_id"], samples), drivers.index(row["gene"])] = 1.0

    if X.shape[1] < 2:
        return {"error": "недостаточно признаков для PCA", "basis": basis}
    pca = SkPCA(n_components=min(2, X.shape[0]))
    coords = pca.fit_transform(X)
    return {
        "basis": basis,
        "points": [{"sample_id": lb["sample_id"],
                    "cancer_type_ru": lb["cancer_type_ru"],
                    "x": round(float(coords[i, 0]), 3),
                    "y": round(float(coords[i, 1]), 3)}
                   for i, lb in enumerate(labels)],
        "explained": [round(float(v) * 100, 2)
                      for v in pca.explained_variance_ratio_],
    }


def sample_ids_idx(sample_id: str, samples: List[dict]) -> int:
    for i, s in enumerate(samples):
        if s["sample_id"] == sample_id:
            return i
    return 0


# ---------------------------------------------------------------------------
# 8. Virtual 2D proteome gel
# ---------------------------------------------------------------------------
def proteome_snapshot(conn, top_n: int = 20) -> dict:
    rows = [dict(r) for r in conn.execute(
        "SELECT id, gene, mutation_label, mw, delta_mw, pi, delta_pi, gravy, "
        "target_score, uniprot_acc, structure_path, pdb_entries, grantham_dist "
        "FROM proteins")]
    if not rows:
        return {"error": "белки ещё не собраны"}
    gel = [{"protein_id": r["id"], "gene": r["gene"],
            "mutation_label": r["mutation_label"],
            "mw": r["mw"], "pi": r["pi"],
            "score": r["target_score"], "abs_delta_pi": abs(r["delta_pi"] or 0.0)}
           for r in rows if r["mw"] and r["pi"]]
    top = sorted(rows, key=lambda r: -(r.get("target_score") or 0))[:top_n]
    n_structure = sum(1 for r in rows
                      if r.get("structure_path") or
                      (r.get("pdb_entries") or "") not in ("", "[]", None))
    return {
        "n_proteins": len(rows),
        "n_structure": n_structure,
        "virtual_2d_gel": gel,
        "top_targets": [{"protein_id": r["id"], "gene": r["gene"],
                         "mutation_label": r["mutation_label"],
                         "target_score": r["target_score"],
                         "mw": r["mw"], "delta_mw": r["delta_mw"],
                         "pi": r["pi"], "delta_pi": r["delta_pi"],
                         "grantham_dist": r["grantham_dist"],
                         "has_structure": bool(
                             r.get("structure_path") or r.get("pdb_entries"))}
                        for r in top],
    }


SNAPSHOT_KINDS = ("cohort", "tmb", "comutation", "pathways", "oncoprint",
                  "therapy", "pca", "proteome")


def all_snapshots(conn) -> Dict[str, dict]:
    """Compute every snapshot in one pass (pipeline stage 6)."""
    out = {}
    out["cohort"] = cohort_snapshot(conn)
    out["tmb"] = tmb_snapshot(conn)
    out["comutation"] = comutation_snapshot(conn)
    out["pathways"] = pathways_snapshot(conn)
    out["oncoprint"] = oncoprint_snapshot(conn)
    out["therapy"] = therapy_snapshot(conn)
    out["pca_drivers"] = pca_snapshot(conn, basis="drivers")
    out["pca_sbs"] = pca_snapshot(conn, basis="sbs")
    out["proteome"] = proteome_snapshot(conn)
    return out
