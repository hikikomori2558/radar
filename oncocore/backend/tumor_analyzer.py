"""Tumour sample analyzer: driver calling, VAF/CCF clonality, TMB, MSI, HRD,
96-trinucleotide spectrum + NNLS COSMIC SBS decomposition, pathway damage.

The heavy kernel ``analyze_sample_worker`` is a module-level function so it
can be dispatched to the ProcessPoolExecutor unchanged.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import onco_knowledge as mk
from .onco_client import AA3_TO_1

# classes that damage the protein (used for TMB normalisation + driver tests)
_NONSYN_CLASSES = {"missense", "nonsense", "frameshift", "inframe_del",
                   "inframe_insertion", "splice", "start_lost"}
_TRUNC_CLASSES = {"nonsense", "frameshift", "splice"}
_LOF_CLASSES = _TRUNC_CLASSES
_SPLICE_CLASSES = {"splice"}
# canonical POLE exonuclease-domain hotspots (S297, P286, V411, L432)
_POLE_EXO_HOTSPOTS = {286, 297, 411, 432}


# ---------------------------------------------------------------------------
# HGVS protein parsing -> (wt_aa, aa_pos, mut_aa, variant_class)
# ---------------------------------------------------------------------------
def parse_hgvs_short(hgvsp: str) -> Tuple[Optional[str], Optional[int],
                                          Optional[str], str]:
    """Parse ``p.L858R``, ``p.R248*``, ``p.E746_A750del``, ``p.K117fs``,
    ``L858R`` (and the three-letter variants) into a 4-tuple.

    Returns ``(wt_aa, aa_pos, mut_aa, variant_class)``; ``mut_aa`` is ``""``
    for deletions and ``"*"`` for nonsense; ``variant_class`` is ``""`` when
    the label is unrecognised.
    """
    from .onco_client import _parse_mutation_label
    parsed = _parse_mutation_label(hgvsp or "")
    if not parsed:
        return None, None, "", ""
    return (parsed.get("wt_aa") or None, parsed.get("aa_pos"),
            parsed.get("mut_aa") or "", parsed.get("variant_class") or "")


# ---------------------------------------------------------------------------
# Driver classification
# ---------------------------------------------------------------------------
def classify_variant(variant: dict) -> dict:
    """Attach driver flag/role/pathway/grantham/hotspot to one variant dict.

    A variant is a driver when its gene is in the knowledge base AND the
    change is damaging (missense / truncating / splice), or it hits a
    canonical hotspot codon, or it is a TERT promoter mutation.
    """
    from .onco_client import _parse_mutation_label
    gene = (variant.get("gene") or "").upper()
    out = {"is_driver": 0, "driver_role": "", "pathway": "",
           "grantham_dist": None, "is_hotspot": 0}
    kb = mk.CANCER_DRIVERS.get(gene)

    hgvsp = variant.get("hgvsp") or ""
    aa_pos = variant.get("aa_pos")
    wt = variant.get("wt_aa")
    mut = variant.get("mut_aa")
    vclass = (variant.get("variant_class") or "").lower()

    if (aa_pos is None or not wt) and hgvsp:
        wt_p, pos_p, mut_p, cls_p = parse_hgvs_short(hgvsp)
        if aa_pos is None:
            aa_pos = pos_p
        if not wt:
            wt = wt_p or ""
        if not mut:
            mut = mut_p or ""
        if vclass in ("", "somatic", "indel"):
            vclass = cls_p or vclass
    out["aa_pos"] = aa_pos
    out["wt_aa"] = wt or ""
    out["mut_aa"] = mut or ""
    out["variant_class"] = vclass

    # TERT promoter (somatic C228T / C250T) — driver regardless of KB entry
    chrom = (variant.get("chrom") or "")
    pos = variant.get("pos")
    if gene == "TERT" or (chrom == "chr5" and pos is not None and
                          abs(pos - mk.TERT_PROMOTER_SITES["C228T"]) <=
                          mk.TERT_PROMOTER_WINDOW):
        near = chrom == "chr5" and pos is not None and any(
            abs(pos - s) <= mk.TERT_PROMOTER_WINDOW
            for s in mk.TERT_PROMOTER_SITES.values())
        if near or vclass == "promoter":
            out.update({"is_driver": 1, "driver_role": "oncogene",
                        "pathway": "CELL_CYCLE"})
            return out

    if kb is None:
        return out
    out["driver_role"] = kb.get("role", "")
    out["pathway"] = kb.get("pathway", "")

    hotspots = kb.get("hotspots") or []
    if aa_pos is not None and int(aa_pos) in {int(h) for h in hotspots}:
        out["is_hotspot"] = 1

    damaging = vclass in _NONSYN_CLASSES or out["is_hotspot"] == 1
    if damaging and vclass not in ("synonymous",):
        out["is_driver"] = 1

    if wt and mut and wt != mut:
        gd = mk.grantham_distance(wt, mut)
        out["grantham_dist"] = gd
    return out


# ---------------------------------------------------------------------------
# Clonality (VAF -> cancer-cell fraction approximation)
# ---------------------------------------------------------------------------
def call_clonality(vaf: Optional[float], tumor_purity: Optional[float],
                   clonal_vaf_threshold: float) -> str:
    if vaf is None:
        return "unknown"
    if tumor_purity and tumor_purity > 0:
        ccf = min(1.0, 2.0 * float(vaf) / float(tumor_purity))
        return "clonal" if ccf >= clonal_vaf_threshold else "subclonal"
    return "clonal" if vaf >= clonal_vaf_threshold else "subclonal"


# ---------------------------------------------------------------------------
# 96-trinucleotide spectrum + NNLS COSMIC SBS decomposition
# ---------------------------------------------------------------------------
def build_sbs96(variants: List[dict]) -> np.ndarray:
    """96-vector of substitution counts; contexts are complement-normalised.

    When the trinucleotide context is unknown the variant's mass is spread
    uniformly over the 16 flanking contexts of its substitution class.
    """
    spec = np.zeros(96, dtype=float)
    class_start = {"C>A": 0, "C>G": 16, "C>T": 32, "T>A": 48, "T>C": 64,
                   "T>G": 80}
    for v in variants:
        ref = (v.get("ref_allele") or "").upper()
        alt = (v.get("alt_allele") or "").upper()
        ctx = (v.get("trinuc_context") or "").upper()
        if len(ref) == 1 and len(alt) == 1 and ref in "ACGT" and alt in "ACGT" \
                and ref != alt:
            idx = mk.sbs96_index(ref, alt, ctx) if len(ctx) == 3 else None
            if idx is not None:
                spec[idx] += 1.0
            else:
                # uniform distribution over the class's 16 flanks
                comp = str.maketrans("ACGT", "TGCA")
                r2 = ref if ref in "CT" else ref.translate(comp)
                klass = f"{r2}>{alt if ref in 'CT' else alt.translate(comp)}"
                base = class_start.get(klass)
                if base is not None:
                    spec[base:base + 16] += 1.0 / 16.0
    return spec


def nnls_signatures(spectrum: np.ndarray) -> Tuple[Dict[str, float], float]:
    """NNLS-decompose the observed 96-spectrum into COSMIC SBS signatures.

    Returns (weights dict normalised to sum=1.0, cosine similarity of the
    reconstruction against the observation).
    """
    from scipy.optimize import nnls
    names = mk.SBS_SIGNATURE_ORDER
    if spectrum.sum() <= 0:
        return {n: 0.0 for n in names}, 0.0
    matrix = np.column_stack([mk.COSMIC_SBS_SIGNATURES[n]["vector"] for n in names])
    coeffs, _ = nnls(matrix, spectrum)
    total = coeffs.sum()
    weights = {n: float(c / total) if total > 0 else 0.0
               for n, c in zip(names, coeffs)}
    recon = matrix @ coeffs
    denom = (np.linalg.norm(spectrum) * np.linalg.norm(recon))
    cosine = float(np.dot(spectrum, recon) / denom) if denom > 0 else 0.0
    return weights, round(cosine, 4)


# ---------------------------------------------------------------------------
# Marker logic (MSI / HRD)
# ---------------------------------------------------------------------------
def _inactivating(v: dict) -> bool:
    return (v.get("variant_class") or "").lower() in _LOF_CLASSES


def compute_msi_status(variants: List[dict], manual: Optional[str]) -> str:
    """MSI-H/dMMR when: MMR-gene inactivation, ultramutant POLE/POLD1,
    high frameshift share, or an explicit clinical label."""
    label = (manual or "").upper()
    if "MSI-H" in label or "DMMR" in label:
        return "MSI-H/dMMR"
    if label == "MSS":
        return "MSS"
    for v in variants:
        gene = (v.get("gene") or "").upper()
        if gene in mk.MMR_GENES and _inactivating(v):
            return "MSI-H/dMMR"
        if gene in mk.POLE_POLD1 and (v.get("aa_pos") in _POLE_EXO_HOTSPOTS):
            return "MSI-H/dMMR"
    nonsyn = [v for v in variants
              if (v.get("variant_class") or "").lower() in _NONSYN_CLASSES]
    if len(nonsyn) >= 10:
        fs = sum(1 for v in nonsyn
                 if (v.get("variant_class") or "").lower() == "frameshift")
        if fs / len(nonsyn) >= 0.2:
            return "MSI-H/dMMR"
    return "MSS"


def compute_hrd_status(variants: List[dict], cnvs: List[dict],
                       sbs_weights: Dict[str, float],
                       manual: Optional[str]) -> str:
    """HRD+ when: HRD-gene inactivation / homozygous deletion, SBS3 >= 0.25,
    or an explicit clinical label."""
    label = (manual or "").upper()
    if "HRD" in label:
        return "HRD+"
    if label == "HRP":
        return "HRP"
    for v in variants:
        if (v.get("gene") or "").upper() in mk.HRD_GENES and _inactivating(v):
            return "HRD+"
    for c in cnvs:
        if (c.get("gene") or "").upper() in mk.HRD_GENES \
                and (c.get("cn_state") or "") == "HOMDEL":
            return "HRD+"
    if sbs_weights.get("SBS3", 0.0) >= 0.25:
        return "HRD+"
    return "HRP"


# ---------------------------------------------------------------------------
# Pathway damage aggregation
# ---------------------------------------------------------------------------
def compute_pathway_damage(variants: List[dict], cnvs: List[dict],
                           fusions: List[dict]) -> Dict[str, dict]:
    """Per-pathway damage: {path_id: {"genes": [...], "n_alterations": int}}."""
    damage: Dict[str, dict] = {}
    for pid in mk.PATHWAYS_TCGA:
        damage[pid] = {"genes": set(), "n_alterations": 0}

    def hit(path_key: str, gene: str, weight: int = 1):
        entry = damage.get(path_key)
        if entry is not None:
            entry["genes"].add(gene)
            entry["n_alterations"] += weight

    for v in variants:
        gene = (v.get("gene") or "").upper()
        if not gene:
            continue
        kb_role = (mk.CANCER_DRIVERS.get(gene) or {}).get("role")
        vclass = (v.get("variant_class") or "").lower()
        damaging = vclass in _NONSYN_CLASSES
        pid = mk.PATHWAY_OF_GENE.get(gene) or \
            (mk.CANCER_DRIVERS.get(gene) or {}).get("pathway")
        if pid and damaging and (kb_role or v.get("is_driver")):
            hit(pid, gene)
    for c in cnvs:
        gene = (c.get("gene") or "").upper()
        state = (c.get("cn_state") or "")
        role = (mk.CANCER_DRIVERS.get(gene) or {}).get("role")
        pid = mk.PATHWAY_OF_GENE.get(gene) or \
            (mk.CANCER_DRIVERS.get(gene) or {}).get("pathway")
        if not pid or not role:
            continue
        if (state == "AMP" and role in ("oncogene", "dual")) or \
           (state == "HOMDEL" and role in ("tsg", "dual")):
            hit(pid, gene)
    for f in fusions:
        for g in ((f.get("gene_5p") or "").upper(), (f.get("gene_3p") or "").upper()):
            pid = mk.PATHWAY_OF_GENE.get(g) or \
                (mk.CANCER_DRIVERS.get(g) or {}).get("pathway")
            if pid:
                hit(pid, g)
    return {pid: {"genes": sorted(d["genes"]),
                  "n_alterations": d["n_alterations"]}
            for pid, d in damage.items()}


# ---------------------------------------------------------------------------
# Main per-sample worker (ProcessPoolExecutor entry point)
# ---------------------------------------------------------------------------
def analyze_sample_worker(payload: dict) -> dict:
    """Full analytical pass over one tumour sample. Returns a flat dict ready
    for the ``samples``/``variants`` tables + SBS/pathway payloads."""
    sample = payload["sample"]
    params = payload["params"]
    sample_id = sample.get("sample_id", "")
    purity = sample.get("tumor_purity")
    capture_mb = float(params.get("tmb_capture_mb", 38.0)) or 38.0
    tmb_high = float(params.get("tmb_high_threshold", 10.0))
    clonal_thr = float(params.get("clonal_vaf_threshold", 0.25))
    min_vaf = float(params.get("min_vaf", 0.02))

    markers = sample.get("markers") or {}
    manual_msi = markers.get("msi_status")
    manual_hrd = markers.get("hrd_status")
    manual_tmb = markers.get("tmb")

    variants: List[dict] = []
    classified: List[dict] = []
    for v in sample.get("variants", []):
        rec = dict(v)
        rec["sample_id"] = rec.get("sample_id") or sample_id
        rec.update(classify_variant(rec))
        if rec.get("vaf") is not None and rec["vaf"] < min_vaf:
            continue  # below the callable VAF threshold
        rec["clonality"] = call_clonality(rec.get("vaf"), purity, clonal_thr)
        classified.append(rec)
        variants.append({
            "sample_id": sample_id,
            "chrom": rec.get("chrom", ""),
            "pos": rec.get("pos"),
            "ref_allele": rec.get("ref_allele", ""),
            "alt_allele": rec.get("alt_allele", ""),
            "gene": rec.get("gene", ""),
            "transcript_id": rec.get("transcript_id", ""),
            "hgvsp": rec.get("hgvsp", ""),
            "hgvsc": rec.get("hgvsc", ""),
            "aa_pos": rec.get("aa_pos"),
            "wt_aa": rec.get("wt_aa", ""),
            "mut_aa": rec.get("mut_aa", ""),
            "variant_class": rec.get("variant_class", ""),
            "vaf": rec.get("vaf"),
            "depth": rec.get("depth"),
            "clonality": rec.get("clonality"),
            "is_driver": rec.get("is_driver", 0),
            "driver_role": rec.get("driver_role", ""),
            "pathway": rec.get("pathway", ""),
            "trinuc_context": rec.get("trinuc_context", ""),
            "grantham_dist": rec.get("grantham_dist"),
            "is_hotspot": rec.get("is_hotspot", 0),
        })

    nonsyn = [r for r in classified
              if (r.get("variant_class") or "").lower() in _NONSYN_CLASSES]
    n_drivers = sum(1 for r in classified if r.get("is_driver"))

    # ---- TMB ---------------------------------------------------------------
    tmb = None
    if manual_tmb is not None:
        try:
            tmb = float(manual_tmb)
        except (TypeError, ValueError):
            tmb = None
    if tmb is None and capture_mb > 0:
        tmb = round(len(nonsyn) / capture_mb, 2)
    if manual_tmb is not None:
        tmb_status = "TMB-H" if tmb is not None and tmb >= tmb_high else "TMB-L"
    else:
        tmb_status = ("TMB-H" if tmb is not None and tmb >= tmb_high
                      else "TMB-L")

    # ---- SBS / signatures ----------------------------------------------------
    spectrum = build_sbs96(classified)
    sbs_weights, cosine = nnls_signatures(spectrum)

    # ---- MSI / HRD ------------------------------------------------------------
    msi_status = compute_msi_status(classified, manual_msi)
    hrd_status = compute_hrd_status(classified, sample.get("cnvs", []),
                                    sbs_weights, manual_hrd)

    # ---- pathways ---------------------------------------------------------------
    pathways = compute_pathway_damage(classified, sample.get("cnvs", []),
                                      sample.get("fusions", []))

    return {
        "sample_id": sample_id,
        "n_variants": len(variants),
        "n_drivers": n_drivers,
        "tmb": tmb,
        "tmb_status": tmb_status,
        "msi_status": msi_status,
        "hrd_status": hrd_status,
        "sbs_weights": sbs_weights,
        "sbs_cosine": cosine,
        "sbs96": spectrum.tolist(),
        "pathways": pathways,
        "variants": variants,
    }
