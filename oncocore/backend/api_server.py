"""FastAPI application: static SPA + REST + WebSockets + pipeline orchestration.

Single port, relative URLs only on the client, optional bearer-token guard,
and the two heavy job runners (cohort harvest, pan-cancer analysis) whose
state lives in SQLite so the UI survives disconnects.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from fastapi import (APIRouter, FastAPI, File, Form, HTTPException, Request,
                     UploadFile, WebSocket, WebSocketDisconnect)
from fastapi.responses import (FileResponse, PlainTextResponse)
from fastapi.staticfiles import StaticFiles

from . import config as cfg
from . import database as db
from . import driver_engine as de
from . import exporter
from . import minzdrav_onco_interpreter as interpreter
from . import onco_knowledge as mk
from . import stats_and_onco as so
from . import tumor_analyzer as ta
from .config import ANALYSIS_DEFAULTS, ONCO_PRESETS, Settings
from .external_bio_apis import EnrichmentClient, enrich_proteins
from .job_manager import JobManager, ProgressReporter
from .onco_client import OncoClient, build_builtin_pancancer_cohort, \
    parse_manual_alterations, parse_maf, parse_vcf
from .protein_assembler import assemble_proteins_worker, onco_target_score

app_state: Dict[str, Any] = {}


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------
def create_app(settings: Settings) -> FastAPI:
    settings.ensure_dirs()
    db_path = settings.db_path
    with db.get_db(db_path):
        pass  # schema created
    manager = JobManager(settings, db_path)
    manager.start()
    # Reap jobs orphaned by a previous server shutdown (their asyncio tasks
    # no longer exist; state persists only in SQLite).
    with db.get_db(db_path) as c:
        orphans = c.execute(
            "SELECT id FROM jobs WHERE status IN ('running','queued')").fetchall()
        for row in orphans:
            c.execute("UPDATE jobs SET status='failed', message=? WHERE id=?",
                      ("interrupted by server restart — re-run the job", row["id"]))
        c.commit()
    app_state.update({"settings": settings, "db_path": db_path, "manager": manager,
                      "cache": {}})

    app = FastAPI(title="OncoCore Workbench", version="1.0.0", docs_url="/api/docs",
                  redoc_url=None)
    if settings.proxy_headers:
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")

    register_routes(app, settings, manager)

    # RADAR «Изварино Фарма» (/api/radar/*): маршруты + автозагрузка срезов
    from . import radar_api as radar_module
    seed_radar = radar_module.seed_radar_if_empty
    seed_radar(db_path, log=lambda msg: None)  # молча при старте
    radar_router = APIRouter(prefix="/api/radar", tags=["radar"])
    radar_module.register_radar_routes(radar_router, db_path)
    app.include_router(radar_router)
    frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
    if frontend_dir.exists():
        app.mount("/", StaticFiles(directory=str(frontend_dir), html=True),
                  name="frontend")
    return app


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def conn():
    return db.get_db(app_state["db_path"])


def manager() -> JobManager:
    return app_state["manager"]


def check_auth(request: Request) -> None:
    token = app_state["settings"].auth_token
    if not token:
        return
    supplied = (request.headers.get("x-oncocore-token")
                or request.query_params.get("token")
                or request.cookies.get("oncocore_token"))
    if supplied != token:
        raise HTTPException(status_code=401, detail="invalid or missing token")


def json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def jsonl(text, default):
    """[GUARD-3] strict helper: JSON TEXT column -> object/list, never a string."""
    if text in (None, "", "[]", "{}"):
        return default
    if isinstance(text, (list, dict)):
        return text
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


def included_samples() -> List[dict]:
    with db.get_db(app_state["db_path"]) as c:
        rows = db.rows_to_dicts(c.execute(
            "SELECT * FROM samples WHERE included=1 ORDER BY sample_id").fetchall())
    # [GUARD-3] sample-level JSON columns must reach the client as objects
    for s in rows:
        s["sbs_weights"] = jsonl(s.pop("sbs_weights_json", None), {})
        s["pathways"] = jsonl(s.pop("pathways_json", None), {})
        s["files"] = jsonl(s.get("files"), {})
        # clinical markers captured at import time (manual entry / builtin)
        markers = s["files"].get("markers") if isinstance(s["files"], dict) else None
        s["markers"] = markers or {}
    return rows


async def close_client(client):
    try:
        await client.close()
    except Exception:  # noqa: BLE001
        pass


def persist_sample(conn, rec: dict, source: str) -> int:
    """Insert/refresh one sample + its variants/CNV/fusions. Returns n_variants."""
    sample_id = rec.get("sample_id") or f"SAMPLE-{rec.get('patient_id', 'X')}"
    cancer_code = (rec.get("cancer_type") or "OTHER").upper()
    variants = rec.get("variants", [])
    n_cnv = len(rec.get("cnvs", []))
    n_fus = len(rec.get("fusions", []))
    markers = rec.get("markers") or {}
    files_payload = {**(rec.get("files") or {})}
    if markers:
        files_payload["markers"] = markers
    db.upsert_sample(conn, {
        "sample_id": sample_id,
        "patient_id": rec.get("patient_id", ""),
        "study_id": rec.get("study_id", ""),
        "cancer_type": cancer_code,
        "cancer_type_ru": mk.cancer_type_ru(cancer_code),
        "oncotree_code": rec.get("oncotree_code", cancer_code),
        "icd10": rec.get("icd10") or mk.icd10_for(cancer_code),
        "tissue_group": rec.get("tissue_group") or mk.tissue_group_for(cancer_code),
        "source": source,
        "stage": rec.get("stage", ""),
        "sex": rec.get("sex", ""),
        "age": rec.get("age"),
        "tumor_purity": rec.get("tumor_purity"),
        "status": "ok",
        "included": 1,
        "n_variants": len(variants), "n_cnv": n_cnv, "n_fusions": n_fus,
        "files": json.dumps(files_payload),
        "imported_at": None,
    })
    conn.execute("UPDATE samples SET imported_at=datetime('now') WHERE sample_id=?",
                 (sample_id,))
    conn.execute("DELETE FROM variants WHERE sample_id=?", (sample_id,))
    for v in variants:
        row = {
            "sample_id": sample_id, "chrom": v.get("chrom", ""),
            "pos": v.get("pos"), "ref_allele": v.get("ref_allele", ""),
            "alt_allele": v.get("alt_allele", ""), "gene": v.get("gene", ""),
            "transcript_id": v.get("transcript_id", ""), "hgvsp": v.get("hgvsp", ""),
            "hgvsc": v.get("hgvsc", ""), "aa_pos": v.get("aa_pos"),
            "wt_aa": v.get("wt_aa", ""), "mut_aa": v.get("mut_aa", ""),
            "variant_class": v.get("variant_class", "somatic"),
            "vaf": v.get("vaf"), "depth": v.get("depth"),
            "trinuc_context": v.get("trinuc_context", ""),
        }
        conn.execute(
            "INSERT INTO variants (sample_id, chrom, pos, ref_allele, alt_allele,"
            " gene, transcript_id, hgvsp, hgvsc, aa_pos, wt_aa, mut_aa, "
            "variant_class, vaf, depth, trinuc_context) VALUES (?,?,?,?,?,?,?,"
            "?,?,?,?,?,?,?,?,?)",
            (row["sample_id"], row["chrom"], row["pos"], row["ref_allele"],
             row["alt_allele"], row["gene"], row["transcript_id"], row["hgvsp"],
             row["hgvsc"], row["aa_pos"], row["wt_aa"], row["mut_aa"],
             row["variant_class"], row["vaf"], row["depth"], row["trinuc_context"]))
    conn.execute("DELETE FROM cnv_calls WHERE sample_id=?", (sample_id,))
    for c in rec.get("cnvs", []):
        conn.execute(
            "INSERT INTO cnv_calls (sample_id, chrom, start, end, gene, cn_state,"
            " log2_ratio, copy_number, is_driver) VALUES (?,?,?,?,?,?,?,?,?)",
            (sample_id, c.get("chrom", ""), c.get("start"), c.get("end"),
             c.get("gene", ""), c.get("cn_state", ""), c.get("log2_ratio"),
             c.get("copy_number"), 1))
    conn.execute("DELETE FROM fusion_calls WHERE sample_id=?", (sample_id,))
    for f in rec.get("fusions", []):
        conn.execute(
            "INSERT INTO fusion_calls (sample_id, gene_5p, chrom_5p, pos_5p, "
            "gene_3p, chrom_3p, pos_3p, fusion_name, in_frame, is_driver) "
            "VALUES (?,?,?,?,?,?,?,?,?,1)",
            (sample_id, f.get("gene_5p", ""), f.get("chrom_5p", ""),
             f.get("pos_5p"), f.get("gene_3p", ""), f.get("chrom_3p", ""),
             f.get("pos_3p"), f.get("fusion_name", ""), f.get("in_frame", 1)))
    return len(variants)


# ===========================================================================
# HARVEST JOB RUNNER
# ===========================================================================
# Balanced cBioPortal study picks for the reference pan-cancer preset
_PANCANCER_STUDIES = [
    ("luad_tcga_gdc", "LUAD", 3), ("brca_tcga_gdc", "BRCA", 3),
    ("coadread_tcga_gdc", "CRC", 3), ("skcm_tcga_gdc", "SKCM", 2),
    ("ov_tcga_gdc", "OV", 2), ("paad_tcga_gdc", "PAAD", 2),
    ("gbm_tcga_gdc", "GBM", 2), ("laml_tcga_gdc", "LAML", 2),
    ("kirc_tcga_gdc", "KIRC", 2), ("prad_tcga_gdc", "PRAD", 2),
    ("stad_tcga_gdc", "STAD", 2), ("ucec_tcga_gdc", "UCEC", 2),
    ("lihc_tcga_gdc", "LIHC", 2), ("blca_tcga_gdc", "BLCA", 2),
    ("lgg_tcga_gdc", "LGG", 2), ("cesc_tcga_gdc", "CESC", 1),
    ("dlbc_tcga_gdc", "DLBC", 1), ("thca_tcga_gdc", "THCA", 1),
    ("acc_tcga_gdc", "ACC", 1), ("meso_tcga_gdc", "MESO", 1),
    ("sarc_tcga_gdc", "SARC", 1), ("pcpg_tcga_gdc", "OTHER", 1),
    ("ucs_tcga_gdc", "OTHER", 1), ("chol_tcga_gdc", "CHOL", 1),
]


async def run_harvest(reporter: ProgressReporter, params: dict) -> dict:
    from .config import Settings as _S
    settings: Settings = app_state["settings"]
    preset = params.get("preset", "pancancer_reference")
    study_id = params.get("study_id") or ""
    cancer_type = (params.get("cancer_type") or "").upper()
    max_samples = int(params.get("max_samples", 24)) or 24

    client = OncoClient(cbioportal_token=settings.cbioportal_token,
                        gdc_token=settings.gdc_token, concurrency=3,
                        log=lambda m, l="info": reporter.log_sync(m, l))
    try:
        cohorts = []
        if preset == "pancancer_reference":
            await reporter.stage("resolve", 3, "сбор эталонной пан-онко когорты")
            n_per = max(1, min(6, int(max_samples / 6) or 1))
            try:
                for sid, code, n in _PANCANCER_STUDIES[:12]:
                    cohort = await client.fetch_study_cohort(
                        sid, max_samples=max(n, n_per))
                    for s in cohort["samples"]:
                        s["cancer_type"] = s.get("cancer_type") or code
                    cohorts.append(cohort)
                    await reporter.log(f"cBioPortal {sid}: {len(cohort['samples'])} "
                                       "образцов")
            except Exception as exc:  # noqa: BLE001 — offline fallback
                await reporter.log(f"cBioPortal недоступен ({exc}) — включаю "
                                   "встроенный эталонный набор (24 профиля)", "warn")
                cohorts = [build_builtin_pancancer_cohort()]
        elif preset == "by_cancer_type" and cancer_type:
            await reporter.stage("resolve", 3, f"поиск исследований {cancer_type}")
            studies = await client.list_studies(q=cancer_type, limit=1)
            if not studies:
                raise RuntimeError(f"исследования для {cancer_type} не найдены "
                                   "(или cBioPortal недоступен)")
            sid = studies[0]["studyId"]
            await reporter.log(f"выбрано исследование {sid}")
            cohorts = [await client.fetch_study_cohort(sid,
                                                       max_samples=max_samples)]
        elif preset == "custom_study" and study_id:
            await reporter.stage("resolve", 3, f"импорт {study_id}")
            if study_id.lower().startswith("tcga-") or "/" in study_id:
                proj = study_id.upper().split("/")[-1]
                cohorts = [await client.fetch_gdc_project(proj,
                                                          max_samples=max_samples)]
            else:
                cohorts = [await client.fetch_study_cohort(study_id,
                                                           max_samples=max_samples)]
        else:
            raise ValueError("укажите preset / study_id / cancer_type")

        # ------------------------------------------------------------- persist
        await reporter.stage("import", 30, "запись когорты в SQLite")
        total_samples = total_vars = 0
        with db.get_db(app_state["db_path"]) as c:
            for cohort in cohorts:
                if cohort.get("study_id"):
                    db.upsert_cohort(c, {
                        "study_id": cohort["study_id"], "name": cohort.get("name"),
                        "cancer_type": cancer_type or None,
                        "oncotree_code": cancer_type or None,
                        "source": cohort.get("source", "cbioportal"),
                        "n_samples": len(cohort.get("samples", [])),
                        "imported_at": None})
                    c.execute("UPDATE cohorts SET imported_at=datetime('now') "
                              "WHERE study_id=?", (cohort["study_id"],))
                for i, s in enumerate(cohort.get("samples", [])):
                    await manager().checkpoint(reporter)
                    sid = s.get("sample_id") or (f"{cohort['study_id']}-{i+1:03d}")
                    s["sample_id"] = sid
                    n = persist_sample(c, s, s.get("source", "cbioportal"))
                    total_samples += 1
                    total_vars += n
                    if total_samples % 5 == 0:
                        await reporter.progress(30 + 60 * total_samples /
                                                max(1, sum(len(x.get("samples", []))
                                                           for x in cohorts)),
                                                f"импортировано {total_samples} "
                                                "образцов")
            c.commit()
        await reporter.log(f"когорта: {total_samples} образцов, "
                           f"{total_vars} вариантов")
        return {"samples": total_samples, "variants": total_vars,
                "cohorts": [x.get("study_id") for x in cohorts]}
    finally:
        await close_client(client)


# ===========================================================================
# ANALYSIS JOB RUNNER — 6 stages
# ===========================================================================
async def run_analysis(reporter: ProgressReporter, params: dict) -> dict:
    settings: Settings = app_state["settings"]
    merged = {**ANALYSIS_DEFAULTS, **(params or {})}
    samples = included_samples()
    if len(samples) < 1:
        raise RuntimeError("нет образцов для анализа — загрузите когорту")
    with db.get_db(app_state["db_path"]) as c:
        db.clear_analysis_tables(c)

    client = OncoClient(cbioportal_token=settings.cbioportal_token,
                        gdc_token=settings.gdc_token, concurrency=3,
                        log=lambda m, l="info": reporter.log_sync(m, l))
    enrich_client = EnrichmentClient(settings.structures_dir,
                                     log=lambda m, l="info": reporter.log_sync(m, l))

    # ------------------------------------------------ 1. tumor_analysis
    await reporter.stage("tumor_analysis", 4, "VAF/клональность, TMB, MSI, HRD, "
                         "96-тринук + NNLS COSMIC")
    analysis_params = {
        "tmb_capture_mb": merged.get("tmb_capture_mb", 38.0),
        "tmb_high_threshold": merged.get("tmb_high_threshold", 10.0),
        "min_vaf": merged.get("min_vaf", 0.02),
        "clonal_vaf_threshold": merged.get("clonal_vaf_threshold", 0.25),
    }
    per_sample: Dict[str, dict] = {}
    for i, s in enumerate(samples):
        await manager().checkpoint(reporter)
        with db.get_db(app_state["db_path"]) as c:
            raw = [dict(r) for r in c.execute(
                "SELECT * FROM variants WHERE sample_id=?", (s["sample_id"],))]
        spayload = dict(s)
        spayload["variants"] = raw
        res = await manager().run_cpu(ta.analyze_sample_worker,
                                      {"sample": spayload, "params": analysis_params})
        per_sample[s["sample_id"]] = res
        with db.get_db(app_state["db_path"]) as c:
            c.execute("DELETE FROM variants WHERE sample_id=?", (s["sample_id"],))
            _VAR_COLS = ("sample_id, chrom, pos, ref_allele, alt_allele, gene, "
                         "transcript_id, hgvsp, hgvsc, aa_pos, wt_aa, mut_aa, "
                         "variant_class, vaf, depth, clonality, is_driver, "
                         "driver_role, pathway, trinuc_context, grantham_dist, "
                         "is_hotspot").split(", ")
            _VAR_VALS = ",".join("?" * len(_VAR_COLS))
            for v in res["variants"]:
                c.execute(
                    f"INSERT INTO variants ({', '.join(_VAR_COLS)}) "
                    f"VALUES ({_VAR_VALS})",
                    (v["sample_id"], v["chrom"], v["pos"], v["ref_allele"],
                     v["alt_allele"], v["gene"], v["transcript_id"], v["hgvsp"],
                     v["hgvsc"], v["aa_pos"], v["wt_aa"], v["mut_aa"],
                     v["variant_class"], v["vaf"], v["depth"], v["clonality"],
                     v["is_driver"], v["driver_role"], v["pathway"],
                     v["trinuc_context"], v["grantham_dist"], v["is_hotspot"]))
            c.execute(
                "UPDATE samples SET tmb=?, tmb_status=?, msi_status=?, "
                "hrd_status=?, n_variants=?, n_drivers=?, sbs_weights_json=?, "
                "pathways_json=? WHERE sample_id=?",
                (res["tmb"], res["tmb_status"], res["msi_status"], res["hrd_status"],
                 res["n_variants"], res["n_drivers"],
                 json.dumps(res["sbs_weights"]),
                 json.dumps(res["pathways"]), s["sample_id"]))
            c.commit()
        await reporter.progress(4 + 16 * (i + 1) / len(samples),
                                f"анализ {i+1}/{len(samples)}: TMB "
                                f"{res['tmb']}, {res['msi_status']}")
        await reporter.log(f"{s['sample_id']}: {res['n_drivers']} драйверов из "
                           f"{res['n_variants']} вариантов; TMB {res['tmb']} "
                           f"({res['tmb_status']}), {res['msi_status']}, "
                           f"{res['hrd_status']}")

    # ------------------------------------------------ 2. drivers
    await reporter.stage("drivers", 24, "реккурентность, Pan-Cancer Breadth, "
                         "энтропия Шеннона, горячие точки, dN/dS")
    samples = included_samples()
    sid_to_s = {s["sample_id"]: s for s in samples}
    gene_map: Dict[str, List[dict]] = {}
    cnv_rows: List[dict] = []
    fusion_rows: List[dict] = []
    with db.get_db(app_state["db_path"]) as c:
        for row in c.execute(
                "SELECT v.*, s.cancer_type_ru FROM variants v JOIN samples s ON "
                "s.sample_id=v.sample_id WHERE s.included=1").fetchall():
            r = dict(row)
            if r["gene"]:
                gene_map.setdefault(r["gene"], []).append(r)
        cnv_rows = db.rows_to_dicts(c.execute(
            "SELECT c.* FROM cnv_calls c JOIN samples s ON "
            "s.sample_id=c.sample_id WHERE s.included=1").fetchall())
        fusion_rows = db.rows_to_dicts(c.execute(
            "SELECT f.* FROM fusion_calls f JOIN samples s ON "
            "s.sample_id=f.sample_id WHERE s.included=1").fetchall())
        for fr in fusion_rows:
            for g in ((fr.get("gene_5p") or "").upper(),
                      (fr.get("gene_3p") or "").upper()):
                if g:
                    gene_map.setdefault(g, gene_map.get(g, []))
        for cr in cnv_rows:
            g = (cr.get("gene") or "").upper()
            if g:
                gene_map.setdefault(g, gene_map.get(g, []))
    driver_payload = {
        "n_samples": len(samples),
        "min_recurrence_pct": merged.get("min_recurrence_pct", 5.0),
        "genes": [{
            "gene": g,
            "variants": vs,
            "cnv_amp_count": sum(1 for c in cnv_rows
                                 if (c.get("gene") or "").upper() == g
                                 and c.get("cn_state") == "AMP"),
            "cnv_homdel_count": sum(1 for c in cnv_rows
                                    if (c.get("gene") or "").upper() == g
                                    and c.get("cn_state") == "HOMDEL"),
            "fusion_count": sum(1 for f in fusion_rows if g in
                                ((f.get("gene_5p") or "").upper(),
                                 (f.get("gene_3p") or "").upper())),
        } for g, vs in gene_map.items()],
    }
    driver_rows = await manager().run_cpu(de.compute_drivers_worker, driver_payload)
    with db.get_db(app_state["db_path"]) as c:
        for r in driver_rows:
            c.execute(
                "INSERT OR REPLACE INTO gene_drivers (gene, chrom, start, end, "
                "role, pathway, sample_count, mutated_samples, prevalence, "
                "tumor_types_count, tumor_types_json, variant_count, "
                "cnv_amp_count, cnv_homdel_count, fusion_count, hotspot_aa, "
                "hotspot_count, shannon_entropy, dn, ds, dnds_missense, "
                "dnds_truncating, driver_score, domains_json, lollipop_json) "
                "VALUES (:gene,:chrom,:start,:end,:role,:pathway,:sample_count,"
                ":mutated_samples,:prevalence,:tumor_types_count,"
                ":tumor_types_json,:variant_count,:cnv_amp_count,"
                ":cnv_homdel_count,:fusion_count,:hotspot_aa,:hotspot_count,"
                ":shannon_entropy,:dn,:ds,:dnds_missense,:dnds_truncating,"
                ":driver_score,:domains_json,:lollipop_json)", r)
        c.commit()
    await reporter.log(f"драйверов в когорте: {len(driver_rows)}")

    # ------------------------------------------------ 3. proteins (WT -> Mut)
    await reporter.stage("proteins", 40, "UniProt WT -> сборка мутантных паспортов")
    driver_by_gene = {r["gene"]: r for r in driver_rows}
    # pick the leading somatic mutation per key driver
    targets: List[dict] = []
    priority = [g for g in mk.CANCER_DRIVERS if g in gene_map]
    priority.sort(key=lambda g: -(driver_by_gene.get(g, {})
                                  .get("driver_score") or 0))
    use_uniprot = bool(merged.get("enrich_uniprot", True))
    civic_cache: Dict[str, dict] = {}
    for gene in priority[:40]:
        await manager().checkpoint(reporter)
        kb = mk.CANCER_DRIVERS[gene]
        drow = driver_by_gene.get(gene, {})
        lollipop = []
        try:
            lollipop = json.loads(drow.get("lollipop_json") or "[]")
        except json.JSONDecodeError:
            lollipop = []
        mut_slots = sorted(lollipop, key=lambda x: -x.get("count", 0))
        if not mut_slots:
            continue
        top_slot = mut_slots[0]
        uni = await _uniprot_cached(gene, enrich_client) if use_uniprot else None
        if not uni or not uni.get("sequence"):
            continue  # offline-safe: without a canonical sequence no passport
        civic_items = []
        if merged.get("enrich_civic", True):
            civic = await _civic_cached(gene, enrich_client, civic_cache)
            civic_items = civic.get("items", [])
        targets.append({
            "gene": gene,
            "mutation_label": (top_slot.get("hgvsp") or
                               f"{gene} {top_slot.get('aa_pos')}").lstrip("p."),
            "aa_pos": top_slot.get("aa_pos"),
            "wt_aa": "",
            "mut_aa": "",
            "variant_class": top_slot.get("variant_class") or "missense",
            "wt_seq": uni["sequence"],
            "uniprot_acc": uni.get("accession", ""),
            "product": uni.get("protein_name", ""),
            "clinical_tier": "NONE",
            "driver_row": drow,
            "civic_items": civic_items[:6],
            "cohort_variants": [
                {"sample_id": v["sample_id"], "hgvsp": v["hgvsp"],
                 "vaf": v["vaf"], "clonality": v["clonality"]}
                for v in gene_map.get(gene, [])[:50]],
        })
    # fill wt_aa / mut_aa / clinical_tier from actual variant rows
    for t in targets:
        rows_v = gene_map.get(t["gene"], [])
        best = None
        for v in rows_v:
            if v.get("aa_pos") == t.get("aa_pos"):
                best = v
                break
        if best:
            t["wt_aa"] = best.get("wt_aa") or t["wt_aa"]
            t["mut_aa"] = best.get("mut_aa") or ""
            t["variant_class"] = best.get("variant_class") or t["variant_class"]
            t["mutation_label"] = (best.get("hgvsp") or t["mutation_label"]).lstrip("p.")
    proteins_out: List[dict] = []
    if targets:
        built = await manager().run_cpu(assemble_proteins_worker, {
            "params": {"target_weights": merged.get(
                "target_weights", ANALYSIS_DEFAULTS["target_weights"])},
            "targets": targets})
        proteins_out = built["proteins"]
        with db.get_db(app_state["db_path"]) as c:
            cols = ("gene, mutation_label, aa_pos, wt_aa, mut_aa, product, wt_seq, "
                    "mut_seq, length, mw, delta_mw, pi, delta_pi, gravy, "
                    "delta_gravy, instability, delta_instability, aromaticity, "
                    "extinction, charge_ph74, charge_ph65, delta_charge_ph74, "
                    "delta_charge_ph65, grantham_dist, tm_count, tm_segments, "
                    "motifs, aa_comp, hydrophob, mut_hydrophob, hotspot_profile, "
                    "neoantigens_json, variants_json, isoform_mismatch, "
                    "isoform_note, target_score, score_detail, uniprot_acc")
            qmarks = ",".join("?" * 38)
            for p in proteins_out:
                c.execute(
                    f"INSERT INTO proteins ({cols}) VALUES ({qmarks})",
                    (p["gene"], p["mutation_label"], p["aa_pos"], p["wt_aa"],
                     p["mut_aa"], p["product"], p["wt_seq"], p["mut_seq"],
                     p["length"], p["mw"], p["delta_mw"], p["pi"], p["delta_pi"],
                     p["gravy"], p["delta_gravy"], p["instability"],
                     p["delta_instability"], p["aromaticity"], p["extinction"],
                     p["charge_ph74"], p["charge_ph65"], p["delta_charge_ph74"],
                     p["delta_charge_ph65"], p["grantham_dist"], p["tm_count"],
                     json.dumps(p["tm_segments"]), json.dumps(p["motifs"]),
                     json.dumps(p["aa_comp"]), json.dumps(p["hydrophob"]),
                     json.dumps(p["mut_hydrophob"]),
                     json.dumps(p["hotspot_profile"]),
                     json.dumps(p["neoantigens"], ensure_ascii=False),
                     json.dumps(p["variants_json"]), p["isoform_mismatch"],
                     p["isoform_note"], p["target_score"],
                     json.dumps(p["score_detail"], ensure_ascii=False),
                     p["uniprot_acc"]))
            c.commit()
    else:
        await reporter.log("WT-последовательности недоступны (оффлайн) — "
                           "белковые паспорты пропущены", "warn")
    await enrich_client.close()
    await reporter.log(f"белковых паспортов собрано: {len(proteins_out)}")

    # ------------------------------------------------ 4. enrichment
    if merged.get("enrich_uniprot", True) and proteins_out:
        await reporter.stage("enrichment", 58, "UniProt / AlphaFold / PDB / CIViC")
        with db.get_db(app_state["db_path"]) as c:
            ids = [r["id"] for r in c.execute(
                "SELECT id FROM proteins ORDER BY target_score DESC LIMIT 30")]
        stats = await enrich_proteins(app_state["db_path"],
                                      settings.structures_dir, ids,
                                      log=lambda m, l="info": reporter.log_sync(m, l),
                                      do_alphafold=bool(
                                          merged.get("enrich_alphafold", False)))
        await reporter.log(f"обогащение: {stats}")
        # rescore with clinical evidence + structure availability
        rescore_all(merged.get("target_weights", ANALYSIS_DEFAULTS["target_weights"]))
    else:
        await reporter.stage("enrichment", 58, "обогащение пропущено (оффлайн)")

    # ------------------------------------------------ 5. therapy_kr
    await reporter.stage("therapy_kr", 68, "3-уровневый интерпретатор КР МЗ РФ / "
                         "RUSSCO / CIViC (RUO)")
    with db.get_db(app_state["db_path"]) as c:
        prot_by_gene = {r["gene"].upper(): r["id"] for r in c.execute(
            "SELECT id, gene FROM proteins")}
        civic_by_gene = {}
        for gene, items in civic_cache.items():
            civic_by_gene[gene] = items
        samples_full = db.rows_to_dicts(c.execute(
            "SELECT * FROM samples WHERE included=1").fetchall())
        for s in samples_full:
            await manager().checkpoint(reporter)
            vars_ = db.rows_to_dicts(c.execute(
                "SELECT * FROM variants WHERE sample_id=?",
                (s["sample_id"],)).fetchall())
            cnvs = db.rows_to_dicts(c.execute(
                "SELECT * FROM cnv_calls WHERE sample_id=?",
                (s["sample_id"],)).fetchall())
            fus = db.rows_to_dicts(c.execute(
                "SELECT * FROM fusion_calls WHERE sample_id=?",
                (s["sample_id"],)).fetchall())
            card = interpreter.interpret_sample(s, vars_, cnvs, fus,
                                                proteins_by_gene=prot_by_gene,
                                                civic_by_gene=civic_by_gene)
            for e in card["sensitivity_matches"]:
                c.execute(
                    "INSERT INTO therapy_calls (sample_id, gene, biomarker, "
                    "alteration_type, therapy_class, drugs_ru, effect, "
                    "evidence_level, escat_tier, router_tier, kr_ref, source, "
                    "note_ru) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (s["sample_id"], e.get("gene"), e.get("biomarker"), "",
                     e.get("therapy_class"), ", ".join(e.get("drugs_ru", [])),
                     "sensitivity", e.get("escat_tier"), e.get("escat_tier"),
                     e.get("router_tier"), e.get("kr_ref"), "КР МЗ РФ / RUSSCO",
                     e.get("note_ru", "")))
            for e in card["resistance_alerts"]:
                c.execute(
                    "INSERT INTO therapy_calls (sample_id, gene, biomarker, "
                    "alteration_type, therapy_class, drugs_ru, effect, "
                    "evidence_level, escat_tier, router_tier, kr_ref, source, "
                    "note_ru) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (s["sample_id"], e.get("gene"), e.get("biomarker"), "",
                     "Резистентность", "", "resistance", e.get("escat_tier"),
                     e.get("escat_tier"), e.get("router_tier"), e.get("kr_ref"),
                     "КР МЗ РФ / RUSSCO", e.get("alternative_note_ru", "")))
            for e in card["civic_fallback_items"]:
                c.execute(
                    "INSERT INTO therapy_calls (sample_id, gene, biomarker, "
                    "alteration_type, therapy_class, drugs_ru, effect, "
                    "evidence_level, escat_tier, router_tier, kr_ref, source, "
                    "note_ru) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (s["sample_id"], e.get("gene"), e.get("variant"), "",
                     "CIViC", ", ".join(e.get("therapies_ru", [])),
                     "sensitivity", e.get("evidence_level"), e.get("escat_tier"),
                     e.get("router_tier"), e.get("citation", ""), "CIViC",
                     e.get("disease", "")))
        c.commit()
    n_therapy = 0
    with db.get_db(app_state["db_path"]) as c:
        n_therapy = c.execute("SELECT COUNT(*) FROM therapy_calls").fetchone()[0]
    await reporter.log(f"интерпретационных вызовов: {n_therapy}")

    # ------------------------------------------------ 6. statistics
    await reporter.stage("statistics", 80, "снимки когорты -> stats_snapshots")
    with db.get_db(app_state["db_path"]) as c:
        snaps = so.all_snapshots(conn=c)
        cur = c.execute("INSERT INTO analysis_runs (created_at, params, status, "
                        "n_samples, summary) VALUES (datetime('now'), ?, 'ok', ?, ?)",
                        (json.dumps(merged, default=json_default), len(samples),
                         json.dumps(snaps.get("cohort", {}), default=json_default)))
        run_id = cur.lastrowid
        for kind, payload in snaps.items():
            c.execute("INSERT INTO stats_snapshots (run_id, kind, payload) "
                      "VALUES (?, ?, ?)",
                      (run_id, kind, json.dumps(payload, ensure_ascii=False,
                                                default=json_default)))
        c.commit()
    await reporter.log("снимки статистики записаны")
    return {"samples": len(samples), "drivers": len(driver_rows),
            "proteins": len(proteins_out), "therapy_calls": n_therapy,
            "run_id": run_id}


async def _uniprot_cached(gene: str, enrich_client: EnrichmentClient
                          ) -> Optional[dict]:
    cache = app_state.setdefault("cache", {})
    key = f"uniprot::{gene}"
    if key in cache:
        return cache[key]
    with db.get_db(app_state["db_path"]) as c:
        uni = await enrich_client.uniprot_for_gene(gene, conn=c)
    cache[key] = uni
    return uni


async def _civic_cached(gene: str, enrich_client: EnrichmentClient,
                        civic_cache: Dict[str, dict]) -> dict:
    if gene in civic_cache:
        return civic_cache[gene]
    with db.get_db(app_state["db_path"]) as c:
        civic = await enrich_client.civic_for_gene_variant(gene, conn=c)
    civic_cache[gene] = civic
    return civic


def rescore_all(weights: dict) -> None:
    """Recompute the 7-factor OncoTarget Score for every stored protein."""
    with db.get_db(app_state["db_path"]) as c:
        proteins = db.rows_to_dicts(c.execute("SELECT * FROM proteins").fetchall())
        drivers = {r["gene"]: dict(r) for r in c.execute(
            "SELECT * FROM gene_drivers").fetchall()}
        for p in proteins:
            drow = drivers.get(p["gene"], {})
            payload = {
                "motifs": jsonl(p.get("motifs"), []),
                "neoantigens": jsonl(p.get("neoantigens_json"), []),
            }
            tier = "NONE"
            civic = jsonl(p.get("civic_json"), {})
            for it in civic.get("items", [])[:8]:
                lvl = str(it.get("evidence_level") or "").upper()
                if lvl in ("A", "B"):
                    tier = "I-B" if lvl == "B" else "I-A"
                    break
                if lvl == "C" and tier == "NONE":
                    tier = "II"
            score, detail = onco_target_score(
                drow, payload,
                has_structure=bool(p.get("structure_path") or
                                   jsonl(p.get("pdb_entries"), [])),
                clinical_tier=tier, weights=weights)
            c.execute("UPDATE proteins SET target_score=?, score_detail=? "
                      "WHERE id=?",
                      (score, json.dumps(detail, ensure_ascii=False), p["id"]))
        c.commit()


# ===========================================================================
# ROUTES
# ===========================================================================
def register_routes(app: FastAPI, settings: Settings, manager: JobManager) -> None:

    # ------------------------------------------------------------- system
    @app.get("/api/system/health")
    async def health(request: Request):
        check_auth(request)
        return manager.system_health()

    @app.get("/api/config")
    async def config_route(request: Request):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            n_samples = c.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
        return {"settings": settings.to_dict(), "presets": ONCO_PRESETS,
                "analysis_defaults": ANALYSIS_DEFAULTS,
                "reference_genome": cfg.REFERENCE_GENOME,
                "grch38_chroms": [c2["name"] for c2 in mk.GRCH38_CHROMS],
                "n_samples": n_samples,
                "driver_kb_count": len(mk.CANCER_DRIVERS),
                "sbs_signatures": mk.SBS_SIGNATURE_ORDER,
                "guideline": interpreter.guideline_meta()}

    @app.get("/api/jobs")
    async def jobs(request: Request):
        check_auth(request)
        return manager.list_jobs()

    @app.get("/api/jobs/{job_id}")
    async def job_detail(job_id: int, request: Request):
        check_auth(request)
        job = manager.get_job(job_id)
        if job is None:
            raise HTTPException(404, "job not found")
        return job

    @app.post("/api/jobs/{job_id}/{action}")
    async def job_control(job_id: int, action: str, request: Request):
        check_auth(request)
        if action == "cancel":
            ok = manager.request_cancel(job_id)
        elif action == "pause":
            ok = manager.request_pause(job_id)
        elif action == "resume":
            ok = manager.request_resume(job_id)
        else:
            raise HTTPException(404, "unknown action")
        if not ok:
            raise HTTPException(404, "job not found")
        return {"ok": ok}

    @app.websocket("/ws/jobs")
    async def ws_jobs(ws: WebSocket):
        await ws.accept()
        q = await manager.register_ws()
        try:
            await ws.send_json({"type": "snapshot", "jobs": manager.list_jobs()})
            while True:
                payload = await q.get()
                await ws.send_json(payload)
        except WebSocketDisconnect:
            pass
        finally:
            manager.unregister_ws(q)

    # ---------------------------------------------------------- datasets
    @app.get("/api/datasets")
    async def datasets(request: Request, q: str = "", cancer_type: str = ""):
        check_auth(request)
        rows = included_samples()
        q_l = q.lower().strip()
        out = []
        for s in rows:
            if q_l and q_l not in str(s).lower():
                continue
            if cancer_type and cancer_type.upper() != (s.get("cancer_type") or ""):
                continue
            out.append({k: s.get(k) for k in (
                "sample_id", "patient_id", "study_id", "cancer_type",
                "cancer_type_ru", "oncotree_code", "icd10", "tissue_group",
                "source", "stage", "sex", "age", "tumor_purity", "tmb",
                "tmb_status", "msi_status", "hrd_status", "n_variants",
                "n_drivers", "n_cnv", "n_fusions", "sbs_weights", "pathways",
                "status", "included")})
        with db.get_db(app_state["db_path"]) as c:
            cohorts = db.rows_to_dicts(c.execute(
                "SELECT * FROM cohorts ORDER BY imported_at DESC").fetchall())
        return {"samples": out, "cohorts": cohorts}

    @app.get("/api/catalog/cbioportal")
    async def catalog_cbioportal(request: Request, q: str = "",
                                 cancer_type: str = "", limit: int = 50):
        check_auth(request)
        client = OncoClient(cbioportal_token=settings.cbioportal_token,
                            gdc_token=settings.gdc_token)
        try:
            try:
                cancer_types = await client.list_cancer_types()
                studies = await client.list_studies(cancer_type_id=cancer_type or None,
                                                    q=q, limit=limit)
                return {"cancer_types": cancer_types[:200],
                        "studies": studies, "offline": False}
            except Exception as exc:  # noqa: BLE001 — soft offline
                return {"cancer_types": [], "studies": [], "offline": True,
                        "error": str(exc)[:300]}
        finally:
            await close_client(client)

    @app.post("/api/datasets/harvest")
    async def datasets_harvest(request: Request):
        check_auth(request)
        body = await request.json()
        job_id = await manager.submit("harvest", body.get("label")
                                      or f"Импорт когорты ({body.get('preset')})",
                                      body, run_harvest)
        return {"job_id": job_id}

    @app.post("/api/analysis/run")
    async def analysis_run(request: Request):
        check_auth(request)
        body = await request.json()
        job_id = await manager.submit("analysis", body.get("label")
                                      or "Пан-онкологический анализ когорты",
                                      body, run_analysis)
        return {"job_id": job_id}

    @app.post("/api/datasets/upload")
    async def datasets_upload(request: Request, file: UploadFile = File(...),
                              sample_id: str = Form(...),
                              cancer_type: str = Form("OTHER"),
                              oncotree_code: str = Form(""),
                              icd10: str = Form(""),
                              tumor_purity: float = Form(None)):
        check_auth(request)
        if not sample_id:
            raise HTTPException(422, "sample_id обязателен")
        fname = file.filename or "upload.vcf"
        content = await file.read()
        lower = fname.lower()
        if lower.endswith((".vcf", ".vcf.gz")):
            variants = parse_vcf(content, fname, {"sample_id": sample_id})
        elif lower.endswith((".maf", ".tsv", ".txt")):
            text = content.decode("utf-8", "replace")
            variants = parse_maf(text, {"sample_id": sample_id})
        else:
            raise HTTPException(415, "поддерживаются .vcf, .vcf.gz, .maf, .tsv")
        uploads_dir = settings.uploads_dir
        dest = uploads_dir / f"{sample_id}_{fname}".replace("/", "_")
        dest.write_bytes(content)
        rec = {"sample_id": sample_id, "cancer_type": cancer_type,
               "oncotree_code": oncotree_code, "icd10": icd10,
               "tumor_purity": tumor_purity, "variants": variants,
               "cnvs": [], "fusions": [], "study_id": "upload",
               "files": {"upload": str(dest)}}
        with db.get_db(app_state["db_path"]) as c:
            n = persist_sample(c, rec, "upload")
            c.commit()
        return {"sample_id": sample_id, "n_variants": n}

    @app.post("/api/datasets/manual")
    async def datasets_manual(request: Request):
        check_auth(request)
        body = await request.json()
        sample_id = (body.get("sample_id") or "").strip()
        if not sample_id:
            raise HTTPException(422, "sample_id обязателен")
        meta = {"sample_id": sample_id}
        parsed = parse_manual_alterations(body.get("alterations_text") or "", meta)
        rec = {"sample_id": sample_id,
               "cancer_type": body.get("cancer_type") or "OTHER",
               "oncotree_code": body.get("oncotree_code", ""),
               "icd10": body.get("icd10", ""),
               "tumor_purity": body.get("tumor_purity"),
               "variants": parsed["variants"], "cnvs": parsed["cnvs"],
               "fusions": parsed["fusions"], "study_id": "manual",
               "markers": {"msi_status": None, "hrd_status": None,
                           "tmb": next((m["value"] for m in parsed["markers"]
                                        if m["marker"] == "tmb"), None)}}
        for m in parsed["markers"]:
            if m["marker"] == "msi_status":
                rec["markers"]["msi_status"] = m["value"]
            elif m["marker"] == "hrd_status":
                rec["markers"]["hrd_status"] = m["value"]
        # markers are applied during analysis (analyze_sample_worker reads them)
        with db.get_db(app_state["db_path"]) as c:
            n = persist_sample(c, rec, "manual")
            c.commit()
        return {"sample_id": sample_id, "n_variants": len(parsed["variants"]),
                "n_cnv": len(parsed["cnvs"]), "n_fusions": len(parsed["fusions"])}

    @app.post("/api/datasets/toggle")
    async def datasets_toggle(request: Request):
        check_auth(request)
        body = await request.json()
        sid = body.get("sample_id")
        with db.get_db(app_state["db_path"]) as c:
            row = c.execute("SELECT included FROM samples WHERE sample_id=?",
                            (sid,)).fetchone()
            if row is None:
                raise HTTPException(404, "sample not found")
            new = 0 if row["included"] else 1
            c.execute("UPDATE samples SET included=? WHERE sample_id=?",
                      (new, sid))
            c.commit()
        return {"sample_id": sid, "included": new}

    @app.post("/api/datasets/delete")
    async def datasets_delete(request: Request):
        check_auth(request)
        body = await request.json()
        sid = body.get("sample_id")
        with db.get_db(app_state["db_path"]) as c:
            for table in ("variants", "cnv_calls", "fusion_calls", "therapy_calls"):
                c.execute(f"DELETE FROM {table} WHERE sample_id=?", (sid,))
            c.execute("DELETE FROM samples WHERE sample_id=?", (sid,))
            c.commit()
        return {"deleted": sid}

    # ------------------------------------------------------- genome map
    @app.get("/api/genome/overview")
    async def genome_overview(request: Request):
        check_auth(request)
        bin_size = 5_000_000
        chroms_geo = mk.GRCH38_CHROMS
        chrom_meta = {c["name"]: c for c in chroms_geo}
        density: Dict[str, List[int]] = {c["name"]: [] for c in chroms_geo}
        cnv_amp: Dict[str, List[int]] = {c["name"]: [] for c in chroms_geo}
        cnv_del: Dict[str, List[int]] = {c["name"]: [] for c in chroms_geo}
        with db.get_db(app_state["db_path"]) as c:
            for row in c.execute(
                    "SELECT chrom, pos FROM variants WHERE pos IS NOT NULL"):
                meta = chrom_meta.get(row["chrom"])
                if not meta or not row["pos"]:
                    continue
                idx = min(int(row["pos"]) // bin_size,
                          int(meta["length"]) // bin_size)
                bins = density[row["chrom"]]
                while len(bins) <= idx:
                    bins.append(0)
                bins[idx] += 1
            for row in c.execute(
                    "SELECT chrom, start, cn_state FROM cnv_calls WHERE "
                    "cn_state IN ('AMP','HOMDEL')"):
                meta = chrom_meta.get(row["chrom"])
                if not meta:
                    continue
                start = row["start"] or 0
                idx = min(int(start) // bin_size, int(meta["length"]) // bin_size)
                target = cnv_amp if row["cn_state"] == "AMP" else cnv_del
                bins = target[row["chrom"]]
                while len(bins) <= idx:
                    bins.append(0)
                bins[idx] += 1
            fusions = db.rows_to_dicts(c.execute(
                "SELECT gene_5p, chrom_5p, pos_5p, gene_3p, chrom_3p, pos_3p, "
                "COUNT(*) AS count, MAX(is_driver) AS is_driver FROM fusion_calls "
                "GROUP BY gene_5p, gene_3p").fetchall())
            driver_markers = db.rows_to_dicts(c.execute(
                "SELECT gene, chrom, start, end, role, pathway, prevalence FROM "
                "gene_drivers WHERE mutated_samples > 0 ORDER BY driver_score "
                "DESC LIMIT 80").fetchall())
        return {"chroms": chroms_geo, "bin_size": bin_size,
                "mutation_density": density, "cnv_amp": cnv_amp,
                "cnv_del": cnv_del, "fusions": fusions,
                "driver_markers": driver_markers}

    @app.get("/api/genome/region")
    async def genome_region(request: Request, chrom: str,
                            start: int = 0, end: int = 0):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            drivers = db.rows_to_dicts(c.execute(
                "SELECT * FROM gene_drivers WHERE chrom=? AND start IS NOT NULL "
                "AND ((end >= ? AND start <= ?) OR (? = 0)) ORDER BY prevalence DESC",
                (chrom, start, end or 10**12, start)).fetchall())
            variants = db.rows_to_dicts(c.execute(
                "SELECT sample_id, pos, gene, hgvsp, variant_class, vaf, "
                "is_driver FROM variants WHERE chrom=? AND pos BETWEEN ? AND ? "
                "ORDER BY pos LIMIT 2000",
                (chrom, start, end or 10**12)).fetchall())
            cnvs = db.rows_to_dicts(c.execute(
                "SELECT sample_id, gene, start, end, cn_state, log2_ratio FROM "
                "cnv_calls WHERE chrom=? AND ((end >= ? AND start <= ?) OR (?=0)) "
                "ORDER BY start LIMIT 1000",
                (chrom, start, end or 10**12, start)).fetchall())
        return {"chrom": chrom, "start": start, "end": end,
                "drivers": drivers, "variants": variants, "cnv": cnvs}

    # ---------------------------------------------------------- drivers
    @app.get("/api/drivers")
    async def drivers_list(request: Request, min_prev: float = 0.0,
                           pathway: str = "", role: str = "", q: str = "",
                           limit: int = 200):
        check_auth(request)
        q_l = q.lower().strip()
        out = []
        with db.get_db(app_state["db_path"]) as c:
            rows = db.rows_to_dicts(c.execute(
                "SELECT * FROM gene_drivers ORDER BY driver_score DESC").fetchall())
        for r in rows:
            if (r.get("prevalence") or 0) < min_prev:
                continue
            if pathway and (r.get("pathway") or "") != pathway:
                continue
            if role and (r.get("role") or "") != role:
                continue
            if q_l and q_l not in str(r.get("gene", "")).lower():
                continue
            r["tumor_types"] = jsonl(r.pop("tumor_types_json"), [])
            r["domains"] = jsonl(r.pop("domains_json"), [])
            r["lollipop"] = jsonl(r.pop("lollipop_json"), [])
            out.append(r)
            if len(out) >= limit:
                break
        return {"total": len(out), "drivers": out}

    @app.get("/api/drivers/{gene}")
    async def driver_card(gene: str, request: Request):
        check_auth(request)
        gene_u = gene.upper()
        with db.get_db(app_state["db_path"]) as c:
            row = c.execute("SELECT * FROM gene_drivers WHERE gene=?",
                            (gene_u,)).fetchone()
            variants = db.rows_to_dicts(c.execute(
                "SELECT sample_id, hgvsp, aa_pos, variant_class, vaf, depth, "
                "clonality, is_hotspot, grantham_dist FROM variants WHERE gene=? "
                "ORDER BY aa_pos LIMIT 500", (gene_u,)).fetchall())
            protein = c.execute("SELECT id, mutation_label, target_score FROM "
                                "proteins WHERE gene=? ORDER BY target_score DESC "
                                "LIMIT 1", (gene_u,)).fetchone()
        if row is None:
            raise HTTPException(404, f"ген {gene} не в когорте")
        card = db.row_to_dict(row)
        kb = mk.CANCER_DRIVERS.get(gene_u, {})
        card["kb"] = {"chrom": kb.get("chrom"), "start": kb.get("start"),
                      "end": kb.get("end"), "role": kb.get("role"),
                      "pathway": kb.get("pathway"), "hotspots": kb.get("hotspots", []),
                      "length_aa": kb.get("length_aa"), "uniprot_acc": kb.get("uniprot_acc")}
        card["domains"] = jsonl(card.pop("domains_json", None),
                                kb.get("domains", []))
        card["lollipop"] = jsonl(card.pop("lollipop_json", None), [])
        card["tumor_types"] = jsonl(card.pop("tumor_types_json"), [])
        length_aa = card["kb"]["length_aa"] or 500
        card["wt_mut_diff"] = {"length_aa": length_aa,
                               "note": "компактный дифф ±15 а.о. строится на фронтенде"}
        card["local_variants"] = variants
        card["protein_id"] = protein["id"] if protein else None
        return card

    @app.get("/api/signatures")
    async def signatures(request: Request, sample_id: str = ""):
        check_auth(request)
        from .tumor_analyzer import build_sbs96, nnls_signatures
        with db.get_db(app_state["db_path"]) as c:
            if sample_id:
                vars_ = [dict(r) for r in c.execute(
                    "SELECT ref_allele, alt_allele, trinuc_context FROM variants "
                    "WHERE sample_id=?", (sample_id,))]
            else:
                vars_ = [dict(r) for r in c.execute(
                    "SELECT v.ref_allele, v.alt_allele, v.trinuc_context FROM "
                    "variants v JOIN samples s ON s.sample_id=v.sample_id "
                    "WHERE s.included=1")]
        spec = build_sbs96(vars_)
        weights, cosine = nnls_signatures(spec)
        return {"sample_id": sample_id or "cohort",
                "sbs96": [round(v, 4) for v in spec.tolist()],
                "labels": mk.SBS96_LABELS,
                "sbs_weights": weights,
                "signature_vectors": {n: mk.COSMIC_SBS_SIGNATURES[n]["vector"]
                                      for n in mk.SBS_SIGNATURE_ORDER},
                "descriptions_ru": {n: mk.COSMIC_SBS_SIGNATURES[n]["description_ru"]
                                    for n in mk.SBS_SIGNATURE_ORDER},
                "cosine_similarity": cosine}

    # ---------------------------------------------------------- proteins
    @app.get("/api/proteins")
    async def proteins_list(request: Request, q: str = "", sort: str = "score",
                            limit: int = 100):
        check_auth(request)
        q_l = q.lower().strip()
        order = ("target_score DESC" if sort == "score"
                 else "gene, target_score DESC")
        with db.get_db(app_state["db_path"]) as c:
            rows = db.rows_to_dicts(c.execute(
                f"SELECT id, gene, mutation_label, aa_pos, wt_aa, mut_aa, length,"
                f" mw, delta_mw, pi, delta_pi, gravy, delta_gravy, instability, "
                f"delta_instability, charge_ph74, charge_ph65, grantham_dist, "
                f"tm_count, target_score, isoform_mismatch, uniprot_acc, "
                f"structure_path FROM proteins ORDER BY {order} LIMIT ?",
                (limit,)).fetchall())
        if q_l:
            rows = [r for r in rows if q_l in str(r).lower()]
        return {"total": len(rows), "proteins": rows}

    @app.get("/api/proteins/{protein_id}")
    async def protein_detail(protein_id: int, request: Request):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            row = c.execute("SELECT * FROM proteins WHERE id=?",
                            (protein_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "protein not found")
        p = db.row_to_dict(row)
        # [GUARD-3] every JSON TEXT column is parsed BEFORE serialisation
        p["tm_segments"] = jsonl(p.get("tm_segments"), [])
        p["motifs"] = jsonl(p.get("motifs"), [])
        p["aa_comp"] = jsonl(p.get("aa_comp"), {})
        p["hydrophob"] = jsonl(p.get("hydrophob"), [])
        p["mut_hydrophob"] = jsonl(p.get("mut_hydrophob"), [])
        p["hotspot_profile"] = jsonl(p.get("hotspot_profile"), [])
        p["score_detail"] = jsonl(p.get("score_detail"), {})
        p["neoantigens"] = jsonl(p.pop("neoantigens_json", None), [])
        p["variants"] = jsonl(p.pop("variants_json", None), [])
        p["uniprot"] = jsonl(p.pop("uniprot_json", None), {})
        p["pdb_entries"] = jsonl(p.get("pdb_entries"), [])
        p["civic"] = jsonl(p.pop("civic_json", None), {"items": [], "offline": True})
        return p

    @app.get("/api/proteins/{protein_id}/structure")
    async def protein_structure(protein_id: int, request: Request):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            row = c.execute("SELECT structure_path, af_model_id, uniprot_acc "
                            "FROM proteins WHERE id=?", (protein_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "protein not found")
        path = row["structure_path"]
        if path and Path(path).exists():
            return FileResponse(path, media_type="text/plain")
        raise HTTPException(404, "структура не скачана — запустите обогащение "
                                 "(AlphaFold/PDB) при доступе в интернет")

    @app.post("/api/proteins/{protein_id}/enrich")
    async def protein_enrich(protein_id: int, request: Request):
        check_auth(request)
        body = await request.json()
        do_af = bool(body.get("alphafold", False))
        stats = await enrich_proteins(app_state["db_path"], settings.structures_dir,
                                      [protein_id], do_alphafold=do_af)
        rescore_all(ANALYSIS_DEFAULTS["target_weights"])
        return stats

    @app.post("/api/proteins/rescore")
    async def proteins_rescore(request: Request):
        check_auth(request)
        body = await request.json()
        preset = body.get("preset", "balanced")
        weights = ANALYSIS_DEFAULTS["score_presets"].get(preset)
        if weights is None:
            raise HTTPException(422, f"неизвестный профиль {preset}")
        rescore_all(weights)
        return {"preset": preset, "weights": weights}

    @app.get("/api/proteins/{protein_id}/docking_pack")
    async def docking_pack(protein_id: int, request: Request, fmt: str = "json"):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            p = db.row_to_dict(c.execute("SELECT * FROM proteins WHERE id=?",
                                         (protein_id,)).fetchone() or {})
        if not p:
            raise HTTPException(404, "protein not found")
        pack = {
            "protein_id": p["id"], "gene": p["gene"],
            "mutation_label": p["mutation_label"], "aa_pos": p["aa_pos"],
            "wt_aa": p["wt_aa"], "mut_aa": p["mut_aa"],
            "grantham_dist": p["grantham_dist"],
            "is_hotspot": 1 if max(jsonl(p.get("hotspot_profile"), [0])
                                   or [0]) >= 0.99 else 0,
            "mw": p["mw"], "delta_mw": p["delta_mw"], "pi": p["pi"],
            "delta_pi": p["delta_pi"], "gravy": p["gravy"],
            "delta_gravy": p["delta_gravy"], "instability": p["instability"],
            "delta_instability": p["delta_instability"],
            "charge_ph74": p["charge_ph74"], "charge_ph65": p["charge_ph65"],
            "delta_charge_ph74": p["delta_charge_ph74"],
            "delta_charge_ph65": p["delta_charge_ph65"],
            "tm_count": p["tm_count"],
            "motifs": jsonl(p.get("motifs"), []),
            "target_score": p["target_score"], "uniprot_acc": p["uniprot_acc"],
        }
        if fmt == "csv":
            buf = ["key,value"]
            for k, v in pack.items():
                if isinstance(v, list):
                    continue
                buf.append(f"{k},{v}")
            return PlainTextResponse("\n".join(buf), media_type="text/csv")
        return pack

    # ---------------------------------------------------------- onco / КР
    @app.get("/api/onco/oncoprint")
    async def onco_oncoprint(request: Request):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            return so.oncoprint_snapshot(c)

    @app.get("/api/onco/pathways")
    async def onco_pathways(request: Request):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            return so.pathways_snapshot(c)

    @app.get("/api/onco/therapies")
    async def onco_therapies(request: Request):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            return so.therapy_snapshot(c)

    @app.get("/api/onco/comutation")
    async def onco_comutation(request: Request):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            return so.comutation_snapshot(c)

    @app.get("/api/onco/pca")
    async def onco_pca(request: Request, basis: str = "drivers"):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            return so.pca_snapshot(c, basis=basis)

    @app.get("/api/onco/minzdrav/{sample_id}")
    async def onco_minzdrav(sample_id: str, request: Request):
        check_auth(request)
        with db.get_db(app_state["db_path"]) as c:
            s = c.execute("SELECT * FROM samples WHERE sample_id=?",
                          (sample_id,)).fetchone()
            if s is None:
                raise HTTPException(404, "sample not found")
            srow = db.row_to_dict(s)
            vars_ = db.rows_to_dicts(c.execute(
                "SELECT * FROM variants WHERE sample_id=?",
                (sample_id,)).fetchall())
            cnvs = db.rows_to_dicts(c.execute(
                "SELECT * FROM cnv_calls WHERE sample_id=?",
                (sample_id,)).fetchall())
            fus = db.rows_to_dicts(c.execute(
                "SELECT * FROM fusion_calls WHERE sample_id=?",
                (sample_id,)).fetchall())
            prot_by_gene = {r["gene"].upper(): r["id"] for r in c.execute(
                "SELECT id, gene FROM proteins")}
        markers = jsonl(srow.get("files"), {})
        markers = markers.get("markers", {}) if isinstance(markers, dict) else {}
        meta = {"sample_id": sample_id,
                "cancer_type": srow.get("cancer_type"),
                "cancer_type_ru": srow.get("cancer_type_ru"),
                "tmb": srow.get("tmb"), "tmb_status": srow.get("tmb_status"),
                "msi_status": srow.get("msi_status"),
                "hrd_status": srow.get("hrd_status")}
        for k in ("msi_status", "hrd_status"):
            if not meta.get(k) and markers.get(k):
                meta[k] = markers[k]
        return interpreter.interpret_sample(meta, vars_, cnvs, fus,
                                            proteins_by_gene=prot_by_gene)

    @app.get("/api/kb/minzdrav")
    async def kb_minzdrav(request: Request):
        check_auth(request)
        return interpreter.kb_summary()

    # ---------------------------------------------------------- stats
    @app.get("/api/stats/{kind}")
    async def stats_kind(kind: str, request: Request):
        check_auth(request)
        if kind not in ("cohort", "tmb", "comutation", "pathways", "proteome",
                        "oncoprint", "therapy", "pca"):
            raise HTTPException(404, f"unknown stats kind {kind}")
        with db.get_db(app_state["db_path"]) as c:
            if kind == "cohort":
                return so.cohort_snapshot(c)
            if kind == "tmb":
                return so.tmb_snapshot(c)
            if kind == "comutation":
                return so.comutation_snapshot(c)
            if kind == "pathways":
                return so.pathways_snapshot(c)
            if kind == "proteome":
                return so.proteome_snapshot(c)
            if kind == "oncoprint":
                return so.oncoprint_snapshot(c)
            if kind == "therapy":
                return so.therapy_snapshot(c)
            if kind == "pca":
                return so.pca_snapshot(c, basis="drivers")

    # ---------------------------------------------------------- export
    @app.get("/api/export/{kind}")
    async def export_kind(kind: str, request: Request):
        check_auth(request)
        if kind not in exporter.EXPORT_KINDS:
            raise HTTPException(404, f"unknown export kind {kind}")
        filename, builder = exporter.EXPORT_KINDS[kind]
        with db.get_db(app_state["db_path"]) as c:
            path = exporter.export(c, kind, settings.data_dir)
        media = ("application/vnd.openxmlformats-officedocument."
                 "spreadsheetml.sheet" if kind == "xlsx"
                 else "text/html" if kind == "html"
                 else "application/json" if kind == "json"
                 else "text/plain")
        return FileResponse(path, filename=filename, media_type=media)
