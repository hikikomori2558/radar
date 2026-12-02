"""Export centre: WT/Mut FASTA, neoantigen FASTA, annotated MAF, CSV packs,
multi-sheet XLSX, full JSON snapshot and a standalone Russian HTML report.

Every export is generated on demand from committed analysis tables and cached
in ``data/export``; downloads are streamed by the API layer.
"""
from __future__ import annotations

import csv
import html
import io
import json
from pathlib import Path
from typing import List, Optional

from . import database as db

EXPORT_DIR_NAME = "export"


def _export_dir(data_dir: Path) -> Path:
    d = data_dir / EXPORT_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fasta(records: List[tuple]) -> str:
    out = []
    for header, seq in records:
        out.append(f">{header}")
        s = seq or ""
        for i in range(0, len(s), 70):
            out.append(s[i:i + 70])
        if not s:
            out.append("")
    return "\n".join(out) + "\n"


def _json_loads_safe(text: Optional[str], default):
    try:
        return json.loads(text) if text else default
    except (json.JSONDecodeError, TypeError):
        return default


# ---------------------------------------------------------------------------
# 1. FASTA: WT -> Mutant pairs
# ---------------------------------------------------------------------------
def export_wt_mut_fasta(conn) -> str:
    rows = conn.execute(
        "SELECT gene, mutation_label, wt_seq, mut_seq FROM proteins "
        "ORDER BY gene, id").fetchall()
    records = []
    for r in rows:
        label = (r["mutation_label"] or "WT").replace(" ", "_")
        records.append((f"{r['gene']}_WT", r["wt_seq"] or ""))
        records.append((f"{r['gene']}_{label}", r["mut_seq"] or ""))
    return _fasta(records)


# ---------------------------------------------------------------------------
# 2. FASTA: neoantigens
# ---------------------------------------------------------------------------
def export_neoantigens_fasta(conn) -> str:
    rows = conn.execute(
        "SELECT gene, mutation_label, neoantigens_json FROM proteins "
        "ORDER BY gene").fetchall()
    records = []
    for r in rows:
        neos = _json_loads_safe(r["neoantigens_json"], [])
        for i, n in enumerate(neos):
            records.append((
                f"{r['gene']}_{(r['mutation_label'] or 'mut').replace(' ', '_')}"
                f"|{n['length']}mer|pos={n['start']}-{n['end']}"
                f"|anchor={n.get('anchor_score', 0)}|id_wt={n.get('identity_to_wt_pct', 0)}%",
                n.get("mut_peptide", "")))
    return _fasta(records)


# ---------------------------------------------------------------------------
# 3. Annotated TCGA MAF
# ---------------------------------------------------------------------------
MAF_COLUMNS = [
    "Hugo_Symbol", "Chromosome", "Start_Position", "End_Position",
    "Reference_Allele", "Tumor_Seq_Allele2", "Variant_Classification",
    "Variant_Type", "HGVSp", "Protein_position", "Amino_acids",
    "Tumor_Sample_Barcode", "t_depth", "t_alt_count", "t_vaf", "is_driver",
    "driver_role", "pathway", "is_hotspot", "clonality", "grantham_dist",
]


def export_maf(conn) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter="\t", lineterminator="\n")
    w.writerow(["#version 2.4.1 — OncoCore Workbench annotated MAF (RUO)"])
    w.writerow(MAF_COLUMNS)
    for r in conn.execute(
            "SELECT * FROM variants ORDER BY sample_id, chrom, pos"):
        ref, alt = r["ref_allele"] or "", r["alt_allele"] or ""
        vtype = ("SNP" if len(ref) == len(alt) == 1
                 else "DEL" if len(ref) > len(alt)
                 else "INS" if len(alt) > len(ref) else "INDEL")
        depth = r["depth"]
        vaf = r["vaf"]
        alt_count = int(round(depth * vaf)) if (depth and vaf is not None) else None
        w.writerow([
            r["gene"] or "Unknown", (r["chrom"] or "").replace("chr", ""),
            r["pos"], (r["pos"] or 0) + max(1, len(ref)) - 1, ref, alt,
            r["variant_class"], vtype, r["hgvsp"] or "",
            r["aa_pos"], f"{r['wt_aa']}>{r['mut_aa']}" if r["wt_aa"] else "",
            r["sample_id"], depth, alt_count, vaf,
            r["is_driver"], r["driver_role"], r["pathway"],
            r["is_hotspot"], r["clonality"], r["grantham_dist"],
        ])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 4-9. CSV packs
# ---------------------------------------------------------------------------
def export_csv(conn, kind: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)

    if kind == "drivers":
        w.writerow(["gene", "chrom", "start", "end", "role", "pathway",
                    "mutated_samples", "prevalence_pct", "tumor_types_count",
                    "tumor_types", "variant_count", "cnv_amp", "cnv_homdel",
                    "fusions", "hotspot_aa", "hotspot_count", "shannon_entropy",
                    "dn", "ds", "dnds_missense", "dnds_truncating", "driver_score"])
        for r in conn.execute("SELECT * FROM gene_drivers ORDER BY "
                              "driver_score DESC"):
            tt = _json_loads_safe(r["tumor_types_json"], [])
            w.writerow([r["gene"], r["chrom"], r["start"], r["end"], r["role"],
                        r["pathway"], r["mutated_samples"], r["prevalence"],
                        r["tumor_types_count"], ";".join(tt), r["variant_count"],
                        r["cnv_amp_count"], r["cnv_homdel_count"], r["fusion_count"],
                        r["hotspot_aa"], r["hotspot_count"], r["shannon_entropy"],
                        r["dn"], r["ds"], r["dnds_missense"], r["dnds_truncating"],
                        r["driver_score"]])

    elif kind == "variants":
        w.writerow(["sample_id", "chrom", "pos", "ref", "alt", "gene",
                    "transcript", "hgvsp", "hgvsc", "aa_pos", "wt_aa", "mut_aa",
                    "variant_class", "vaf", "depth", "clonality", "is_driver",
                    "driver_role", "pathway", "trinuc_context", "grantham_dist",
                    "is_hotspot"])
        for r in conn.execute("SELECT * FROM variants ORDER BY sample_id, gene, pos"):
            w.writerow([r[c] for c in ("sample_id", "chrom", "pos", "ref_allele",
                                       "alt_allele", "gene", "transcript_id",
                                       "hgvsp", "hgvsc", "aa_pos", "wt_aa",
                                       "mut_aa", "variant_class", "vaf", "depth",
                                       "clonality", "is_driver", "driver_role",
                                       "pathway", "trinuc_context",
                                       "grantham_dist", "is_hotspot")])

    elif kind == "cnv_fusions":
        w.writerow(["type", "sample_id", "gene", "chrom", "start", "end",
                    "state/detail", "log2_ratio", "copy_number", "gene_5p",
                    "chrom_5p", "gene_3p", "chrom_3p", "fusion_name",
                    "in_frame", "is_driver", "pathway"])
        for r in conn.execute("SELECT * FROM cnv_calls ORDER BY sample_id, gene"):
            w.writerow(["CNV", r["sample_id"], r["gene"], r["chrom"], r["start"],
                        r["end"], r["cn_state"], r["log2_ratio"],
                        r["copy_number"], "", "", "", "", "", "",
                        r["is_driver"], r["pathway"]])
        for r in conn.execute("SELECT * FROM fusion_calls ORDER BY sample_id"):
            w.writerow(["FUSION", r["sample_id"], "", r["chrom_5p"], r["pos_5p"],
                        "", r["fusion_name"], "", "", r["gene_5p"], r["chrom_5p"],
                        r["gene_3p"], r["chrom_3p"], r["fusion_name"],
                        r["in_frame"], r["is_driver"], r["pathway"]])

    elif kind == "therapies":
        w.writerow(["sample_id", "tier", "gene", "biomarker", "effect",
                    "therapy_class", "drugs_ru", "escat_tier", "kr_ref",
                    "note_ru", "Уровень ESCAT / КР МЗ РФ RUO"])
        for r in conn.execute("SELECT * FROM therapy_calls ORDER BY sample_id, id"):
            w.writerow([r["sample_id"], r["router_tier"], r["gene"],
                        r["biomarker"], r["effect"], r["therapy_class"],
                        r["drugs_ru"], r["escat_tier"], r["kr_ref"],
                        r["note_ru"],
                        f"{r['escat_tier']} ({r['router_tier']}, RUO)"])

    elif kind == "signatures":
        from . import onco_knowledge as mk
        from .tumor_analyzer import build_sbs96, nnls_signatures
        w.writerow(["sample_id", "cosine_similarity"] + mk.SBS96_LABELS +
                   [f"SBS::{n}" for n in mk.SBS_SIGNATURE_ORDER])
        for row in conn.execute(
                "SELECT sample_id FROM samples WHERE included=1 ORDER BY sample_id"):
            sid = row["sample_id"]
            vars_ = [dict(r) for r in conn.execute(
                "SELECT ref_allele, alt_allele, trinuc_context FROM variants "
                "WHERE sample_id=?", (sid,))]
            spec = build_sbs96(vars_)
            weights, cosine = nnls_signatures(spec)
            w.writerow([sid, cosine] + [round(v, 4) for v in spec.tolist()] +
                       [round(weights.get(n, 0.0), 4)
                        for n in mk.SBS_SIGNATURE_ORDER])

    elif kind == "docking_pack":
        w.writerow(["protein_id", "gene", "mutation_label", "aa_pos", "wt_aa",
                    "mut_aa", "grantham_dist", "is_hotspot", "mw", "delta_mw",
                    "pi", "delta_pi", "gravy", "delta_gravy", "instability",
                    "delta_instability", "charge_ph74", "charge_ph65",
                    "delta_charge_ph74", "delta_charge_ph65", "tm_count",
                    "motif_keys", "target_score", "uniprot_acc", "pdb_entries"])
        for r in conn.execute("SELECT * FROM proteins ORDER BY target_score DESC"):
            motifs = _json_loads_safe(r["motifs"], [])
            pdb = _json_loads_safe(r["pdb_entries"], [])
            prof = _json_loads_safe(r["hotspot_profile"], [])
            w.writerow([r["id"], r["gene"], r["mutation_label"], r["aa_pos"],
                        r["wt_aa"], r["mut_aa"], r["grantham_dist"],
                        1 if prof and max(prof) >= 0.99 else 0,
                        r["mw"], r["delta_mw"], r["pi"], r["delta_pi"],
                        r["gravy"], r["delta_gravy"], r["instability"],
                        r["delta_instability"], r["charge_ph74"],
                        r["charge_ph65"], r["delta_charge_ph74"],
                        r["delta_charge_ph65"], r["tm_count"],
                        ";".join(m.get("key", "") for m in motifs),
                        r["target_score"], r["uniprot_acc"],
                        ";".join(p.get("entry_id", "") for p in pdb[:5])])
    else:
        raise ValueError(f"unknown csv kind {kind}")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 10. XLSX workbook
# ---------------------------------------------------------------------------
def export_xlsx(conn, path: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1D4ED8")

    def sheet(ws, title, header, rows):
        ws.title = title
        ws.append(header)
        for c in ws[1]:
            c.font = head_font
            c.fill = head_fill
        for row in rows:
            ws.append([str(v) if isinstance(v, (dict, list)) else v for v in row])
        ws.freeze_panes = "A2"
        widths = []
        for i in range(len(header)):
            cells = [len(str(r[i])) for r in rows if i < len(r)]
            widths.append(max(12, min(46, (max(cells) if cells else 10) + 2)))
        for i, width in enumerate(widths, start=1):
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = width

    samples = conn.execute(
        "SELECT sample_id, patient_id, study_id, cancer_type, cancer_type_ru, "
        "icd10, tumor_purity, tmb, tmb_status, msi_status, hrd_status, "
        "n_variants, n_drivers, n_cnv, n_fusions, source, status FROM samples "
        "ORDER BY sample_id").fetchall()
    sheet(wb.active, "Образцы",
          ["Sample ID", "Пациент", "Исследование", "Нозология", "Нозология (RU)",
           "МКБ-10", "Чистота опухоли", "TMB", "TMB-статус", "MSI", "HRD",
           "Варианты", "Драйверы", "CNV", "Слияния", "Источник", "Статус"],
          [[c for c in r] for r in samples])

    drivers = conn.execute(
        "SELECT gene, chrom, role, pathway, mutated_samples, prevalence, "
        "tumor_types_count, hotspot_aa, hotspot_count, shannon_entropy, "
        "dnds_missense, dnds_truncating, driver_score FROM gene_drivers "
        "ORDER BY driver_score DESC").fetchall()
    sheet(wb.create_sheet(), "Драйверы",
          ["Ген", "Хромосома", "Роль", "Путь", "Образцов", "Встречаемость %",
           "Локализаций", "Горячая точка", "ГЧ мутаций", "Энтропия H",
           "dN/dS миссенс", "dN/dS усекающ.", "Индекс драйвера"],
          [[c for c in r] for r in drivers])

    variants = conn.execute(
        "SELECT sample_id, gene, chrom, pos, hgvsp, variant_class, vaf, depth, "
        "clonality, is_driver, is_hotspot, grantham_dist FROM variants "
        "ORDER BY sample_id, gene LIMIT 30000").fetchall()
    sheet(wb.create_sheet(), "Варианты",
          ["Образец", "Ген", "Хром", "Позиция", "HGVSp", "Класс", "VAF",
           "Глубина", "Клональность", "Драйвер", "Горячая точка", "Грантам"],
          [[c for c in r] for r in variants])

    cnv = conn.execute("SELECT sample_id, gene, chrom, start, end, cn_state, "
                       "log2_ratio FROM cnv_calls ORDER BY sample_id").fetchall()
    fus = conn.execute("SELECT sample_id, fusion_name, chrom_5p, pos_5p, "
                       "chrom_3p, pos_3p, in_frame, is_driver FROM fusion_calls "
                       "ORDER BY sample_id").fetchall()
    sheet(wb.create_sheet(), "CNV и слияния",
          ["Образец", "Ген", "Хром", "Начало", "Конец", "Состояние", "log2",
           "Слияние", "Хром 5'", "Поз 5'", "Хром 3'", "Поз 3'", "In-frame",
           "Драйвер"],
          [[c for c in r] for r in cnv] +
          [["", "", "", "", "", "", "", r[1], r[2], r[3], r[4], r[5], r[6], r[7]]
           for r in fus])

    proteins = conn.execute(
        "SELECT gene, mutation_label, aa_pos, wt_aa, mut_aa, length, mw, "
        "delta_mw, pi, delta_pi, gravy, delta_gravy, instability, "
        "delta_instability, charge_ph74, charge_ph65, grantham_dist, "
        "isoform_mismatch, target_score, uniprot_acc FROM proteins "
        "ORDER BY target_score DESC").fetchall()
    sheet(wb.create_sheet(), "Белки WT-Mut",
          ["Ген", "Мутация", "Позиция", "WT", "Mut", "Длина а.о.", "MW",
           "ΔMW", "pI", "ΔpI", "GRAVY", "ΔGRAVY", "Нестабильность", "ΔНестаб.",
           "Заряд pH 7.4", "Заряд pH 6.5 (Варбург)", "Грантам",
           "Несоответствие изоформы", "OncoTarget Score", "UniProt"],
          [[c for c in r] for r in proteins])

    neo_rows = []
    for r in conn.execute("SELECT gene, mutation_label, neoantigens_json FROM "
                          "proteins ORDER BY gene").fetchall():
        for n in _json_loads_safe(r["neoantigens_json"], []):
            neo_rows.append([r["gene"], r["mutation_label"], n["length"],
                             n["start"], n["end"], n.get("mut_offset"),
                             n.get("wt_peptide", ""), n.get("mut_peptide", ""),
                             n.get("anchor_score", 0),
                             n.get("identity_to_wt_pct", 0)])
    sheet(wb.create_sheet(), "Неоантигены",
          ["Ген", "Мутация", "Длина (9/15)", "Начало", "Конец", "Смещение мут.",
           "WT-пептид", "Мутантный пептид", "Якорный балл",
           "Идентичность к WT %"],
          neo_rows)

    # КР МЗ РФ / RUSSCO / CIViC (RUO)
    mz_rows = []
    for r in conn.execute("SELECT * FROM therapy_calls ORDER BY sample_id, id"):
        mz_rows.append([r["sample_id"], r["router_tier"], r["gene"],
                        r["biomarker"], r["effect"], r["therapy_class"],
                        r["drugs_ru"], r["escat_tier"], r["kr_ref"],
                        r["note_ru"]])
    sheet(wb.create_sheet(), "КР Минздрава (RUO)",
          ["Образец", "Уровень роутера", "Ген", "Биомаркер", "Эффект",
           "Класс терапии", "Препараты (RU)", "ESCAT", "Ссылка КР", "Примечание"],
          mz_rows)

    wb.save(path)
    return path


# ---------------------------------------------------------------------------
# 11. Full JSON snapshot
# ---------------------------------------------------------------------------
def export_json_snapshot(conn) -> dict:
    from . import stats_and_onco as so

    def rows(q):
        return db.rows_to_dicts(conn.execute(q).fetchall())

    samples = rows("SELECT sample_id, patient_id, study_id, cancer_type, "
                   "cancer_type_ru, icd10, tmb, tmb_status, msi_status, "
                   "hrd_status, n_variants, n_drivers, n_cnv, n_fusions, "
                   "source, status FROM samples")
    return {
        "platform": "OncoCore Workbench",
        "reference": "GRCh38",
        "samples": samples,
        "drivers": rows("SELECT * FROM gene_drivers"),
        "variants": rows("SELECT sample_id, chrom, pos, gene, hgvsp, "
                         "variant_class, vaf, clonality, is_driver, is_hotspot "
                         "FROM variants LIMIT 30000"),
        "cnv_calls": rows("SELECT * FROM cnv_calls"),
        "fusion_calls": rows("SELECT * FROM fusion_calls"),
        "therapy_calls": rows("SELECT * FROM therapy_calls"),
        "proteins": rows("SELECT id, gene, mutation_label, aa_pos, wt_aa, mut_aa,"
                         " mw, delta_mw, pi, delta_pi, gravy, delta_gravy, "
                         "instability, delta_instability, charge_ph74, "
                         "charge_ph65, grantham_dist, tm_count, motifs, "
                         "target_score, score_detail, uniprot_acc, "
                         "isoform_mismatch, isoform_note FROM proteins"),
        "snapshots": rows("SELECT kind, payload, run_id FROM stats_snapshots"),
        "stats": so.all_snapshots(conn) if samples else {},
    }


# ---------------------------------------------------------------------------
# 12. Standalone Russian HTML report (no CDN, inline SVG only)
# ---------------------------------------------------------------------------
def _svg_scatter(points: List[dict], x_key: str, y_key: str, title: str,
                 width: int = 560, height: int = 320) -> str:
    pts = [p for p in points if p.get(x_key) is not None and p.get(y_key) is not None]
    if not pts:
        return f"<p class='muted'>{html.escape(title)} — нет данных</p>"
    xs = [p[x_key] for p in pts]
    ys = [p[y_key] for p in pts]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    if x_max == x_min:
        x_max = x_min + 1
    if y_max == y_min:
        y_max = y_min + 1
    pad, w, h = 48, width, height
    max_score = max((p.get("score") or 0) for p in pts) or 1.0

    def X(v):
        return pad + (v - x_min) / (x_max - x_min) * (w - 2 * pad)

    def Y(v):
        return h - pad - (v - y_min) / (y_max - y_min) * (h - 2 * pad)

    parts = [f"<svg viewBox='0 0 {w} {h}' role='img' class='chart'>",
             f"<text x='{w/2}' y='18' text-anchor='middle' class='chart-title'>"
             f"{html.escape(title)}</text>"]
    for gx in range(5):
        v = x_min + (x_max - x_min) * gx / 4
        parts.append(f"<line x1='{X(v):.1f}' y1='{pad}' x2='{X(v):.1f}' "
                     f"y2='{h-pad}' stroke='#CBD5E1' stroke-width='1'/>")
        parts.append(f"<text x='{X(v):.1f}' y='{h-pad+14}' text-anchor='middle' "
                     f"class='tick'>{v:.4g}</text>")
    for gy in range(5):
        v = y_min + (y_max - y_min) * gy / 4
        parts.append(f"<line x1='{pad}' y1='{Y(v):.1f}' x2='{w-pad}' "
                     f"y2='{Y(v):.1f}' stroke='#CBD5E1' stroke-width='1'/>")
        parts.append(f"<text x='{pad-6}' y='{Y(v)+4:.1f}' text-anchor='end' "
                     f"class='tick'>{v:.4g}</text>")
    for p in pts:
        score = (p.get("score") or 0) / max_score
        r = 3 + 4 * score
        color = "#1D4ED8" if score > 0.66 else ("#0F766E" if score > 0.33
                                                else "#999999")
        parts.append(f"<circle cx='{X(p[x_key]):.1f}' cy='{Y(p[y_key]):.1f}' "
                     f"r='{r:.1f}' fill='{color}' fill-opacity='0.75'/>")
    parts.append("</svg>")
    parts.append("<div class='legend'><div class='legend-item'><span "
                 "style='color:#1D4ED8'>&#9679;</span> высокий OncoTarget Score"
                 "</div><div class='legend-item'><span style='color:#0F766E'>"
                 "&#9679;</span> средний</div><div class='legend-item'><span "
                 "style='color:#999999'>&#9679;</span> низкий</div></div>")
    return "".join(parts)


def export_html_report(conn, path: Path) -> Path:
    from . import stats_and_onco as so
    from . import minzdrav_onco_interpreter as mi

    cohort = so.cohort_snapshot(conn)
    tmb = so.tmb_snapshot(conn)
    proteome = so.proteome_snapshot(conn, top_n=20)
    gel = proteome.get("virtual_2d_gel", [])

    gel_chart = _svg_scatter(gel, "pi", "mw",
                             "Виртуальный 2D-гель протеома (pI × MW)")

    drivers = [dict(r) for r in conn.execute(
        "SELECT gene, role, pathway, prevalence, tumor_types_count, "
        "dnds_missense, driver_score FROM gene_drivers "
        "ORDER BY driver_score DESC LIMIT 25")]
    driver_rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(r.get(k) or ''))}</td>"
                         for k in ("gene", "role", "pathway", "prevalence",
                                   "tumor_types_count", "dnds_missense",
                                   "driver_score")) + "</tr>"
        for r in drivers)

    sample_rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(s[k] or ''))}</td>" for k in (
            "sample_id", "cancer_type_ru", "tmb", "tmb_status", "msi_status",
            "hrd_status", "n_variants", "n_drivers")) + "</tr>"
        for s in [dict(r) for r in conn.execute(
            "SELECT sample_id, cancer_type_ru, tmb, tmb_status, msi_status, "
            "hrd_status, n_variants, n_drivers FROM samples ORDER BY sample_id")])

    therapy_rows = "".join(
        "<tr><td>" + html.escape(str(r["sample_id"] or "")) + "</td>"
        "<td>" + html.escape(str(r["gene"] or "")) + "</td>"
        "<td>" + html.escape(str(r["biomarker"] or "")) + "</td>"
        "<td>" + html.escape(str(r["effect"] or "")) + "</td>"
        "<td>" + html.escape(str(r["therapy_class"] or "")) + "</td>"
        "<td>" + html.escape(str(r["drugs_ru"] or "")) + "</td>"
        "<td><b>" + html.escape(str(r["escat_tier"] or "")) + "</b></td>"
        "<td class='muted'>" + html.escape(str(r["kr_ref"] or "")) + "</td></tr>"
        for r in conn.execute("SELECT * FROM therapy_calls ORDER BY sample_id, id"))

    gmeta = mi.guideline_meta()
    sbs = tmb.get("sbs_weights", {})
    spec_total = sum(tmb.get("spectrum_6", {}).values()) or 1
    bars = "".join(
        f"<div class='bar-row'><span class='bar-label'>{html.escape(k)}</span>"
        f"<div class='bar-track'><div class='bar-fill' "
        f"style='width:{100*v/spec_total:.1f}%'></div></div>"
        f"<span class='bar-value'>{v}</span></div>"
        for k, v in sorted(tmb.get("spectrum_6", {}).items(), key=lambda kv: -kv[1]))
    sbs_rows = "".join(
        f"<div class='bar-row'><span class='bar-label'>{html.escape(k)}</span>"
        f"<div class='bar-track'><div class='bar-fill' "
        f"style='width:{100*v:.1f}%'></div></div>"
        f"<span class='bar-value'>{v:.3f}</span></div>"
        for k, v in sorted(sbs.items(), key=lambda kv: -kv[1]) if v > 0.001)

    doc = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>OncoCore Workbench — отчёт анализа онкокогорты</title>
<style>
 body{{font-family:'IBM Plex Sans',Inter,system-ui,sans-serif;margin:0;background:#F4F5F7;color:#111827}}
 .wrap{{max-width:1100px;margin:0 auto;padding:32px}}
 h1{{font-size:22px;letter-spacing:-.01em}} h2{{font-size:15px;margin-top:36px;border-bottom:1px solid #DFE3E8;padding-bottom:6px}}
 table{{border-collapse:collapse;width:100%;font-size:12.5px;background:#fff}}
 th,td{{border:1px solid #DFE3E8;padding:5px 8px;text-align:left}}
 th{{background:#F9FAFB;font-weight:600}}
 .grid{{display:grid;grid-template-columns:1fr 1fr;gap:20px}}
 .card{{background:#fff;border:1px solid #DFE3E8;border-radius:6px;padding:14px}}
 .muted{{color:#525C68;font-size:12px}}
 .chart{{width:100%;height:auto}} .chart-title{{font-size:12px;fill:#111827}}
 .tick{{font-size:9.5px;fill:#525C68;font-family:'IBM Plex Mono',monospace}}
 .bar-row{{display:flex;align-items:center;gap:8px;margin:3px 0;font-size:11.5px}}
 .bar-label{{width:60px;font-family:monospace}}
 .bar-track{{flex:1;background:#F4F5F7;border:1px solid #DFE3E8;height:12px}}
 .bar-fill{{background:#1D4ED8;height:100%}}
 .legend-item{{display:inline-block;font-size:11px;margin-right:12px}}
 .ruo-strip{{border:1px solid #B45309;background:#FFFBEB;padding:10px 14px;border-radius:6px;font-size:12px;margin:12px 0}}
 kbd{{font-family:'IBM Plex Mono',monospace}}
</style></head><body><div class="wrap">
<h1>OncoCore Workbench — отчёт анализа онкокогорты</h1>
<p class="muted">Система координат: GRCh38 (hg38). Отчёт собран из зафиксированных
таблиц анализа — автономный, без внешних ресурсов.</p>
<div class="ruo-strip"><b>RUO.</b> {html.escape(mi.RUO_DISCLAIMER)} {html.escape(mi.CONFIRM_NOTE)}</div>
<h2>Когорта</h2>
<div class="card"><p><b>{cohort.get('n_samples', 0)}</b> образцов ·
вариантов <b>{cohort.get('n_variants', 0)}</b> · драйверов <b>{cohort.get('n_drivers', 0)}</b> ·
CNV <b>{cohort.get('n_cnv', 0)}</b> · слияний <b>{cohort.get('n_fusions', 0)}</b></p>
<p>Медианный TMB: <b>{cohort.get('tmb', {}).get('median', '–')}</b> мут./Мб ·
TMB-H: <b>{cohort.get('tmb_high_pct', 0)}%</b> ·
MSI-H: <b>{cohort.get('msi_high_pct', 0)}%</b> ·
HRD+: <b>{cohort.get('hrd_pos_pct', 0)}%</b></p>
<p class="muted">Нозологии: {html.escape(json.dumps(cohort.get('cancer_type_distribution', {}), ensure_ascii=False))}</p></div>
<h2>Образцы</h2>
<table><tr><th>Образец</th><th>Нозология</th><th>TMB</th><th>Статус</th>
<th>MSI</th><th>HRD</th><th>Варианты</th><th>Драйверы</th></tr>{sample_rows}</table>
<h2>Мутационный спектр и сигнатуры COSMIC</h2>
<div class="grid"><div class="card"><p>Ti/Tv: <b>{tmb.get('titv', {}).get('ratio')}</b>
(транзиции {tmb.get('titv', {}).get('transition', 0)} / трансверсии {tmb.get('titv', {}).get('transversion', 0)})</p>
{bars}</div>
<div class="card"><p>Агрегированные вклады сигнатур COSMIC SBS (NNLS):</p>{sbs_rows or "<p class='muted'>нет данных</p>"}</div></div>
<h2>Топ драйверов когорты</h2>
<table><tr><th>Ген</th><th>Роль</th><th>Путь</th><th>Встречаемость %</th>
<th>Локализаций</th><th>dN/dS миссенс</th><th>Индекс драйвера</th></tr>{driver_rows}</table>
<h2>Виртуальный 2D-гель протеома</h2>
<div class="card">{gel_chart}</div>
<h2>Клинико-генетическая интерпретация по КР Минздрава РФ / RUSSCO (RUO)</h2>
<p class="muted">Источник: {html.escape(gmeta['title'])} ({html.escape(str(gmeta['approval_year']))} г.;
{html.escape('; '.join(gmeta['developers']))}). Трёхуровневый роутер:
тканенезависимые маркеры → нозологические правила → фоллбэк CIViC.</p>
<table><tr><th>Образец</th><th>Ген</th><th>Биомаркер</th><th>Эффект</th>
<th>Класс терапии</th><th>Препараты (RU)</th><th>ESCAT</th><th>Ссылка КР</th></tr>
{therapy_rows or "<tr><td colspan='8' class='muted'>маркеры не выявлены</td></tr>"}</table>
<p class="muted">OncoCore Workbench · драйверы: COSMIC Cancer Gene Census-подобный
кураторский набор · сигнатуры: COSMIC SBS · клинико-генетическая интерпретация:
КР МЗ РФ / RUSSCO / ESCAT / CIViC — RUO.</p>
</div></body></html>"""
    path.write_text(doc, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------
EXPORT_KINDS = {
    "wt_mut_fasta": ("wt_mut_proteins.fasta", lambda conn: export_wt_mut_fasta(conn)),
    "neoantigens_fasta": ("neoantigens.fasta", lambda conn: export_neoantigens_fasta(conn)),
    "maf": ("annotated_variants.maf", lambda conn: export_maf(conn)),
    "csv_drivers": ("drivers.csv", lambda conn: export_csv(conn, "drivers")),
    "csv_variants": ("variants.csv", lambda conn: export_csv(conn, "variants")),
    "csv_cnv_fusions": ("cnv_fusions.csv", lambda conn: export_csv(conn, "cnv_fusions")),
    "csv_therapies": ("therapies_kr_ruo.csv", lambda conn: export_csv(conn, "therapies")),
    "csv_signatures": ("cosmic_signatures.csv", lambda conn: export_csv(conn, "signatures")),
    "csv_docking_pack": ("docking_pack.csv", lambda conn: export_csv(conn, "docking_pack")),
    "xlsx": ("oncocore_analysis.xlsx", None),   # binary — handled separately
    "json": ("oncocore_snapshot.json", None),
    "html": ("oncocore_report.html", None),
}


def export(conn, kind: str, data_dir: Path) -> Path:
    """Generate (or refresh from cache) one of the 12 export kinds."""
    out_dir = _export_dir(data_dir)
    entry = EXPORT_KINDS.get(kind)
    if entry is None:
        raise ValueError(f"unknown export kind {kind}")
    filename, builder = entry
    path = out_dir / filename
    if kind == "xlsx":
        export_xlsx(conn, path)
    elif kind == "json":
        snapshot = export_json_snapshot(conn)
        path.write_text(json.dumps(snapshot, ensure_ascii=False, default=str),
                        encoding="utf-8")
    elif kind == "html":
        export_html_report(conn, path)
    else:
        path.write_text(builder(conn), encoding="utf-8")
    return path


# ===========================================================================
# RADAR «Изварино Фарма» (Фаза 4): Excel-модель с ЖИВЫМИ формулами [GUARD-1],
# автономный HTML-выпуск, срезы/диффы/CSV/отчёт качества
# ===========================================================================
def _assumption_rows(a: dict, meta: dict) -> list[tuple]:
    """(№, Параметр, Значение, Единица, Источник, Дата, Тип) — редактируемые."""
    src = lambda k: (meta.get(k) or {}).get("source", "допущение на защите")
    dt = lambda k: (meta.get(k) or {}).get("source_date", "")
    is_a = lambda k: "Допущение" if (meta.get(k) or {}).get("is_assumption", True) else "Факт"
    rows = []
    if a.get("eligible_patients_year"):
        rows.append(("eligible", "Численность подходящей когорты (в год)",
                     a["eligible_patients_year"], "пациентов",
                     src("eligible_patients_year"), dt("eligible_patients_year"),
                     is_a("eligible_patients_year")))
    else:
        rows.append(("rf_incidence", "Заболеваемость РФ (в год)", a.get("rf_incidence_year"),
                     "пациентов", src("rf_incidence_year"), dt("rf_incidence_year"),
                     is_a("rf_incidence_year")))
        rows.append(("stage_pct", "Доля целевой стадии/метастазов",
                     a.get("metastatic_or_target_stage_pct"), "%",
                     src("metastatic_or_target_stage_pct"), dt("metastatic_or_target_stage_pct"),
                     is_a("metastatic_or_target_stage_pct")))
        rows.append(("line_pct", "Доля линии терапии", a.get("line_pct"), "%",
                     src("line_pct"), dt("line_pct"), is_a("line_pct")))
        rows.append(("biom_pct", "Доля биомаркера", a.get("biomarker_prevalence_pct"), "%",
                     src("biomarker_prevalence_pct"), dt("biomarker_prevalence_pct"),
                     is_a("biomarker_prevalence_pct")))
    rows += [
        ("access", "Доступ к терапии", a.get("access_rate"), "доля",
         src("access_rate"), dt("access_rate"), is_a("access_rate")),
        ("share", "Доля назначений", a.get("prescription_share"), "доля",
         src("prescription_share"), dt("prescription_share"), is_a("prescription_share")),
        ("duration", "Длительность курса", a.get("treatment_duration_months"), "мес.",
         src("treatment_duration_months"), dt("treatment_duration_months"),
         is_a("treatment_duration_months")),
        ("ppm", "Упаковок на пациента в мес.", a.get("packs_per_month"), "уп./мес.",
         src("packs_per_month"), dt("packs_per_month"), is_a("packs_per_month")),
        ("price", "Чистая цена упаковки", a.get("net_price_rub"), "₽",
         src("net_price_rub"), dt("net_price_rub"), is_a("net_price_rub")),
        ("launch", "Год запуска в РФ", a.get("launch_year"), "год",
         src("launch_year"), dt("launch_year"), is_a("launch_year")),
        ("invest", "Инвестиции компании", a.get("company_investment_rub_mln"), "млн ₽",
         "оценка на защите", "", "Допущение"),
    ]
    return rows


def export_radar_market_model_xlsx(dossier: dict, path: Path) -> Path:
    """Редактируемая Excel-модель РФ: 4 листа, ЖИВЫЕ ФОРМУЛЫ Excel [GUARD-1].

    Лист 1 «Входные допущения» — редактируемые ячейки (подсветка) + Источник/
    Дата/Тип. Лист 2 «Помесячная модель РФ» — все расчёты ФОРМУЛАМИ со ссылками
    на лист допущений. Лист 3 «Сценарии» — Низкий/База/Высокий на формулах
    =IF(...) и окупаемость. Лист 4 «Сравнение с РФ» — альтернативы ГРЛС/КР+LOE.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    from .rf_market_model import MarketAssumptions, three_scenarios

    block4 = dossier["block4_market"]
    a = MarketAssumptions(**block4["assumptions"])
    a_dict = block4["assumptions"]
    meta = block4["assumptions_meta"]
    alt_rows = dossier["block2_regimen_ru"]["alternatives_ru"]
    patents = dossier["block5_hypothesis"]["patents"]

    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1D4ED8")
    edit_fill = PatternFill("solid", fgColor="FFF3C4")   # жёлтая подсветка допущений
    fact_fill = PatternFill("solid", fgColor="E8F4EA")

    # ---------------- Лист 1: Входные допущения ----------------
    ws = wb.active
    ws.title = "Входные допущения"
    ws.append(["Параметр", "Значение", "Единица", "Источник", "Дата", "Тип"])
    for c in ws[1]:
        c.font = head_font
        c.fill = head_fill
    rows = _assumption_rows(a.to_dict(), meta)
    for i, (key, label, value, unit, srcname, dt, kind) in enumerate(rows, start=2):
        ws.append([label, value, unit, srcname, dt, kind])
        cell = ws.cell(row=i, column=2)
        cell.fill = edit_fill if kind == "Допущение" else fact_fill
    ws.freeze_panes = "A2"
    # адреса ячеек по ключу для формул других листов
    addr = {rows[i][0]: f"'Входные допущения'!$B${i+1}" for i in range(len(rows))}

    eligible_formula_addr = None
    if "rf_incidence" in addr:  # воронка: заболеваемость × стадии × линии × биомаркер
        ws.append([])
        r = ws.max_row + 1
        ws.append(["Когорта (расчёт по воронке)", None, "пациентов"])
        ws.cell(row=r + 1, column=1).font = Font(bold=True)
        f = (f"={addr['rf_incidence']}*{addr['stage_pct']}/100"
             f"*{addr['line_pct']}/100*{addr['biom_pct']}/100")
        ws.cell(row=r + 1, column=2).value = f
        ws.cell(row=r + 1, column=2).font = Font(bold=True)
        eligible_formula_addr = f"'Входные допущения'!$B${r+1}"
        addr["eligible"] = eligible_formula_addr
    if "eligible" not in addr:
        addr["eligible"] = addr.get("eligible", "'Входные допущения'!$B$2")

    # ---------------- Лист 2: Помесячная модель РФ ----------------
    ws2 = wb.create_sheet("Помесячная модель РФ")
    months = [f"Мес. {m}" for m in range(1, 13)] + ["Итого за год"]
    ws2.append(["Показатель", *months])
    for c in ws2[1]:
        c.font = head_font
        c.fill = head_fill

    # строка 2: новые пациенты = Когорта × доступ × доля / 12 (с ramp-up по мес.)
    new_formula = (f"={addr['eligible']}*{addr['access']}*{addr['share']}/12")
    ws2.append(["Новые пациенты"])
    for m in range(1, 13):
        cell = ws2.cell(row=2, column=m + 1)
        if a_dict.get("ramp_up_months", 0) and m <= a_dict["ramp_up_months"]:
            cell.value = f"={new_formula[1:]}*{m}/{a_dict['ramp_up_months']}"
        else:
            cell.value = f"={new_formula[1:]}"
    ws2.cell(row=2, column=13).value = "=SUM(B2:M2)"

    # строка 3: продолжающие — хвост курса (пред. месяцы в пределах длительности)
    ws2.append(["Продолжающие пациенты"])
    for m in range(1, 13):
        refs = []
        for k in range(1, int(a_dict["treatment_duration_months"])):
            col = m - k
            if col >= 1:
                refs.append(f"{chr(64+col)}2")
        ws2.cell(row=3, column=m + 1).value = \
            ("=" + "+".join(refs)) if refs else "=0"
    ws2.cell(row=3, column=13).value = "=AVERAGE(B3:M3)*0"  # итог продолжающих не суммируется

    # строка 4: всего активных = новые + продолжающие
    ws2.append(["Всего активных пациентов"])
    for m in range(1, 13):
        ws2.cell(row=4, column=m + 1).value = f"={chr(64+m)}2+{chr(64+m)}3"

    # строка 5: упаковки = активные × уп./мес.
    ws2.append(["Потребность в упаковках"])
    for m in range(1, 13):
        ws2.cell(row=5, column=m + 1).value = f"={chr(64+m)}4*{addr['ppm']}"
    ws2.cell(row=5, column=13).value = "=SUM(B5:M5)"

    # строка 6: выручка = упаковки × цена
    ws2.append(["Выручка, ₽"])
    for m in range(1, 13):
        ws2.cell(row=6, column=m + 1).value = f"={chr(64+m)}5*{addr['price']}"
    ws2.cell(row=6, column=13).value = "=SUM(B6:M6)"

    # строка 7: выручка, млн ₽
    ws2.append(["Выручка, млн ₽"])
    for m in range(1, 14):
        col = chr(64 + m) if m <= 12 else "M"
        ws2.cell(row=7, column=m + 1).value = f"={col}6/1000000"

    # ---------------- Лист 3: Сценарии ----------------
    ws3 = wb.create_sheet("Сценарии (Низкий-Баз-Выс)")
    ws3.append(["Параметр", "Низкий", "База", "Высокий"])
    for c in ws3[1]:
        c.font = head_font
        c.fill = head_fill
    price, share, launch = addr["price"], addr["share"], addr["launch"]
    ws3.append(["Множитель цены", 0.8, 1.0, 1.1])
    ws3.append(["Множитель доли", 0.65, 1.0, 1.35])
    ws3.append(["Сдвиг запуска, лет", 1, 0, 0])
    ws3.append(["Цена (факт)", None, None, None])
    for col, letter in ((2, "B"), (3, "C"), (4, "D")):
        ws3.cell(row=5, column=col).value = f"={price}*{letter}2"
    ws3.append(["Доля (факт)", None, None, None])
    for col, letter in ((2, "B"), (3, "C"), (4, "D")):
        ws3.cell(row=6, column=col).value = f"=MIN(1,{share}*{letter}3)"
    ws3.append(["Выручка, млн ₽", None, None, None])
    for col, letter in ((2, "B"), (3, "C"), (4, "D")):
        ws3.cell(row=7, column=col).value = (
            f"={addr['eligible']}*{addr['access']}*{letter}6/12"
            f"*MIN({addr['duration']},12)*{addr['ppm']}*{letter}5/1000000")
    ws3.append(["Окупаемость инвестиций, лет", None, None, None])
    inv = addr.get("invest")
    for col in ("B", "C", "D"):
        ws3.cell(row=8, column={"B": 2, "C": 3, "D": 4}[col]).value = \
            f"=IF({col}7>0,{inv}/{col}7,\"—\")"
    ws3.append(["Статус привлекательности", None, None, None])
    for col in ("B", "C", "D"):
        ws3.cell(row=9, column={"B": 2, "C": 3, "D": 4}[col]).value = (
            f"=IF({col}7>=300,\"Высокая\",IF({col}7>=150,\"Средняя\","
            f"IF({col}7>=50,\"Наблюдение\",\"Низкая\")))")

    # ---------------- Лист 4: Сравнение с РФ (ГРЛС-КР + LOE) ----------------
    ws4 = wb.create_sheet("Сравнение с РФ (ГРЛС-КР)")
    ws4.append(["Альтернативы в РФ (ГРЛС / КР МЗ РФ)"])
    ws4.append(["INN", "Торговые наименования", "Статус ГРЛС", "Линия КР МЗ РФ",
                "ЖНВЛП", "Стоимость курса, ₽", "Финансирование"])
    for c in ws4[2]:
        c.font = head_font
        c.fill = head_fill
    for row in alt_rows:
        ws4.append([row.get("inn_ru"), row.get("trade_names_ru"),
                    row.get("grls_status"), row.get("kr_mz_line"),
                    "да" if row.get("is_znvlp") else "нет",
                    row.get("course_cost_rub"), row.get("funding_source")])
    ws4.append([])
    ws4.append(["Патентный ландшафт РФ/ЕАПВ и срок LOE"])
    ws4.append(["Юрисдикция", "Номер", "Тип", "Держатель", "Истекает",
                "FTO-риск"])
    for c in ws4[ws4.max_row]:
        c.font = head_font
        c.fill = head_fill
    for row in patents:
        ws4.append([row.get("jurisdiction"), row.get("patent_number"),
                    row.get("patent_type"), row.get("holder"),
                    row.get("expiry_date"), row.get("fto_risk")])

    wb.save(path)
    return path


def export_radar_issue_html(snapshots: dict, path: Path) -> Path:
    """Автономный русскоязычный HTML-выпуск радара (без CDN, встроенные SVG)."""
    import html as _html
    t1 = snapshots.get("t1") or {}
    t2 = snapshots.get("t2") or {}
    diff = snapshots.get("diff") or {}
    issue_rows = []
    for m in t2.get("molecules", []):
        mid = m.get("molecule_id", "")
        gaps = [g for g in t2.get("data_gaps", []) if g.get("molecule_id") == mid]
        issue_rows.append({
            "id": mid, "name": m.get("canonical_name"), "modality": m.get("modality"),
            "phase": m.get("current_max_phase"), "indication": m.get("indication_ru"),
            "negative": bool(m.get("has_negative_signal")), "gaps": gaps,
        })
    doc = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<title>Выпуск радара — Изварино Фарма (RUO)</title>
<style>
 body{{font-family:'IBM Plex Sans',Inter,system-ui,sans-serif;margin:0;background:#F4F5F7;color:#111827}}
 .wrap{{max-width:1100px;margin:0 auto;padding:32px}}
 h1{{font-size:22px}} h2{{font-size:15px;margin-top:36px;border-bottom:1px solid #DFE3E8;padding-bottom:6px}}
 table{{border-collapse:collapse;width:100%;font-size:12.5px;background:#fff}}
 th,td{{border:1px solid #DFE3E8;padding:5px 8px;text-align:left}}
 th{{background:#F9FAFB;font-weight:600}}
 .muted{{color:#525C68;font-size:12px}}
 .neg{{color:#B91C1C;font-weight:600}}
 .ruo-strip{{border:1px solid #B45309;background:#FFFBEB;padding:10px 14px;border-radius:6px;font-size:12px;margin:12px 0}}
</style></head><body><div class="wrap">
<h1>Выпуск радара перспективных молекул (US / JP / CN → РФ)</h1>
<div class="ruo-strip"><b>RUO.</b> Информационно-аналитический выпуск; не является
медицинским изделием и не заменяет решений врачебных комиссий и бизнес-комитетов.</div>
<p class="muted">Срез A: {_html.escape(str(t1.get('label', '—')))} ·
Срез B: {_html.escape(str(t2.get('label', '—')))}</p>
<h2>Кандидаты выпуска</h2>
<table><tr><th>Молекула</th><th>Модальность</th><th>Фаза</th><th>Нозология</th>
<th>Негативный сигнал</th><th>Пробелы данных</th></tr>
{''.join(f"<tr><td>{_html.escape(str(r['name']))}</td><td>{_html.escape(str(r['modality']))}</td><td>{_html.escape(str(r['phase']))}</td><td>{_html.escape(str(r['indication']))}</td><td>{'<span class=\"neg\">да</span>' if r['negative'] else 'нет'}</td><td>{len(r['gaps'])}</td></tr>"
 for r in issue_rows)}</table>
<h2>Дельта срезов</h2>
<p class="muted">{_html.escape(json.dumps(diff.get('events_added_by_country', {}),
ensure_ascii=False))} · новых кандидатов: {len(diff.get('molecules_added', []))}</p>
<h2>Следующие шаги</h2>
<ul>
<li>живые данные jRCT/PMDA и CDE/NMPA (обход geo-ограничений на VM)</li>
<li>подтверждение OS по флагманам (сейчас незрелая)</li>
<li>наполнение справочника альтернатив ГРЛС актуальными ценами</li>
</ul>
</div></body></html>"""
    path.write_text(doc, encoding="utf-8")
    return path
