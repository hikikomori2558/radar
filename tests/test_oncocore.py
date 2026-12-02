"""Интеграционный smoke-тест OncoCore Workbench (Фаза 7.4).

Покрывает: импорт встроенной эталонной когорты -> полный аналитический
пайплайн (tumor analysis / drivers / therapy КР МЗ РФ / statistics) -> все
12 видов экспорта -> проверки GUARD-1/2/5 + [GUARD-3]-безопасность JSON.
API-уровень (TestClient) подключается ниже (API_TESTS ниже по фазе 6).
"""
import json
import shutil
import tempfile
from pathlib import Path

import pytest

from backend import (database as db, driver_engine as de, exporter as ex,
                     minzdrav_onco_interpreter as mi, onco_client as oc,
                     protein_assembler as pa, stats_and_onco as so,
                     tumor_analyzer as ta)
from backend.protein_assembler import assemble_proteins_worker as _assemble  # noqa: F401 (used via pa)
from backend.config import ANALYSIS_DEFAULTS


@pytest.fixture()
def analysed_db():
    """Import the builtin cohort, run the full pipeline, return (conn, tmpdir)."""
    tmp = Path(tempfile.mkdtemp(prefix="oncocore_test_"))
    dbp = tmp / "oncocore.db"
    params = {k: ANALYSIS_DEFAULTS[k] for k in ("tmb_capture_mb", "tmb_high_threshold",
                                                "min_vaf", "clonal_vaf_threshold")}
    cohort = oc.build_builtin_pancancer_cohort()
    results = []
    with db.get_db(dbp) as conn:
        for s in cohort["samples"]:
            r = ta.analyze_sample_worker({"sample": s, "params": params})
            results.append(r)
            db.upsert_sample(conn, {
                "sample_id": s["sample_id"], "patient_id": s["patient_id"],
                "study_id": s["study_id"], "cancer_type": s["cancer_type"],
                "cancer_type_ru": s["cancer_type"], "icd10": s["cancer_type"],
                "source": s["source"], "tumor_purity": s.get("tumor_purity"),
                "tmb": r["tmb"], "tmb_status": r["tmb_status"],
                "msi_status": r["msi_status"], "hrd_status": r["hrd_status"],
                "n_variants": r["n_variants"], "n_drivers": r["n_drivers"],
                "n_cnv": len(s.get("cnvs", [])),
                "n_fusions": len(s.get("fusions", [])),
                "sbs_weights_json": json.dumps(r["sbs_weights"]),
                "pathways_json": json.dumps(r["pathways"]),
                "imported_at": "test"})
            for v in r["variants"]:
                conn.execute(
                    "INSERT INTO variants (sample_id, chrom, pos, ref_allele, "
                    "alt_allele, gene, hgvsp, aa_pos, wt_aa, mut_aa, "
                    "variant_class, vaf, depth, clonality, is_driver, "
                    "driver_role, pathway, trinuc_context, grantham_dist, "
                    "is_hotspot) VALUES (:sample_id,:chrom,:pos,:ref_allele,"
                    ":alt_allele,:gene,:hgvsp,:aa_pos,:wt_aa,:mut_aa,"
                    ":variant_class,:vaf,:depth,:clonality,:is_driver,"
                    ":driver_role,:pathway,:trinuc_context,:grantham_dist,"
                    ":is_hotspot)", v)
            for c in s.get("cnvs", []):
                conn.execute(
                    "INSERT INTO cnv_calls (sample_id, chrom, start, end, gene,"
                    " cn_state, log2_ratio, copy_number, is_driver) "
                    "VALUES (?,?,?,?,?,?,?,?,1)",
                    (c["sample_id"], c["chrom"], c.get("start"), c.get("end"),
                     c["gene"], c["cn_state"], c.get("log2_ratio"),
                     c.get("copy_number")))
            for f in s.get("fusions", []):
                conn.execute(
                    "INSERT INTO fusion_calls (sample_id, gene_5p, chrom_5p, "
                    "pos_5p, gene_3p, chrom_3p, pos_3p, fusion_name, in_frame,"
                    " is_driver) VALUES (?,?,?,?,?,?,?,?,?,1)",
                    (f["sample_id"], f["gene_5p"], f["chrom_5p"], f.get("pos_5p"),
                     f["gene_3p"], f["chrom_3p"], f.get("pos_3p"), f["fusion_name"],
                     f.get("in_frame", 1)))
        conn.commit()

        # drivers stage
        samples_db = db.rows_to_dicts(
            conn.execute("SELECT * FROM samples WHERE included=1").fetchall())
        sid_to_ct = {s["sample_id"]: s["cancer_type"] for s in samples_db}
        gene_map = {}
        for r in results:
            for v in r["variants"]:
                if v["gene"]:
                    gene_map.setdefault(v["gene"], []).append(
                        {**v, "cancer_type_ru": sid_to_ct.get(r["sample_id"], "")})
        cnv_rows = db.rows_to_dicts(conn.execute("SELECT * FROM cnv_calls").fetchall())
        for c in cnv_rows:
            gene_map.setdefault(c["gene"], [])
        payload = {"n_samples": len(results), "min_recurrence_pct": 5.0, "genes": []}
        for g, vs in gene_map.items():
            payload["genes"].append({
                "gene": g, "variants": vs,
                "cnv_amp_count": sum(1 for c in cnv_rows
                                     if c["gene"] == g and c["cn_state"] == "AMP"),
                "cnv_homdel_count": sum(1 for c in cnv_rows
                                        if c["gene"] == g and c["cn_state"] == "HOMDEL"),
                "fusion_count": 0,
            })
        rows = de.compute_drivers_worker(payload)
        for r in rows:
            conn.execute(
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

        # therapy stage (КР МЗ РФ levels 1+2)
        for s in samples_db:
            vars_ = db.rows_to_dicts(conn.execute(
                "SELECT * FROM variants WHERE sample_id=?",
                (s["sample_id"],)).fetchall())
            cnvs = db.rows_to_dicts(conn.execute(
                "SELECT * FROM cnv_calls WHERE sample_id=?",
                (s["sample_id"],)).fetchall())
            fus = db.rows_to_dicts(conn.execute(
                "SELECT * FROM fusion_calls WHERE sample_id=?",
                (s["sample_id"],)).fetchall())
            card = mi.interpret_sample(s, vars_, cnvs, fus)
            for e in card["sensitivity_matches"]:
                conn.execute(
                    "INSERT INTO therapy_calls (sample_id, gene, biomarker, "
                    "alteration_type, therapy_class, drugs_ru, effect, "
                    "evidence_level, escat_tier, router_tier, kr_ref, source) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (s["sample_id"], e["gene"], e["biomarker"], "",
                     e["therapy_class"], ", ".join(e["drugs_ru"]), "sensitivity",
                     e["escat_tier"], e["escat_tier"], e["router_tier"],
                     e["kr_ref"], "kr_rf"))
            for e in card["resistance_alerts"]:
                conn.execute(
                    "INSERT INTO therapy_calls (sample_id, gene, biomarker, "
                    "alteration_type, therapy_class, drugs_ru, effect, "
                    "evidence_level, escat_tier, router_tier, kr_ref, source) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (s["sample_id"], e["gene"], e["biomarker"], "",
                     "Резистентность", "", "resistance", e["escat_tier"],
                     e["escat_tier"], e["router_tier"], e["kr_ref"], "kr_rf"))
        conn.commit()

        # proteins stage (synthetic canonical sequences — offline-safe).
        # Uses real hotspot codons (EGFR L858R / KRAS G12C / TP53 R248Q).
        seq_egfr = ("MSKGNGSALNILQRPGE" + "RTTSLIRVGD" + "ACDEFGHIKLMNPQSTVWY" * 8
                    + "L" + "GENQVVLHNG" + "YSGHIIS" + "GGQRQQVT" + "LQPRK")
        seq_kras = ("MTEYKLVVVGAGGVGKSALTIQLIQNHFVDEYDPTIEDSYRKQVVIDGET"
                    "CLLDILDTAGQEEYSAMRDQYMRTGEGFLCVFAINNTKSFEDIHQYREQI")
        seq_tp53 = ("MEEPQSDPSVEPPLSQETFSDLWKLLPENNVLSPLPSQAMDDLMLWSPFD"
                    "TSQQPPPQILGPPTSRPIAS" + "RC" + "SVSFV" + "GGEDASS" +
                    "KGPPLSPET" + "LGS" + "EPLLLL" + "LSRVN" + "TEET" * 4)
        lollipop_for = lambda gene: next((r for r in rows if r["gene"] == gene),
                                         {})
        targets = [
            {"gene": "EGFR", "mutation_label": "L858R", "aa_pos": 45,
             "wt_aa": "L", "mut_aa": "R", "variant_class": "missense",
             "wt_seq": seq_egfr, "uniprot_acc": "P00533", "product": "",
             "clinical_tier": "I-A", "driver_row": lollipop_for("EGFR")},
            {"gene": "KRAS", "mutation_label": "G12C", "aa_pos": 12,
             "wt_aa": "G", "mut_aa": "C", "variant_class": "missense",
             "wt_seq": seq_kras, "uniprot_acc": "P01116", "product": "",
             "clinical_tier": "II", "driver_row": lollipop_for("KRAS")},
            {"gene": "TP53", "mutation_label": "R248Q", "aa_pos": 80,
             "wt_aa": "R", "mut_aa": "Q", "variant_class": "missense",
             "wt_seq": seq_tp53, "uniprot_acc": "P04637", "product": "",
             "clinical_tier": "III", "driver_row": lollipop_for("TP53")},
        ]
        built = pa.assemble_proteins_worker({
            "params": {"target_weights": ANALYSIS_DEFAULTS["target_weights"]},
            "targets": targets})
        pos_by_label = {(t["gene"], t["mutation_label"]): t for t in targets}
        _PROT_COLS = ("gene, mutation_label, aa_pos, wt_aa, mut_aa, product, "
                      "wt_seq, mut_seq, length, mw, delta_mw, pi, delta_pi, "
                      "gravy, delta_gravy, instability, delta_instability, "
                      "aromaticity, extinction, charge_ph74, charge_ph65, "
                      "delta_charge_ph74, delta_charge_ph65, grantham_dist, "
                      "tm_count, tm_segments, motifs, aa_comp, hydrophob, "
                      "mut_hydrophob, hotspot_profile, neoantigens_json, "
                      "variants_json, isoform_mismatch, isoform_note, "
                      "target_score, score_detail, uniprot_acc").split(", ")
        _PROT_VALS = ",".join("?" * len(_PROT_COLS))
        for p in built["proteins"]:
            conn.execute(
                f"INSERT INTO proteins ({', '.join(_PROT_COLS)}) "
                f"VALUES ({_PROT_VALS})",
                (p["gene"], p["mutation_label"], p["aa_pos"], p["wt_aa"],
                 p["mut_aa"], p["product"], p["wt_seq"], p["mut_seq"],
                 p["length"], p["mw"], p["delta_mw"], p["pi"], p["delta_pi"],
                 p["gravy"], p["delta_gravy"], p["instability"],
                 p["delta_instability"], p["aromaticity"], p["extinction"],
                 p["charge_ph74"], p["charge_ph65"], p["delta_charge_ph74"],
                 p["delta_charge_ph65"], p["grantham_dist"], p["tm_count"],
                 json.dumps(p["tm_segments"]), json.dumps(p["motifs"]),
                 json.dumps(p["aa_comp"]), json.dumps(p["hydrophob"]),
                 json.dumps(p["mut_hydrophob"]), json.dumps(p["hotspot_profile"]),
                 json.dumps(p["neoantigens"]), json.dumps(p["variants_json"]),
                 p["isoform_mismatch"], p["isoform_note"], p["target_score"],
                 json.dumps(p["score_detail"]), p["uniprot_acc"]))
        conn.commit()
    yield conn, tmp
    conn.close()
    shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
def test_builtin_cohort_size():
    cohort = oc.build_builtin_pancancer_cohort()
    assert len(cohort["samples"]) == 24
    types = {s["cancer_type"] for s in cohort["samples"]}
    assert {"LUAD", "BRCA", "COAD", "SKCM", "OV", "PAAD", "GBM", "LAML",
            "CML", "CLL", "GIST", "OTHER"} <= types


def test_pipeline_markers(analysed_db):
    conn, _ = analysed_db
    crc2 = conn.execute("SELECT * FROM samples WHERE sample_id='CRC-002'").fetchone()
    assert crc2["msi_status"] == "MSI-H/dMMR"
    assert crc2["tmb_status"] == "TMB-H"
    brca2 = conn.execute("SELECT * FROM samples WHERE sample_id='BRCA-002'").fetchone()
    assert brca2["hrd_status"] == "HRD+"
    n_drivers = conn.execute(
        "SELECT COUNT(*) FROM variants WHERE is_driver=1").fetchone()[0]
    assert n_drivers > 20


def test_drivers_table(analysed_db):
    conn, _ = analysed_db
    tp53 = conn.execute("SELECT * FROM gene_drivers WHERE gene='TP53'").fetchone()
    assert tp53 and tp53["mutated_samples"] >= 5
    lollipop = json.loads(tp53["lollipop_json"])
    assert isinstance(lollipop, list) and lollipop
    assert all(0 <= (r["driver_score"] or 0) <= 100 for r in
               conn.execute("SELECT driver_score FROM gene_drivers"))


def test_therapy_calls_written(analysed_db):
    conn, _ = analysed_db
    n = conn.execute("SELECT COUNT(*) FROM therapy_calls").fetchone()[0]
    assert n > 10
    # ESCAT / router tiers present
    rows = conn.execute("SELECT DISTINCT escat_tier FROM therapy_calls").fetchall()
    assert any(r["escat_tier"].startswith("I") for r in rows)


def test_snapshots(analysed_db):
    conn, _ = analysed_db
    snaps = so.all_snapshots(conn)
    assert snaps["cohort"]["n_samples"] == 24
    assert len(snaps["comutation"].get("pairs", [])) > 10
    assert len(snaps["oncoprint"]["genes"]) > 10
    assert snaps["pathways"]["matrix"]
    assert snaps["pca_drivers"]["points"] and snaps["pca_sbs"]["points"]
    assert snaps["therapy"]["cells"]
    # [GUARD-3]-class check: snapshots are objects, not JSON strings
    assert isinstance(snaps["therapy"]["guideline_meta"], dict)


def test_all_12_exports(analysed_db):
    conn, tmp = analysed_db
    kinds = list(ex.EXPORT_KINDS.keys())
    assert len(kinds) == 12
    for kind in kinds:
        p = ex.export(conn, kind, tmp)
        assert p.exists() and p.stat().st_size > 200, kind
    out = tmp / "export"
    from openpyxl import load_workbook
    wb = load_workbook(out / "oncocore_analysis.xlsx")
    for expected in ("Образцы", "Драйверы", "Варианты", "CNV и слияния",
                     "Белки WT-Mut", "Неоантигены", "КР Минздрава (RUO)"):
        assert expected in wb.sheetnames, expected
    snap = json.loads((out / "oncocore_snapshot.json").read_text(encoding="utf-8"))
    assert snap["platform"] == "OncoCore Workbench"
    html = (out / "oncocore_report.html").read_text(encoding="utf-8")
    assert "RUO" in html and "КР Минздрава" in html and "lang=\"ru\"" in html


def test_guard1_peptide_identity_range():
    assert pa.peptide_identity_pct("AAAAAAAAA", "AAAAAAAAA") == 100.0
    assert 0 <= pa.peptide_identity_pct("AAAAAAAAA", "AAAAAAAAV") <= 100
    assert pa.peptide_identity_pct("", "AAA") == 0.0


def test_guard2_instability_index():
    val = pa.instability_index(
        "MTEYKLVVVGAGGVGKSALTIQLIQNHFVDEYDPTIEDSYRKQVVIDGETCLLDILDTAGQEEY")
    assert isinstance(val, float) and val == val  # finite number, no crash


def test_guard5_isoform_mismatch():
    wt = "M" + "ACDEFGHIKLMNPQRSTVWY" * 5 + "L" + "QNPVYHNQPLLPNT"
    ok = pa.apply_somatic_mutation(wt, 102, "L", "R", "missense")
    assert not ok["isoform_mismatch"] and ok["mut_seq"][101] == "R"
    bad = pa.apply_somatic_mutation(wt, 110, "L", "R", "missense")
    assert bad["isoform_mismatch"] and bad["mut_seq"] == wt
    assert "110" in bad["isoform_note"]
    oob = pa.apply_somatic_mutation(wt, 500, "L", "R", "missense")
    assert oob["isoform_mismatch"] and oob["mut_seq"] == wt


def test_guard6_circos_panstart_fixed():
    """GUARD-6: circos_view.js mouseup.pan must keep prev BEFORE nulling panStart."""
    src = (Path(__file__).resolve().parent.parent / "frontend" / "js" /
           "circos_view.js").read_text(encoding="utf-8")
    assert re.search(r"const prev = panStart;\s*panStart = null;", src), \
        "mouseup.pan должен сохранять prev ДО обнуления panStart"


import re  # noqa: E402


# ===========================================================================
# API-уровень (fastapi.testclient) — Спецификация, Фаза 7.4
# ===========================================================================
import time

from fastapi.testclient import TestClient
from backend import onco_client as _oc_mod
from backend.api_server import create_app
from backend.config import Settings as _Settings


@pytest.fixture(scope="module")
def api_client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("oncocore_api")
    app = create_app(_Settings(data_dir=tmp))
    with TestClient(app) as client:
        yield client, tmp, app


def _wait_job(client, job_id, timeout_s=90):
    deadline = time.time() + timeout_s
    job = None
    while time.time() < deadline:
        time.sleep(0.25)
        r = client.get(f"/api/jobs/{job_id}")
        assert r.status_code == 200
        job = r.json()
        if job["status"] in ("completed", "failed", "cancelled"):
            return job
    return job


def test_api_system_and_config(api_client):
    client, _, _ = api_client
    r = client.get("/api/system/health")
    assert r.status_code == 200
    assert "cpu_pct" in r.json()
    r = client.get("/api/config")
    assert r.status_code == 200
    cfg = r.json()
    assert cfg["reference_genome"] == "GRCh38"
    assert len(cfg["grch38_chroms"]) == 24
    assert cfg["driver_kb_count"] >= 250


def test_api_harvest_builtin_fallback(api_client, monkeypatch):
    client, tmp, _ = api_client
    # детерминированный оффлайн: cBioPortal недоступен -> builtin (24 образца)
    async def _offline(self, *a, **k):
        raise _oc_mod.OncoClientError("offline (test)")
    monkeypatch.setattr(_oc_mod.OncoClient, "fetch_study_cohort", _offline)
    r = client.post("/api/datasets/harvest",
                    json={"preset": "pancancer_reference"})
    assert r.status_code == 200
    job = _wait_job(client, r.json()["job_id"])
    assert job["status"] == "completed", job.get("message")
    assert job["result"]["samples"] == 24
    r = client.get("/api/datasets")
    assert r.status_code == 200
    data = r.json()
    # [GUARD-3] sbs_weights / pathways приходят объектами, не JSON-строками
    s = data["samples"][0]
    assert isinstance(s["sbs_weights"], dict)
    assert isinstance(s["pathways"], dict)
    assert len(data["samples"]) == 24


def test_api_manual_and_analysis_pipeline(api_client, monkeypatch):
    client, tmp, _ = api_client
    # ручной ввод HGVS/CNV/fusion/маркеров
    r = client.post("/api/datasets/manual", json={
        "sample_id": "MAN-001", "cancer_type": "LUAD",
        "alterations_text": "EGFR p.L858R, EGFR p.T790M, TP53 R248Q, MSI-H",
        "tumor_purity": 0.5})
    assert r.status_code == 200
    assert r.json()["n_variants"] == 3
    r = client.post("/api/datasets/manual", json={
        "sample_id": "MAN-002", "cancer_type": "BRCA",
        "alterations_text": "ERBB2 amp, BRCA2 truncating, HRD+",
        "tumor_purity": 0.6})
    assert r.status_code == 200
    # полный пайплайн; UniProt недоступен (детерминированно) — белки пропускаются
    async def _offline_uni(self, gene, conn=None):
        return None
    from backend.external_bio_apis import EnrichmentClient as _EC
    monkeypatch.setattr(_EC, "uniprot_for_gene", _offline_uni)
    r = client.post("/api/analysis/run", json={"tmb_capture_mb": 38.0})
    assert r.status_code == 200
    job = _wait_job(client, r.json()["job_id"], timeout_s=120)
    assert job["status"] == "completed", str(job.get("logs", []))[-800:]
    assert job["result"]["samples"] >= 26
    assert job["result"]["drivers"] > 0
    assert job["result"]["therapy_calls"] > 0


def test_api_endpoints_contract(api_client):
    client, tmp, _ = api_client
    # гарантированный белок для /api/proteins/{id} (детерминированный паспорт)
    with db.get_db(tmp / "oncocore.db") as c:
        if not c.execute("SELECT COUNT(*) FROM proteins").fetchone()[0]:
            seq = "MTEYKLVVVGAGGVGKSALTIQLIQNHFVDEYDPTIEDSYRKQVVIDGETCLLDILDTAGQEEY"
            mut = seq[:12] + "C" + seq[13:]
            c.execute(
                "INSERT INTO proteins (gene, mutation_label, aa_pos, wt_aa, "
                "mut_aa, wt_seq, mut_seq, length, mw, pi, gravy, instability, "
                "charge_ph74, charge_ph65, grantham_dist, tm_count, motifs, "
                "hydrophob, mut_hydrophob, hotspot_profile, neoantigens_json, "
                "score_detail, variants_json, uniprot_acc) VALUES "
                "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("KRAS", "G12C", 12, "G", "C", seq, mut, len(seq), 21000.0, 7.2,
                 -0.7, 30.0, 1.0, 0.8, 90, 0, "[]", "[1.0,0.5]", "[1.0,0.4]",
                 "[1.0,0.6]", "[]", "{}", "[]", "P01116"))
            c.commit()
    pid = 0
    with db.get_db(tmp / "oncocore.db") as c:
        pid = c.execute("SELECT id FROM proteins LIMIT 1").fetchone()[0]

    for url in ("/api/datasets", "/api/genome/overview", "/api/drivers",
                "/api/signatures", "/api/proteins",
                "/api/onco/oncoprint", "/api/onco/pathways",
                "/api/onco/therapies", "/api/onco/comutation",
                "/api/onco/pca?basis=drivers", "/api/stats/cohort"):
        r = client.get(url)
        assert r.status_code == 200, url
        # [GUARD-3]-class check: API отвечает объектами, а не JSON-строками
        assert not isinstance(r.json(), str), url

    r = client.get(f"/api/proteins/{pid}")
    assert r.status_code == 200
    p = r.json()
    # [GUARD-3] все JSON-колонки распарсены до объектов
    assert isinstance(p["motifs"], list)
    assert isinstance(p["hydrophob"], list)
    assert isinstance(p["mut_hydrophob"], list)
    assert isinstance(p["hotspot_profile"], list)
    assert isinstance(p["score_detail"], dict)
    assert isinstance(p["neoantigens"], list)
    assert isinstance(p["variants"], list)
    assert isinstance(p["tm_segments"], list)
    assert isinstance(p["uniprot"], dict)

    sid = client.get("/api/datasets").json()["samples"][0]["sample_id"]
    r = client.get(f"/api/onco/minzdrav/{sid}")
    assert r.status_code == 200
    card = r.json()
    assert "highest_escat" in card and "ruo" in card
    assert isinstance(card["sensitivity_matches"], list)
    assert isinstance(card["resistance_alerts"], list)
    assert card["ruo"]["disclaimer"].startswith("Информационно-аналитический")

    r = client.get("/api/kb/minzdrav")
    assert r.status_code == 200
    assert r.json()["n_tumor_agnostic"] >= 7

    r = client.get("/api/export/xlsx")
    assert r.status_code == 200 and len(r.content) > 1000
    r = client.get("/api/export/html")
    assert r.status_code == 200 and b"RUO" in r.content
