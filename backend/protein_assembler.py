"""Protein biophysics and WT -> Mutant oncological passport assembly.

The computational core is inherited 1-to-1 from the original workbench:
* Henderson-Hasselbalch net charge (Bjellqvist-style pKa set),
* isoelectric point, molecular weight, GRAVY, aromaticity, extinction
  coefficient, Guruprasad instability index, Kyte-Doolittle hydrophobicity
  profile, sliding-window transmembrane prediction, amino-acid composition.

Oncology-specific additions:
* ``apply_somatic_mutation`` — GUARD-5-safe WT -> Mutant sequence building;
* Warburg-effect charge at tumour microenvironment pH (7.4 vs 6.5);
* Grantham physicochemical distance; onco-motif druggability scan;
* 9-mer / 15-mer neoantigen slicing with anchor scoring and strict
  [GUARD-1] identity to the wild-type peptide (0..100 % by residue matches);
* 7-factor ``onco_target_score`` with three scoring profiles.
"""
from __future__ import annotations

import json
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import onco_knowledge as mk

# ---------------------------------------------------------------------------
# pKa set (EMBOSS/Bjellqvist-style) and charge model
# ---------------------------------------------------------------------------
PKA = {
    "Nterm": 9.69, "Cterm": 2.34, "K": 10.5, "R": 12.4, "H": 6.0,
    "D": 3.86, "E": 4.25, "C": 8.33, "Y": 10.07,
}
KD_SCALE = {  # Kyte-Doolittle hydropathy
    "I": 4.5, "V": 4.2, "L": 3.8, "F": 2.8, "C": 2.5, "M": 1.9, "A": 1.8,
    "G": -0.4, "T": -0.7, "S": -0.8, "W": -0.9, "Y": -1.3, "P": -1.6,
    "H": -3.2, "E": -3.5, "Q": -3.5, "D": -3.5, "N": -3.5, "K": -3.9, "R": -4.5,
}
MOLECULAR_WEIGHTS = {  # average residue masses (Da), water added separately
    "A": 71.0788, "R": 156.1875, "N": 114.1038, "D": 115.0886, "C": 103.1388,
    "E": 129.1155, "Q": 128.1307, "G": 57.0519, "H": 137.1411, "I": 113.1594,
    "L": 113.1594, "K": 128.1741, "M": 131.1926, "F": 147.1766, "P": 97.1167,
    "S": 87.0782, "T": 101.1051, "W": 186.2132, "Y": 163.1760, "V": 99.1326,
}
EXTINCTION = {"W": 5500.0, "Y": 1490.0, "C_cystine": 125.0}

# ESCAT-like clinical tiers -> normalised clinical-evidence component
CLINICAL_TIER_SCORE = {
    "I-A": 1.0, "I-B": 0.9, "I-C": 0.8, "I": 0.8, "II": 0.7, "III": 0.5,
    "IV": 0.3, "V": 0.15, "NONE": 0.05,
}
_DRUGGABLE_MOTIFS = {"dfg", "hrd", "ras_pocket", "walker_a"}


def net_charge(seq: str, ph: float) -> float:
    """Henderson-Hasselbalch charge with the pKa set above."""
    pos = neg = 0.0
    n = len(seq)
    if n:
        pos += 1.0 / (1.0 + 10 ** (ph - PKA["Nterm"]))
        neg += 1.0 / (1.0 + 10 ** (PKA["Cterm"] - ph))
    for aa in seq:
        if aa == "K":
            pos += 1.0 / (1.0 + 10 ** (ph - PKA["K"]))
        elif aa == "R":
            pos += 1.0 / (1.0 + 10 ** (ph - PKA["R"]))
        elif aa == "H":
            pos += 1.0 / (1.0 + 10 ** (ph - PKA["H"]))
        elif aa == "D":
            neg += 1.0 / (1.0 + 10 ** (PKA["D"] - ph))
        elif aa == "E":
            neg += 1.0 / (1.0 + 10 ** (PKA["E"] - ph))
        elif aa == "C":
            neg += 1.0 / (1.0 + 10 ** (PKA["C"] - ph))
        elif aa == "Y":
            neg += 1.0 / (1.0 + 10 ** (PKA["Y"] - ph))
    return pos - neg


def isoelectric_point(seq: str) -> float:
    lo, hi = 2.0, 13.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if net_charge(seq, mid) > 0:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 2)


def molecular_weight(protein: str) -> float:
    return round(sum(MOLECULAR_WEIGHTS.get(a, 111.0) for a in protein) + 18.0153, 1)


def gravy(protein: str) -> float:
    vals = [KD_SCALE.get(a, 0.0) for a in protein]
    return round(float(np.mean(vals)), 3) if vals else 0.0


def aromaticity(protein: str) -> float:
    if not protein:
        return 0.0
    arom = sum(1 for a in protein if a in ("F", "W", "Y"))
    return round(arom / len(protein), 4)


def extinction_coefficient(protein: str) -> float:
    """Reduced (all Cys free) form, M-1 cm-1 at 280 nm."""
    w = protein.count("W")
    y = protein.count("Y")
    c_pairs = protein.count("C") // 2
    return round(w * EXTINCTION["W"] + y * EXTINCTION["Y"]
                 + c_pairs * EXTINCTION["C_cystine"], 0)


def instability_index(protein: str) -> Optional[float]:
    """Guruprasad et al. 1990 dipeptide weights (via Biopython's curated table).

    [GUARD-2] the DIWV[di[0]][di[1]] index order is strictly preserved.
    """
    from Bio.SeqUtils import ProtParamData
    seq = "".join(a for a in protein if a in "ACDEFGHIKLMNPQRSTVWY")
    if len(seq) < 2:
        return None
    try:
        score = 0.0
        for i in range(len(seq) - 1):
            di = seq[i:i + 2]
            if di[0] in ProtParamData.DIWV:
                score += ProtParamData.DIWV[di[0]][di[1]]
        return round(10.0 * score / len(seq), 2)
    except KeyError:
        return None


def hydrophobicity_profile(protein: str, step: int = 1) -> List[float]:
    """Kyte-Doolittle values per residue (downsampled for long proteins)."""
    vals = [KD_SCALE.get(a, 0.0) for a in protein]
    if step > 1:
        vals = [round(float(np.mean(vals[i:i + step])), 2)
                for i in range(0, len(vals), step)]
    return vals


def transmembrane_segments(protein: str, window: int = 19,
                           threshold: float = 1.6) -> List[Tuple[int, int]]:
    """Classic KD sliding-window TM prediction."""
    n = len(protein)
    out: List[Tuple[int, int]] = []
    if n < window:
        return out
    vals = np.array([KD_SCALE.get(a, 0.0) for a in protein])
    kernel = np.ones(window) / window
    smooth = np.convolve(vals, kernel, mode="valid")
    inside = smooth >= threshold
    i = 0
    while i < len(inside):
        if inside[i]:
            j = i
            while j < len(inside) and inside[j]:
                j += 1
            if (j - i) >= 15:
                out.append((i + 1, i + window + (j - i - 1)))
            i = j
        else:
            i += 1
    return out


def aa_composition(protein: str) -> Dict[str, float]:
    n = max(1, len(protein))
    return {a: round(100.0 * protein.count(a) / n, 2)
            for a in "ACDEFGHIKLMNPQRSTVWY"}


# ---------------------------------------------------------------------------
# WT -> Mutant sequence building  [GUARD-5]
# ---------------------------------------------------------------------------
def apply_somatic_mutation(wt_seq: str, aa_pos: Optional[int], wt_aa: str,
                           mut_aa: str, variant_class: str = "missense"
                           ) -> dict:
    """Build the mutant sequence; NEVER raises on isoform mismatch.

    Returns ``{"mut_seq", "isoform_mismatch", "isoform_note"}``. On a
    mismatch between the expected WT residue and the canonical UniProt
    isoform the WT sequence is returned unchanged with the mismatch flags
    set, so the pipeline keeps running with honest diagnostics.
    """
    note = ""
    mismatch = False
    vclass = (variant_class or "").lower()
    if aa_pos is None or aa_pos < 1 or aa_pos > len(wt_seq):
        mismatch = True
        note = (f"Позиция {aa_pos} вне границ каноничной изоформы "
                f"(длина {len(wt_seq)} а.о.)")
        return {"mut_seq": wt_seq, "isoform_mismatch": True, "isoform_note": note}
    actual = wt_seq[aa_pos - 1].upper()
    expected = (wt_aa or "").upper()
    if expected and expected != actual:
        mismatch = True
        note = (f"Ожидался {expected} в поз. {aa_pos}, "
                f"в каноничной изоформе UniProt — {actual}")
        return {"mut_seq": wt_seq, "isoform_mismatch": True, "isoform_note": note}

    if mut_aa == "*" or vclass in ("nonsense",):
        mut_seq = wt_seq[:aa_pos - 1]  # truncation at the stop codon
    elif vclass in ("inframe_del",):
        mut_seq = wt_seq[:aa_pos - 1] + wt_seq[aa_pos:]
    elif vclass in ("inframe_insertion",) and mut_aa:
        mut_seq = wt_seq[:aa_pos] + mut_aa + wt_seq[aa_pos:]
    elif mut_aa and mut_aa != actual:
        mut_seq = wt_seq[:aa_pos - 1] + mut_aa + wt_seq[aa_pos:]
    else:
        mut_seq = wt_seq
    return {"mut_seq": mut_seq, "isoform_mismatch": False, "isoform_note": note}


# ---------------------------------------------------------------------------
# Neoantigen slicing (9-mer MHC-I / 15-mer MHC-II)  [GUARD-1]
# ---------------------------------------------------------------------------
_STRONG_ANCHORS_P2 = set("LIMVFYW")
_STRONG_ANCHORS_P9 = set("LIMVFYWRK")
_HYDROPHOB = set("LIMVAWFC")


def peptide_identity_pct(a: str, b: str) -> float:
    """[GUARD-1] amino-acid identity STRICTLY in 0..100 % by residue matches:
    ``100.0 * matches / min(len(a), len(b))``. Raw substitution scores are
    NEVER divided by length."""
    if not a or not b:
        return 0.0
    matches = sum(1 for x, y in zip(a, b) if x == y)
    denom = min(len(a), len(b))
    pct = 100.0 * matches / denom if denom > 0 else 0.0
    return max(0.0, min(100.0, pct))


def _anchor_score(peptide: str, mut_offset: Optional[int],
                  wt_aa: str, mut_aa: str) -> float:
    """Heuristic MHC anchor score 0..10: P2 / C-terminal anchoring plus the
    Grantham impact of the substituted residue."""
    score = 0.0
    n = len(peptide)
    if n >= 9:
        if peptide[1] in _STRONG_ANCHORS_P2:
            score += 3.0
        if peptide[-1] in _STRONG_ANCHORS_P9:
            score += 3.0
    elif n >= 8:
        if peptide[1] in _STRONG_ANCHORS_P2:
            score += 2.5
        if peptide[-1] in _STRONG_ANCHORS_P9:
            score += 2.5
    if mut_offset is not None and 0 <= mut_offset < n:
        if mut_offset == 1:
            score += 1.5
        if mut_offset == n - 1:
            score += 1.5
        gd = mk.grantham_distance(wt_aa, mut_aa) or 0
        score += 1.0 * min(1.0, gd / 100.0)
    return round(min(10.0, score), 1)


def extract_neoantigens(wt_seq: str, mut_seq: str, aa_pos: Optional[int],
                        wt_aa: str = "", mut_aa: str = "") -> List[dict]:
    """All 9-mers (MHC-I) and 15-mers (MHC-II) overlapping the mutation.

    Each peptide carries physicochemistry, anchor score and the strict
    [GUARD-1] identity to the corresponding WT peptide.
    """
    out: List[dict] = []
    if not mut_seq or not aa_pos or aa_pos < 1 or aa_pos > len(mut_seq):
        return out
    idx0 = aa_pos - 1
    wt_mut_aa = wt_seq[idx0] if aa_pos <= len(wt_seq) else ""
    mt_mut_aa = mut_seq[idx0] if aa_pos <= len(mut_seq) else wt_mut_aa

    for length in (9, 15):
        for start in range(max(0, idx0 - length + 1),
                           min(idx0 + 1, max(0, len(mut_seq) - length + 1))):
            end = start + length
            mut_pep = mut_seq[start:end]
            if len(mut_pep) < length:
                continue
            # the WT counterpart: same window, unless the sequence length
            # diverged (truncation) — then pad from WT where possible
            if len(wt_seq) >= end:
                wt_pep = wt_seq[start:end]
            else:
                wt_pep = (wt_seq[start:] + "")
                wt_pep = wt_pep[:length]
            mut_offset = idx0 - start if 0 <= idx0 - start < length else None
            out.append({
                "length": length,
                "start": start + 1,
                "end": end,
                "mut_offset": (mut_offset + 1) if mut_offset is not None else None,
                "wt_peptide": wt_pep,
                "mut_peptide": mut_pep,
                "wt_aa": wt_mut_aa,
                "mut_aa": mt_mut_aa,
                "gravy": gravy(mut_pep),
                "charge_ph74": round(net_charge(mut_pep, 7.4), 2),
                "anchor_score": _anchor_score(mut_pep, mut_offset,
                                              wt_mut_aa, mt_mut_aa),
                "identity_to_wt_pct": round(peptide_identity_pct(mut_pep, wt_pep), 1),
            })
    out.sort(key=lambda d: (-d["length"], -d["anchor_score"]))
    return out


# ---------------------------------------------------------------------------
# Hotspot density profile for 3D colouring (0..1 over the protein length)
# ---------------------------------------------------------------------------
def hotspot_profile(wt_seq: str, lollipop, max_points: int = 400
                    ) -> List[float]:
    """Normalised mutation-density profile (0..1) along the protein.

    Accepts the lollipop as a list of slots or as the raw JSON TEXT column.
    """
    if not wt_seq:
        return []
    if isinstance(lollipop, str):
        try:
            lollipop = json.loads(lollipop)
        except json.JSONDecodeError:
            lollipop = []
    counts = np.zeros(len(wt_seq), dtype=float)
    for slot in lollipop or []:
        pos = slot.get("aa_pos")
        if pos and 1 <= int(pos) <= len(wt_seq):
            counts[int(pos) - 1] += slot.get("count", 1)
    if counts.max() > 0:
        counts /= counts.max()
    step = max(1, len(wt_seq) // max_points)
    if step == 1:
        return [round(float(x), 3) for x in counts]
    return [round(float(np.mean(counts[i:i + step])), 3)
            for i in range(0, len(counts), step)]


# ---------------------------------------------------------------------------
# 7-factor OncoTarget Score (transparent, weight-configurable)
# ---------------------------------------------------------------------------
def onco_target_score(driver_row: dict, protein_dict: dict,
                      has_structure: bool, clinical_tier: str,
                      weights: Dict[str, float]) -> Tuple[float, dict]:
    w = {k: float(v) for k, v in weights.items()}
    total_w = sum(w.values()) or 1.0

    prevalence = driver_row.get("prevalence", 0.0) or 0.0
    c_rec = min(1.0, prevalence / 20.0)

    breadth = driver_row.get("tumor_types_count", 0) or 0
    c_breadth = min(1.0, breadth / 5.0)

    dnds = driver_row.get("dnds_missense")
    if dnds is None:
        c_sel = 0.25
    elif dnds <= 0:
        c_sel = 0.0
    elif dnds <= 1.0:
        c_sel = max(0.0, (dnds - 0.5) * 0.5)   # near-neutral -> low
    else:
        c_sel = min(1.0, math.log2(dnds) / math.log2(3.0))

    motifs = protein_dict.get("motifs") or []
    motif_keys = {m.get("key") for m in motifs}
    c_drug = 1.0 if (motif_keys & _DRUGGABLE_MOTIFS) else \
        (0.6 if motif_keys else 0.3)

    c_struct = 1.0 if has_structure else 0.4

    c_clin = CLINICAL_TIER_SCORE.get((clinical_tier or "NONE").upper(), 0.05)

    neos = protein_dict.get("neoantigens") or []
    if neos:
        best_anchor = max(n.get("anchor_score", 0.0) for n in neos)
        c_neo = min(1.0, best_anchor / 10.0)
    else:
        c_neo = 0.1

    score = (w.get("recurrence", 0) * c_rec +
             w.get("pan_cancer_breadth", 0) * c_breadth +
             w.get("positive_selection", 0) * c_sel +
             w.get("druggability_motif", 0) * c_drug +
             w.get("structure_3d", 0) * c_struct +
             w.get("clinical_evidence", 0) * c_clin +
             w.get("neoantigen_potential", 0) * c_neo)
    return round(100.0 * score / total_w, 1), {
        "recurrence": round(c_rec, 3), "pan_cancer_breadth": round(c_breadth, 3),
        "positive_selection": round(c_sel, 3),
        "druggability_motif": round(c_drug, 3), "structure_3d": c_struct,
        "clinical_evidence": c_clin, "neoantigen_potential": round(c_neo, 3),
        "weights_used": w,
    }


# ---------------------------------------------------------------------------
# Worker kernel (ProcessPoolExecutor entry point)
# ---------------------------------------------------------------------------
def assemble_proteins_worker(payload: dict) -> dict:
    """Build WT -> Mutant protein passports.

    payload = {
      "params": {"target_weights": {...}},
      "targets": [{
         "gene", "mutation_label", "aa_pos", "wt_aa", "mut_aa",
         "variant_class", "wt_seq" (canonical UniProt isoform),
         "uniprot_acc", "product", "clinical_tier",
         "driver_row" (prevalence / breadth / dN/dS / lollipop),
         "civic_items"
      }]
    }
    Returns ``{"proteins": [...]}`` ready for the ``proteins`` table.
    """
    params = payload.get("params") or {}
    weights = params.get("target_weights") or {}
    out: List[dict] = []
    for t in payload.get("targets", []):
        wt_seq = (t.get("wt_seq") or "").strip()
        if not wt_seq or len(wt_seq) < 10:
            continue
        aa_pos = t.get("aa_pos")
        wt_aa = (t.get("wt_aa") or "").upper()
        mut_aa = (t.get("mut_aa") or "").upper()
        vclass = t.get("variant_class") or "missense"

        applied = apply_somatic_mutation(wt_seq, aa_pos, wt_aa, mut_aa, vclass)
        mut_seq = applied["mut_seq"]
        iso_mismatch = applied["isoform_mismatch"]
        iso_note = applied["isoform_note"]

        hydro_step = max(1, len(wt_seq) // 400)
        gd = mk.grantham_distance(wt_aa, mut_aa) if (wt_aa and mut_aa) else None

        driver_row = t.get("driver_row") or {}
        if isinstance(driver_row, list):  # tolerate a lollipop list directly
            driver_row = {"lollipop_json": json.dumps(driver_row)}
        neos = extract_neoantigens(wt_seq, mut_seq, aa_pos, wt_aa, mut_aa)
        motifs = mk.scan_onco_motifs(wt_seq)
        tm = transmembrane_segments(wt_seq)
        prof = hotspot_profile(wt_seq, driver_row.get("lollipop_json")
                               or driver_row.get("lollipop") or [])

        protein = {
            "gene": t.get("gene", ""),
            "mutation_label": t.get("mutation_label", ""),
            "aa_pos": aa_pos,
            "wt_aa": wt_aa,
            "mut_aa": mut_aa,
            "product": t.get("product", ""),
            "wt_seq": wt_seq,
            "mut_seq": mut_seq,
            "length": len(wt_seq),
            "mw": molecular_weight(wt_seq),
            "delta_mw": round(molecular_weight(mut_seq)
                              - molecular_weight(wt_seq), 1),
            "pi": isoelectric_point(wt_seq),
            "delta_pi": round(isoelectric_point(mut_seq)
                              - isoelectric_point(wt_seq), 2),
            "gravy": gravy(wt_seq),
            "delta_gravy": round(gravy(mut_seq) - gravy(wt_seq), 3),
            "instability": instability_index(wt_seq),
            "delta_instability": (
                round((instability_index(mut_seq) or 0.0)
                      - (instability_index(wt_seq) or 0.0), 2)
                if instability_index(wt_seq) is not None else None),
            "aromaticity": aromaticity(wt_seq),
            "extinction": extinction_coefficient(wt_seq),
            "charge_ph74": round(net_charge(wt_seq, 7.4), 2),
            "charge_ph65": round(net_charge(wt_seq, 6.5), 2),
            "delta_charge_ph74": round(net_charge(mut_seq, 7.4)
                                       - net_charge(wt_seq, 7.4), 2),
            "delta_charge_ph65": round(net_charge(mut_seq, 6.5)
                                       - net_charge(wt_seq, 6.5), 2),
            "grantham_dist": gd,
            "tm_count": len(tm),
            "tm_segments": [[a, b] for a, b in tm],
            "motifs": motifs,
            "aa_comp": aa_composition(wt_seq),
            "hydrophob": hydrophobicity_profile(wt_seq, step=hydro_step),
            "mut_hydrophob": hydrophobicity_profile(mut_seq, step=hydro_step),
            "hotspot_profile": prof,
            "neoantigens": neos,
            "variants_json": t.get("cohort_variants") or [],
            "isoform_mismatch": 1 if iso_mismatch else 0,
            "isoform_note": iso_note,
            "uniprot_acc": t.get("uniprot_acc", ""),
            "civic_items": t.get("civic_items") or [],
        }
        score, detail = onco_target_score(
            driver_row, protein, has_structure=bool(t.get("uniprot_acc")),
            clinical_tier=t.get("clinical_tier", "NONE"), weights=weights)
        protein["target_score"] = score
        protein["score_detail"] = detail
        out.append(protein)
    return {"proteins": out}
