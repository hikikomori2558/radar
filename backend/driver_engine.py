"""Driver engine: cohort-level recurrence, pan-cancer breadth, hotspots,
protein-position Shannon entropy and positive-selection dN/dS.

The entropy and Nei-Gojobori maths are preserved from the original
conservation kernel and re-targeted at somatic positive selection:
``dN/dS > 1`` marks driver-level selection (missense hotspots in oncogenes,
truncating burden in tumour suppressors).
"""
from __future__ import annotations

import json
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import onco_knowledge as mk

# In the standard genetic code roughly 73-75 % of codon sites are
# nonsynonymous; the canonical N/S site ratio for mammalian coding sequence
# is ~2.7 (used to normalise mutation counts into dN/dS).
NS_SITE_RATIO = 2.7


def shannon_entropy(counts: np.ndarray) -> float:
    """Entropy (bits) from a vector of non-negative counts (any length)."""
    counts = np.asarray(counts, dtype=float)
    total = counts.sum()
    if total <= 0:
        return 0.0
    p = counts[counts > 0] / total
    return float(-(p * np.log2(p)).sum())


def _jc_correct(p: float, sites: float) -> float:
    """Jukes-Cantor correction for one class of sites."""
    if sites <= 0:
        return float("nan")
    arg = 1.0 - 4.0 / 3.0 * (p / sites)
    if arg <= 1e-9:
        return float("nan")
    return -0.75 * math.log(arg)


def ng86_dnds_counts(n_nonsyn: int, n_syn: int, n_sites: float,
                     s_sites: float, pseudo: float = 0.5) -> Tuple[float, float]:
    """Nei-Gojobori style dN/dS from variant counts.

    Works on somatic mutation counts instead of codon alignments: the
    observed nonsynonymous/synonymous mutations are normalised by the
    underlying N/S site ratio and JC-corrected. Pseudocounts keep genes with
    zero synonymous variants evaluable.
    """
    if n_sites <= 0 or s_sites <= 0:
        return float("nan"), float("nan")
    dn = _jc_correct(n_nonsyn + pseudo, n_sites)
    ds = _jc_correct(n_syn + pseudo, s_sites)
    if not (math.isfinite(dn) and math.isfinite(ds)) or ds <= 0:
        return float("nan"), float("nan")
    return dn, ds


def _hotspot_label(aa_pos: Optional[int]) -> Optional[str]:
    if aa_pos is None:
        return None
    return str(int(aa_pos))


def compute_drivers_worker(payload: dict) -> List[dict]:
    """Cohort-level driver statistics per gene.

    ``payload`` schema (prepared by the API layer from the SQLite tables):
    {
      "n_samples": int,                      # included samples
      "min_recurrence_pct": float,
      "genes": [{
         "gene": str, "chrom": str, "start": int, "end": int,
         "role": str, "pathway": str, "length_aa": int,
         "kb_hotspots": [int, ...],
         "variants": [{"sample_id", "cancer_type_ru", "aa_pos",
                       "variant_class", "hgvsp"}],
         "cnv_amp_count": int, "cnv_homdel_count": int, "fusion_count": int,
      }]
    }
    Returns a list of gene_rows for the ``gene_drivers`` table.
    """
    n_samples = max(1, int(payload.get("n_samples", 1)))
    genes = payload.get("genes", [])
    rows: List[dict] = []

    for g in genes:
        gene = g["gene"]
        variants: List[dict] = g.get("variants", [])
        kb = mk.CANCER_DRIVERS.get(gene, {})
        length_aa = g.get("length_aa") or kb.get("length_aa") or 500
        kb_hotspots = set(g.get("kb_hotspots") or kb.get("hotspots") or [])

        mutated_samples = len({v.get("sample_id") for v in variants
                               if v.get("sample_id")})
        prevalence = round(100.0 * mutated_samples / n_samples, 2)
        tumor_types = sorted({v.get("cancer_type_ru") or "" for v in variants
                              if v.get("cancer_type_ru")})

        n_missense = sum(1 for v in variants
                         if v.get("variant_class") == "missense")
        n_trunc = sum(1 for v in variants
                      if v.get("variant_class") in ("nonsense", "frameshift",
                                                    "splice"))
        n_inframe = sum(1 for v in variants
                        if v.get("variant_class") in ("inframe_del",
                                                      "inframe_insertion"))
        n_syn = sum(1 for v in variants
                    if v.get("variant_class") == "synonymous")
        n_total = len(variants)

        # ---- lollipop: mutations binned by protein position ---------------
        by_pos: Dict[int, dict] = {}
        for v in variants:
            pos = v.get("aa_pos")
            if pos is None:
                continue
            pos = int(pos)
            slot = by_pos.setdefault(pos, {"count": 0, "labels": [],
                                           "classes": {}, "is_hotspot": 0})
            slot["count"] += 1
            if v.get("hgvsp"):
                slot["labels"].append(v["hgvsp"])
            cls = v.get("variant_class") or "other"
            slot["classes"][cls] = slot["classes"].get(cls, 0) + 1
            if pos in kb_hotspots:
                slot["is_hotspot"] = 1
        lollipop = [{
            "aa_pos": pos,
            "hgvsp": slot["labels"][0] if slot["labels"] else "",
            "count": slot["count"],
            "variant_class": max(slot["classes"], key=slot["classes"].get),
            "is_hotspot": slot["is_hotspot"],
        } for pos, slot in sorted(by_pos.items())]

        # ---- hotspots -------------------------------------------------------
        hotspot_slots = [d for d in lollipop
                         if d["is_hotspot"] or d["count"] >= 2]
        hotspot_count = sum(d["count"] for d in hotspot_slots)
        hotspot_aa = ""
        if hotspot_slots:
            top = max(hotspot_slots, key=lambda d: d["count"])
            hotspot_aa = f"{top['hgvsp'].lstrip('p.')[:1]}{top['aa_pos']}" \
                if top["hgvsp"] else str(top["aa_pos"])

        # ---- Shannon entropy over mutated protein positions ------------------
        pos_counts = np.array([d["count"] for d in lollipop], dtype=float)
        n_pos = max(1, int(length_aa))
        if len(pos_counts) > 0 and n_total > 0:
            # entropy of the *distribution* (0 = single focused hotspot,
            # high = scattered passenger-like pattern), normalised to [0, 1]
            h_bits = shannon_entropy(pos_counts)
            h_max = math.log2(min(len(pos_counts), n_pos))
            entropy_norm = round(h_bits / h_max, 4) if h_max > 0 else 0.0
        else:
            entropy_norm = None
        shannon_h = round(float(shannon_entropy(pos_counts)), 4) \
            if len(pos_counts) > 0 else None

        # ---- positive selection dN/dS ---------------------------------------
        n_sites = float(n_pos) * NS_SITE_RATIO
        s_sites = float(n_pos)
        dn, ds = ng86_dnds_counts(n_missense + n_inframe, n_syn, n_sites, s_sites)
        dn_t, ds_t = ng86_dnds_counts(n_trunc, n_syn, n_sites, s_sites)
        dnds_missense = round(dn / ds, 3) if math.isfinite(dn) and math.isfinite(ds) and ds > 0 else None
        dnds_trunc = round(dn_t / ds_t, 3) if math.isfinite(dn_t) and math.isfinite(ds_t) and ds_t > 0 else None

        # ---- composite driver score (0..100) ---------------------------------
        score = _driver_score(prevalence=prevalence,
                              tumor_types_count=len(tumor_types),
                              entropy_norm=entropy_norm,
                              hotspot_fraction=(hotspot_count / n_total)
                              if n_total else 0.0,
                              dnds_missense=dnds_missense,
                              dnds_trunc=dnds_trunc,
                              in_kb=gene in mk.CANCER_DRIVERS,
                              n_total=n_total)

        rows.append({
            "gene": gene,
            "chrom": g.get("chrom") or kb.get("chrom", ""),
            "start": g.get("start") if g.get("start") is not None else kb.get("start"),
            "end": g.get("end") if g.get("end") is not None else kb.get("end"),
            "role": g.get("role") or kb.get("role", ""),
            "pathway": g.get("pathway") or kb.get("pathway", ""),
            "sample_count": n_samples,
            "mutated_samples": mutated_samples,
            "prevalence": prevalence,
            "tumor_types_count": len(tumor_types),
            # *_json fields go straight into TEXT columns
            "tumor_types_json": json.dumps(tumor_types, ensure_ascii=False),
            "variant_count": n_total,
            "cnv_amp_count": int(g.get("cnv_amp_count", 0)),
            "cnv_homdel_count": int(g.get("cnv_homdel_count", 0)),
            "fusion_count": int(g.get("fusion_count", 0)),
            "hotspot_aa": hotspot_aa,
            "hotspot_count": hotspot_count,
            "shannon_entropy": shannon_h,
            "entropy_norm": entropy_norm,
            "dn": round(dn, 5) if math.isfinite(dn) else None,
            "ds": round(ds, 5) if math.isfinite(ds) else None,
            "dnds_missense": dnds_missense,
            "dnds_truncating": dnds_trunc,
            "driver_score": score,
            "domains_json": json.dumps(kb.get("domains", []), ensure_ascii=False),
            "lollipop_json": json.dumps(lollipop, ensure_ascii=False),
        })

    rows.sort(key=lambda r: (-(r["driver_score"] or 0), -(r["mutated_samples"])))
    return rows


def _driver_score(*, prevalence: float, tumor_types_count: int,
                  entropy_norm: Optional[float], hotspot_fraction: float,
                  dnds_missense: Optional[float],
                  dnds_trunc: Optional[float], in_kb: bool,
                  n_total: int) -> Optional[float]:
    """Transparent 0..100 composite:
    recurrence (0..30) + pan-cancer breadth (0..20) + positive selection
    (0..20) + hotspot focus (0..15) + knowledge-base prior (0..15).
    """
    if n_total == 0:
        return None
    s_rec = 30.0 * min(1.0, prevalence / 20.0)
    s_breadth = 20.0 * min(1.0, tumor_types_count / 5.0)

    sel = 0.0
    for d in (dnds_missense, dnds_trunc):
        if d is not None and math.isfinite(d) and d > 0:
            # saturating transform: dN/dS 1 -> 0, 3+ -> full credit
            sel = max(sel, min(1.0, math.log2(max(d, 1e-6)) / math.log2(3.0)))
    s_sel = 20.0 * max(0.0, sel)

    focus = 0.0
    if entropy_norm is not None:
        focus = max(0.0, 1.0 - entropy_norm)          # low entropy = focused
    s_focus = 15.0 * min(1.0, 0.6 * focus + 0.4 * min(1.0, hotspot_fraction * 4))

    s_kb = 15.0 if in_kb else 0.0
    return round(s_rec + s_breadth + s_sel + s_focus + s_kb, 2)
