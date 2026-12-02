"""SQLite persistence layer for OncoCore Workbench.

Design notes
------------
* WAL journal mode so background workers can read while the API writes.
* One connection per thread (analysis workers open read-only connections).
* Every heavy pipeline stage writes its results here, which is what makes the
  whole application resilient to tab closes / SSH tunnel drops: state lives on
  disk, not in browser memory.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

SCHEMA = """
PRAGMA journal_mode=WAL;

-- ------------------------------------------------------------------
-- Cohorts (cBioPortal studies / GDC projects / manual uploads groups)
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cohorts (
    study_id       TEXT PRIMARY KEY,
    name           TEXT,
    cancer_type    TEXT,
    oncotree_code  TEXT,
    source         TEXT,
    n_samples      INTEGER,
    imported_at    TEXT
);

-- ------------------------------------------------------------------
-- Samples: one tumour profile (mutational + clinical + computed markers)
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS samples (
    sample_id       TEXT PRIMARY KEY,
    patient_id      TEXT,
    study_id        TEXT,
    cancer_type     TEXT,
    cancer_type_ru  TEXT,
    oncotree_code   TEXT,
    icd10           TEXT,
    tissue_group    TEXT,
    source          TEXT,
    stage           TEXT,
    sex             TEXT,
    age             INTEGER,
    tumor_purity    REAL,
    ploidy          REAL,
    tmb             REAL,
    tmb_status      TEXT,
    msi_status      TEXT,
    hrd_status      TEXT,
    n_variants      INTEGER DEFAULT 0,
    n_drivers       INTEGER DEFAULT 0,
    n_cnv           INTEGER DEFAULT 0,
    n_fusions       INTEGER DEFAULT 0,
    sbs_weights_json TEXT,
    pathways_json   TEXT,
    status          TEXT DEFAULT 'ok',
    included        INTEGER DEFAULT 1,
    files           TEXT,
    error           TEXT,
    imported_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_samples_study  ON samples(study_id);
CREATE INDEX IF NOT EXISTS idx_samples_cancer ON samples(cancer_type);

-- ------------------------------------------------------------------
-- Somatic variants
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS variants (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id      TEXT NOT NULL,
    chrom          TEXT,
    pos            INTEGER,
    ref_allele     TEXT,
    alt_allele     TEXT,
    gene           TEXT,
    transcript_id  TEXT,
    hgvsp          TEXT,
    hgvsc          TEXT,
    aa_pos         INTEGER,
    wt_aa          TEXT,
    mut_aa         TEXT,
    variant_class  TEXT,
    vaf            REAL,
    depth          INTEGER,
    clonality      TEXT,
    is_driver      INTEGER DEFAULT 0,
    driver_role    TEXT,
    pathway        TEXT,
    trinuc_context TEXT,
    sbs_class      TEXT,
    grantham_dist  INTEGER,
    is_hotspot     INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_var_sample ON variants(sample_id);
CREATE INDEX IF NOT EXISTS idx_var_gene   ON variants(gene);

-- ------------------------------------------------------------------
-- Copy-number alterations
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cnv_calls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id   TEXT NOT NULL,
    chrom       TEXT,
    start       INTEGER,
    end         INTEGER,
    gene        TEXT,
    cn_state    TEXT,                 -- AMP | GAIN | LOSS | HOMDEL | NEUTRAL
    log2_ratio  REAL,
    copy_number REAL,
    is_driver   INTEGER DEFAULT 0,
    pathway     TEXT
);
CREATE INDEX IF NOT EXISTS idx_cnv_sample ON cnv_calls(sample_id);

-- ------------------------------------------------------------------
-- Structural variants / gene fusions
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fusion_calls (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id    TEXT NOT NULL,
    gene_5p      TEXT,
    chrom_5p     TEXT,
    pos_5p       INTEGER,
    gene_3p      TEXT,
    chrom_3p     TEXT,
    pos_3p       INTEGER,
    fusion_name  TEXT,
    in_frame     INTEGER DEFAULT 1,
    is_driver    INTEGER DEFAULT 0,
    pathway      TEXT
);
CREATE INDEX IF NOT EXISTS idx_fus_sample ON fusion_calls(sample_id);

-- ------------------------------------------------------------------
-- Clinical interpretation calls (КР МЗ РФ / RUSSCO / CIViC, RUO)
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS therapy_calls (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sample_id       TEXT NOT NULL,
    gene            TEXT,
    biomarker       TEXT,
    alteration_type TEXT,
    therapy_class   TEXT,
    drugs_ru        TEXT,
    effect          TEXT,             -- sensitivity | resistance | prognostic
    evidence_level  TEXT,
    escat_tier      TEXT,
    router_tier     TEXT,             -- 1 agnostic | 2 КР МЗ РФ | 3 CIViC
    kr_ref          TEXT,
    source          TEXT,
    note_ru         TEXT
);
CREATE INDEX IF NOT EXISTS idx_ther_sample ON therapy_calls(sample_id);

-- ------------------------------------------------------------------
-- Cohort-aggregated driver statistics per gene
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gene_drivers (
    gene              TEXT PRIMARY KEY,
    chrom             TEXT,
    start             INTEGER,
    end               INTEGER,
    role              TEXT,
    pathway           TEXT,
    sample_count      INTEGER,
    mutated_samples   INTEGER,
    prevalence        REAL,
    tumor_types_count INTEGER,
    tumor_types_json  TEXT,
    variant_count     INTEGER,
    cnv_amp_count     INTEGER,
    cnv_homdel_count  INTEGER,
    fusion_count      INTEGER,
    hotspot_aa        TEXT,
    hotspot_count     INTEGER,
    shannon_entropy   REAL,
    dn                REAL,
    ds                REAL,
    dnds_missense     REAL,
    dnds_truncating   REAL,
    driver_score      REAL,
    domains_json      TEXT,
    lollipop_json     TEXT
);

-- ------------------------------------------------------------------
-- Assembled WT -> Mutant protein passports
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS proteins (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    gene              TEXT NOT NULL,
    mutation_label    TEXT,
    aa_pos            INTEGER,
    wt_aa             TEXT,
    mut_aa            TEXT,
    product           TEXT,
    wt_seq            TEXT,
    mut_seq           TEXT,
    length            INTEGER,
    mw                REAL,
    delta_mw          REAL,
    pi                REAL,
    delta_pi          REAL,
    gravy             REAL,
    delta_gravy       REAL,
    instability       REAL,
    delta_instability REAL,
    aromaticity       REAL,
    extinction        REAL,
    charge_ph74       REAL,
    charge_ph65       REAL,
    delta_charge_ph74 REAL,
    delta_charge_ph65 REAL,
    grantham_dist     INTEGER,
    tm_count          INTEGER,
    tm_segments       TEXT,
    motifs            TEXT,
    aa_comp           TEXT,
    hydrophob         TEXT,
    mut_hydrophob     TEXT,
    hotspot_profile   TEXT,
    neoantigens_json  TEXT,
    variants_json     TEXT,
    isoform_mismatch  INTEGER DEFAULT 0,
    isoform_note      TEXT,
    target_score      REAL,
    score_detail      TEXT,
    uniprot_acc       TEXT,
    uniprot_json      TEXT,
    af_model_id       TEXT,
    structure_path    TEXT,
    pdb_entries       TEXT,
    civic_json        TEXT
);
CREATE INDEX IF NOT EXISTS idx_prot_gene ON proteins(gene);

-- ------------------------------------------------------------------
-- System tables (stable since the first build: jobs / logs / snapshots / cache)
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    type          TEXT,                -- harvest | analysis | enrich
    label         TEXT,
    params        TEXT,                -- JSON
    status        TEXT DEFAULT 'queued', -- queued|running|completed|failed|cancelled|paused
    stage         TEXT,
    progress      REAL DEFAULT 0,
    message       TEXT,
    created_at    TEXT,
    started_at    TEXT,
    finished_at   TEXT,
    result        TEXT                 -- JSON
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

CREATE TABLE IF NOT EXISTS job_logs (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id  INTEGER NOT NULL,
    ts      TEXT,
    level   TEXT,
    message TEXT
);
CREATE INDEX IF NOT EXISTS idx_joblogs_job ON job_logs(job_id);

CREATE TABLE IF NOT EXISTS analysis_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT,
    params      TEXT,
    status      TEXT,
    n_samples   INTEGER,
    summary     TEXT
);

CREATE TABLE IF NOT EXISTS stats_snapshots (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id  INTEGER,
    kind    TEXT,
    payload TEXT
);
CREATE INDEX IF NOT EXISTS idx_snap_run ON stats_snapshots(run_id);

CREATE TABLE IF NOT EXISTS api_cache (
    url       TEXT PRIMARY KEY,
    body      TEXT,
    kind      TEXT,
    cached_at TEXT
);

CREATE TABLE IF NOT EXISTS app_settings (
    k TEXT PRIMARY KEY,
    v TEXT
);

-- ------------------------------------------------------------------
-- RADAR «Изварино Фарма» (кейс: перспективные молекулы US/JP/CN → РФ)
-- Аддитивный домен: существующие таблицы oncocore не затрагиваются.
-- ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS radar_snapshots (
    snapshot_id      TEXT PRIMARY KEY,
    label            TEXT,
    period_start     TEXT,
    period_end       TEXT,
    fetched_at       TEXT,
    countries_json   TEXT,
    source_health_json TEXT,
    stats_json       TEXT,
    duration_sec     REAL,
    estimated_cost_usd REAL,
    manual_fixes_count INTEGER DEFAULT 0,
    file_path        TEXT
);

CREATE TABLE IF NOT EXISTS radar_molecules (
    molecule_id      TEXT PRIMARY KEY,
    canonical_name   TEXT,
    inn              TEXT,
    aliases_json     TEXT,
    modality         TEXT,
    target_gene      TEXT,
    mechanism_ru     TEXT,
    therapeutic_area TEXT,
    indication_ru    TEXT,
    icd10            TEXT,
    biomarker_req    TEXT,
    originator       TEXT,
    current_max_phase TEXT,
    has_negative_signal INTEGER DEFAULT 0,
    priority_score   REAL,
    priority_tier    TEXT,
    recommended_action TEXT,
    status_ru        TEXT,
    updated_at       TEXT
);

CREATE TABLE IF NOT EXISTS radar_events (
    event_id         TEXT PRIMARY KEY,
    snapshot_id      TEXT,
    molecule_id      TEXT,
    country          TEXT,
    registry         TEXT,
    registry_id      TEXT,
    linked_registry_ids_json TEXT,
    phase            TEXT,
    event_category   TEXT,
    event_type       TEXT,
    is_negative      INTEGER DEFAULT 0,
    title_ru         TEXT,
    summary_ru       TEXT,
    indication_raw   TEXT,
    cohort_criteria_json TEXT,
    n_patients       INTEGER,
    endpoints_json   TEXT,
    efficacy_json    TEXT,
    safety_json      TEXT,
    event_date       TEXT,
    publication_date TEXT,
    fetched_at       TEXT,
    source_url       TEXT,
    dedup_cluster_id TEXT,
    is_duplicate     INTEGER DEFAULT 0,
    duplicate_reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_radar_events_snapshot ON radar_events(snapshot_id);
CREATE INDEX IF NOT EXISTS idx_radar_events_mol ON radar_events(molecule_id);

CREATE TABLE IF NOT EXISTS radar_dossiers (
    molecule_id      TEXT PRIMARY KEY,
    snapshot_id      TEXT,
    cohort_block_json TEXT,
    regimen_ru_block_json TEXT,
    clinical_block_json TEXT,
    comparability_json TEXT,
    market_assumptions_json TEXT,
    market_result_json TEXT,
    hypothesis_block_json TEXT,
    patents_json     TEXT,
    data_gaps_json   TEXT,
    conflicts_json   TEXT,
    score_breakdown_json TEXT,
    updated_at       TEXT
);

CREATE TABLE IF NOT EXISTS radar_patents (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    molecule_id      TEXT,
    jurisdiction     TEXT,
    patent_number    TEXT,
    patent_type      TEXT,
    holder           TEXT,
    filing_date      TEXT,
    expiry_date      TEXT,
    status           TEXT,
    fto_risk         TEXT,
    source_name      TEXT,
    source_url       TEXT,
    checked_at       TEXT
);

CREATE TABLE IF NOT EXISTS radar_ru_alternatives (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    indication_key   TEXT,
    molecule_id      TEXT,
    inn_ru           TEXT,
    trade_names_ru   TEXT,
    grls_status      TEXT,
    grls_reg_number  TEXT,
    kr_mz_line       TEXT,
    kr_mz_ref        TEXT,
    is_znvlp         INTEGER DEFAULT 0,
    monthly_cost_rub REAL,
    course_cost_rub  REAL,
    funding_source   TEXT,
    source_name      TEXT,
    source_url       TEXT,
    source_date      TEXT
);

CREATE TABLE IF NOT EXISTS radar_market_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    molecule_id      TEXT,
    created_at       TEXT,
    assumptions_json TEXT,
    result_json      TEXT,
    recommended_action TEXT,
    decision_change_note TEXT
);
"""

_local = threading.local()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path, readonly: bool = False) -> sqlite3.Connection:
    """Open a connection with the pragmas the app relies on."""
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    else:
        conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Safe in-place schema migration for databases created by older builds.
    Adds new columns idempotently via PRAGMA table_info inspection."""
    def add_column(table: str, column: str, decl: str) -> None:
        cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    # Forward-compat hooks: new computed columns land here as the platform
    # evolves; existing harvest data (samples/variants) is never discarded.
    if conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='samples'"
    ).fetchone():
        add_column("samples", "ploidy", "REAL")
        add_column("samples", "tissue_group", "TEXT")

    # RADAR (кейс Изварино Фарма): forward-hooks для будущих колонок срезов.
    if conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='radar_events'"
    ).fetchone():
        add_column("radar_events", "cohort_overlap_warning", "INTEGER DEFAULT 0")
        add_column("radar_events", "sponsor", "TEXT")


@contextmanager
def get_db(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Thread-cached write connection for the server process."""
    conn = getattr(_local, "conn", None)
    cached_path = getattr(_local, "path", None)
    if conn is None or cached_path != str(db_path):
        if conn is not None:
            conn.close()
        conn = init_db(db_path)
        _local.conn = conn
        _local.path = str(db_path)
    yield conn


# ---------------------------------------------------------------------------
# Small generic helpers used across modules
# ---------------------------------------------------------------------------
def row_to_dict(row: sqlite3.Row) -> dict:
    return {k: row[k] for k in row.keys()}


def rows_to_dicts(rows: Iterable[sqlite3.Row]) -> list[dict]:
    return [row_to_dict(r) for r in rows]


def upsert_sample(conn: sqlite3.Connection, record: dict) -> None:
    cols = sorted(record.keys())
    placeholders = ",".join("?" for _ in cols)
    updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != "sample_id")
    conn.execute(
        f"INSERT INTO samples ({','.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT(sample_id) DO UPDATE SET {updates}",
        [record[c] for c in cols],
    )
    conn.commit()


def upsert_cohort(conn: sqlite3.Connection, record: dict) -> None:
    cols = sorted(record.keys())
    placeholders = ",".join("?" for _ in cols)
    updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != "study_id")
    conn.execute(
        f"INSERT INTO cohorts ({','.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT(study_id) DO UPDATE SET {updates}",
        [record[c] for c in cols],
    )
    conn.commit()


def log_job(conn: sqlite3.Connection, job_id: int, level: str, message: str) -> None:
    conn.execute(
        "INSERT INTO job_logs (job_id, ts, level, message) VALUES (?,?,?,?)",
        (job_id, _now(), level, message[:2000]),
    )
    conn.commit()


def create_job(conn: sqlite3.Connection, jtype: str, label: str, params: dict) -> int:
    cur = conn.execute(
        "INSERT INTO jobs (type, label, params, status, created_at) VALUES (?,?,?,?,?)",
        (jtype, label, json.dumps(params, default=str), "queued", _now()),
    )
    conn.commit()
    return cur.lastrowid


def update_job(
    conn: sqlite3.Connection,
    job_id: int,
    *,
    status: Optional[str] = None,
    stage: Optional[str] = None,
    progress: Optional[float] = None,
    message: Optional[str] = None,
    result: Optional[Any] = None,
) -> None:
    sets, args = [], []
    if status is not None:
        sets.append("status=?"); args.append(status)
        if status == "running":
            sets.append("started_at=?"); args.append(_now())
        if status in {"completed", "failed", "cancelled"}:
            sets.append("finished_at=?"); args.append(_now())
    if stage is not None:
        sets.append("stage=?"); args.append(stage)
    if progress is not None:
        sets.append("progress=?"); args.append(max(0.0, min(100.0, float(progress))))
    if message is not None:
        sets.append("message=?"); args.append(message[:2000])
    if result is not None:
        sets.append("result=?"); args.append(json.dumps(result, default=str))
    if not sets:
        return
    args.append(job_id)
    conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", args)
    conn.commit()


def clear_analysis_tables(conn: sqlite3.Connection) -> None:
    """Drop previous analysis products before a fresh run.

    Imported data (samples / variants / cnv_calls / fusion_calls) is NEVER
    deleted here — only recomputed columns are reset so a re-run with new
    parameters starts from a clean analytical state.
    """
    for table in ("therapy_calls", "gene_drivers", "proteins", "stats_snapshots"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute(
        "UPDATE samples SET tmb=NULL, tmb_status=NULL, msi_status=NULL, "
        "hrd_status=NULL, n_drivers=0, sbs_weights_json=NULL, pathways_json=NULL")
    conn.execute(
        "UPDATE variants SET is_driver=0, clonality=NULL, grantham_dist=NULL, "
        "is_hotspot=0")
    conn.commit()


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO app_settings (k, v) VALUES (?,?) "
                 "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, value))
    conn.commit()


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT v FROM app_settings WHERE k=?", (key,)).fetchone()
    return row["v"] if row else default
