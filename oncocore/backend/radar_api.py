"""REST-маршруты радара «Изварино Фарма» [Фаза 5] — /api/radar/*.

Не ломает ни один существующий маршрут oncocore. При старте приложения, если
radar_snapshots пуста, автоматически загружаются оба встроенных среза
(radar_snapshot_t1/t2.json) и строится выпуск/досье — сразу после ./start.sh
открывается готовый к демонстрации стенд.

[GUARD-2]: все JSON-колонки SQLite парсятся через json.loads перед отдачей.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from . import database as db
from . import radar_scoring as rs
from . import rf_market_model as fm
from . import radar_harvester as rh
from . import dossier_engine as de
from . import exporter as ex

_SNAPSHOTS_DIR = Path(__file__).resolve().parent / "assets" / "snapshots"
SNAPSHOT_ASSETS = {
    "radar-t1-2025q4": _SNAPSHOTS_DIR / "radar_snapshot_t1.json",
    "radar-t2-2026q1": _SNAPSHOTS_DIR / "radar_snapshot_t2.json",
}


def jsonl(text: Any, default: Any) -> Any:
    """[GUARD-2] JSON TEXT-колонка -> объект; не строка."""
    if text in (None, "", "[]", "{}"):
        return default
    if isinstance(text, (list, dict)):
        return text
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


# ---------------------------------------------------------------------------
# Автозагрузка срезов при старте
# ---------------------------------------------------------------------------
def seed_radar_if_empty(db_path: Path, log=None) -> None:
    """Если radar_snapshots пуста — загрузить оба встроенных среза в БД."""
    with db.get_db(db_path) as c:
        n = c.execute("SELECT COUNT(*) FROM radar_snapshots").fetchone()[0]
        if n > 0:
            return
    for snap_id, asset in SNAPSHOT_ASSETS.items():
        if not asset.exists():
            continue
        snap = json.loads(asset.read_text(encoding="utf-8"))
        _store_snapshot(db_path, snap, str(asset))
        if log:
            log(f"radar: загружен срез {snap_id} "
                f"({snap['stats']['events_total']} событий)")


def _store_snapshot(db_path: Path, snap: dict, file_path: str) -> None:
    """Записать срез (molecules/events/enrich-метаданные) в SQLite."""
    with db.get_db(db_path) as c:
        c.execute(
            "INSERT INTO radar_snapshots (snapshot_id, label, period_start, "
            "period_end, fetched_at, countries_json, source_health_json, "
            "stats_json, duration_sec, estimated_cost_usd, manual_fixes_count, "
            "file_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(snapshot_id) DO UPDATE SET label=excluded.label",
            (snap["snapshot_id"], snap["label"], snap["period_start"],
             snap["period_end"], snap["fetched_at"],
             json.dumps(snap["countries"]), json.dumps(snap["source_health"]),
             json.dumps(snap["stats"]), snap.get("duration_sec", 0),
             snap.get("estimated_cost_usd", 0), snap.get("manual_fixes_count", 0),
             file_path))
        # seed proteins для мишеней (чтобы "Открыть в 3D" работал сразу);
        # не требует CANCER_DRIVERS — сеем для любых генов-мишеней
        from . import onco_knowledge as _mk
        for m in snap["molecules"]:
            for gene in (m.get("target_gene") or "").split(";"):
                gene = gene.strip().upper()
                if not gene:
                    continue
                exists = c.execute("SELECT id FROM proteins WHERE gene=? LIMIT 1",
                                   (gene,)).fetchone()
                if exists:
                    continue
                kb = _mk.CANCER_DRIVERS.get(gene, {})
                seq_len = kb.get("length_aa", 400)
                c.execute(
                    "INSERT INTO proteins (gene, uniprot_acc, length, mw, pi, gravy, "
                    "tm_count, motifs, hydrophob, hotspot_profile, neoantigens_json, "
                    "variants_json, score_detail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (gene, kb.get("uniprot_acc", ""), seq_len, seq_len * 110.0, 7.0,
                     -0.4, 0, "[]", "[]", "[]", "[]", "[]", "{}"))

        for m in snap["molecules"]:
            c.execute(
                "INSERT INTO radar_molecules (molecule_id, canonical_name, inn, "
                "aliases_json, modality, target_gene, mechanism_ru, "
                "therapeutic_area, indication_ru, icd10, biomarker_req, "
                "originator, current_max_phase, has_negative_signal, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(molecule_id) DO UPDATE SET "
                "current_max_phase=excluded.current_max_phase, "
                "has_negative_signal=excluded.has_negative_signal, "
                "updated_at=excluded.updated_at",
                (m["molecule_id"], m.get("canonical_name"), m.get("inn"),
                 json.dumps(m.get("aliases", [])), m.get("modality"),
                 m.get("target_gene"), m.get("mechanism_ru"),
                 m.get("therapeutic_area"), m.get("indication_ru"),
                 m.get("icd10"), m.get("biomarker_req"), m.get("originator"),
                 m.get("current_max_phase"),
                 1 if m.get("has_negative_signal") else 0,
                 snap.get("fetched_at")))
        for e in snap["events"]:
            c.execute(
                "INSERT INTO radar_events (event_id, snapshot_id, molecule_id, "
                "country, registry, registry_id, linked_registry_ids_json, "
                "phase, event_category, event_type, is_negative, title_ru, "
                "summary_ru, indication_raw, cohort_criteria_json, n_patients, "
                "endpoints_json, efficacy_json, safety_json, event_date, "
                "publication_date, fetched_at, source_url, dedup_cluster_id, "
                "is_duplicate, duplicate_reason) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(event_id) DO UPDATE SET is_negative=excluded.is_negative",
                (e["event_id"], snap["snapshot_id"], e["molecule_id"],
                 e["country"], e["registry"], e["registry_id"],
                 json.dumps(e.get("linked_registry_ids", [])), e["phase"],
                 e["event_category"], e["event_type"],
                 1 if e.get("is_negative") else 0, e["title_ru"], e["summary_ru"],
                 e.get("indication_raw"),
                 json.dumps(e.get("cohort_criteria", {})),
                 (e.get("cohort_criteria") or {}).get("n_patients"),
                 json.dumps(e.get("endpoints", [])),
                 json.dumps(e.get("efficacy", {})),
                 json.dumps(e.get("safety", {})),
                 e["event_date"], e["publication_date"], e["fetched_at"],
                 e["source_url"], e["dedup_cluster_id"],
                 1 if e.get("is_duplicate") else 0,
                 e.get("duplicate_reason")))
        # скоринг уже в снапшоте — обновляем priority_score из данных молекул
        for mol in snap["molecules"]:
            c.execute(
                "UPDATE radar_molecules SET priority_score=?, priority_tier=?, "
                "recommended_action=?, status_ru=? WHERE molecule_id=?",
                (mol.get("priority_score"), mol.get("priority_tier"),
                 mol.get("recommended_action"), mol.get("priority_tier"),
                 mol["molecule_id"]))

        # досье: собираем на лету через dossier_engine
        prev_snap = None
        for mol in snap["molecules"]:
            dossier = de.build_dossier(mol, snap, prev_snap,
                                       minzdrav_card=None,
                                       oncocore_validation={"has_structure": True,
                                                            "prevalence_known": True})
            c.execute(
                "INSERT INTO radar_dossiers (molecule_id, snapshot_id, "
                "cohort_block_json, regimen_ru_block_json, clinical_block_json, "
                "comparability_json, market_assumptions_json, market_result_json, "
                "hypothesis_block_json, patents_json, data_gaps_json, "
                "conflicts_json, score_breakdown_json, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(molecule_id) DO UPDATE SET updated_at=excluded.updated_at",
                (mol["molecule_id"], snap["snapshot_id"],
                 json.dumps(dossier["block1_cohort"], ensure_ascii=False),
                 json.dumps(dossier["block2_regimen_ru"], ensure_ascii=False),
                 json.dumps(dossier["block3_clinical"], ensure_ascii=False),
                 json.dumps(dossier["block3_clinical"]["comparability"], ensure_ascii=False),
                 json.dumps(dossier["block4_market"]["assumptions"]),
                 json.dumps(dossier["block4_market"]["base_totals"]),
                 json.dumps(dossier["block5_hypothesis"], ensure_ascii=False),
                 json.dumps(dossier["block5_hypothesis"]["patents"], ensure_ascii=False),
                 json.dumps(dossier["data_gaps"], ensure_ascii=False),
                 json.dumps(dossier["conflicts"], ensure_ascii=False),
                 json.dumps(dossier["score"], ensure_ascii=False),
                 snap.get("fetched_at")))
        c.commit()


def load_snapshots_from_assets() -> dict:
    """Загрузить оба встроенных среза как dict {t1, t2, diff} (без БД)."""
    t1 = json.loads(SNAPSHOT_ASSETS["radar-t1-2025q4"].read_text(encoding="utf-8"))
    t2 = json.loads(SNAPSHOT_ASSETS["radar-t2-2026q1"].read_text(encoding="utf-8"))
    return {"t1": t1, "t2": t2, "diff": de.compute_snapshot_diff(t1, t2)}


# ---------------------------------------------------------------------------
def register_radar_routes(app: APIRouter, db_path: Path) -> None:
    """Зарегистрировать /api/radar/* маршруты (Фаза 5)."""

    @app.get("/snapshots")
    async def radar_snapshots(request: Request):
        from .api_server import check_auth
        check_auth(request)
        with db.get_db(db_path) as c:
            rows = db.rows_to_dicts(c.execute(
                "SELECT snapshot_id, label, period_start, period_end, fetched_at, "
                "stats_json, file_path FROM radar_snapshots "
                "ORDER BY period_start").fetchall())
        for r in rows:
            r["stats"] = jsonl(r.pop("stats_json"), {})
        return {"snapshots": rows,
                "active": rows[-1]["snapshot_id"] if rows else None}

    @app.get("/issue")
    async def radar_issue(request: Request, snapshot_id: str = "",
                          country: str = "", phase: str = "",
                          modality: str = "", only_negative: bool = False):
        from .api_server import check_auth
        check_auth(request)
        snaps = load_snapshots_from_assets()
        snap = snaps["t2"] if (not snapshot_id or "t2" in snapshot_id) else snaps["t1"]
        events = snap["events"]
        if country:
            events = [e for e in events if e["country"] == country.upper()]
        if phase:
            events = [e for e in events if e["phase"] == phase]
        if only_negative:
            events = [e for e in events if e.get("is_negative")]
        molecules = snap["molecules"]
        if modality:
            molecules = [m for m in molecules if m["modality"] == modality]
        with db.get_db(db_path) as c:
            scored = {r["molecule_id"]: dict(r) for r in c.execute(
                "SELECT molecule_id, priority_score, priority_tier, "
                "recommended_action FROM radar_molecules")}
        ACTION_RU = {"own_rd": "Собственная разработка", "licensing": "Лицензирование",
                     "manufacturing": "Производство", "watch": "Наблюдать",
                     "deprioritize": "Снизить приоритет"}
        candidates = [{**m, **{
            "priority_score": (scored.get(m["molecule_id"]) or {}).get("priority_score"),
            "priority_tier": (scored.get(m["molecule_id"]) or {}).get("priority_tier"),
            "recommended_action": (scored.get(m["molecule_id"]) or {}).get("recommended_action"),
            "recommended_action_ru": ACTION_RU.get(
                (scored.get(m["molecule_id"]) or {}).get("recommended_action", ""),
                (scored.get(m["molecule_id"]) or {}).get("recommended_action")),
        }} for m in molecules]
        return {
            "snapshot_id": snap["snapshot_id"], "label": snap["label"],
            "candidates": candidates, "events": events,
            "source_health": snap["source_health"],
            "dedup_stats": unique_stats(events),
            "conflicts": snap["conflicts"], "data_gaps": snap["data_gaps"],
        }

    @app.get("/diff")
    async def radar_diff(request: Request, from_id: str = "", to_id: str = ""):
        from .api_server import check_auth
        check_auth(request)
        snaps = load_snapshots_from_assets()
        return de.compute_snapshot_diff(snaps["t1"], snaps["t2"])

    @app.get("/dossier/{molecule_id}")
    async def radar_dossier(molecule_id: str, request: Request):
        from .api_server import check_auth
        check_auth(request)
        with db.get_db(db_path) as c:
            row = c.execute("SELECT * FROM radar_dossiers WHERE molecule_id=?",
                            (molecule_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"досье {molecule_id} не найдено")
        d = db.row_to_dict(row)
        # [GUARD-2] все JSON-колонки распарсены
        for col, default in (
                ("cohort_block_json", {}), ("regimen_ru_block_json", {}),
                ("clinical_block_json", {}), ("comparability_json", {}),
                ("market_assumptions_json", {}), ("market_result_json", {}),
                ("hypothesis_block_json", {}), ("patents_json", []),
                ("data_gaps_json", []), ("conflicts_json", []),
                ("score_breakdown_json", {})):
            d[col.replace("_json", "")] = jsonl(d.pop(col, None), default)
        # protein_id в oncocore, если мишень есть
        gene = (d.get("hypothesis_block") or {}).get("oncocore_link", {}).get("target_gene", "")
        protein_id = None
        with db.get_db(db_path) as c:
            prow = c.execute("SELECT id FROM proteins WHERE gene=? LIMIT 1",
                             (gene or "",)).fetchone()
            if prow:
                protein_id = prow["id"]
        d["protein_id"] = protein_id
        return d

    @app.post("/market/recalculate")
    async def radar_recalculate(request: Request):
        from .api_server import check_auth
        check_auth(request)
        body = await request.json()
        molecule_id = body.get("molecule_id", "mol-ivonescimab")
        with db.get_db(db_path) as c:
            row = c.execute("SELECT market_assumptions_json, market_result_json "
                            "FROM radar_dossiers WHERE molecule_id=?",
                            (molecule_id,)).fetchone()
            prev_note = c.execute(
                "SELECT result_json FROM radar_market_runs WHERE molecule_id=? "
                "ORDER BY id DESC LIMIT 1", (molecule_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"досье {molecule_id} не найдено")
        assumptions = dict(jsonl(row["market_assumptions_json"], {}))
        prev_revenue = None
        prev_action = None
        if prev_note:
            prev = jsonl(prev_note["result_json"], {})
            prev_revenue = prev.get("totals", {}).get("revenue_rub_year")
            prev_action = prev.get("recommended_action")
        # применяем overrides из запроса
        for key in ("net_price_rub", "prescription_share", "access_rate",
                    "treatment_duration_months", "eligible_patients_year",
                    "launch_year", "company_investment_rub_mln"):
            if key in body:
                assumptions[key] = body[key]
        a = fm.MarketAssumptions(**assumptions)
        scenarios = fm.three_scenarios(a)
        base = scenarios["base"]
        hyp = fm.evaluate_product_hypothesis(
            market_result=base,
            ip_status={},
            modality=body.get("modality", "small_molecule"),
            clinical_score=body.get("clinical_score", 50.0),
            has_negative_signal=bool(body.get("has_negative_signal")),
            launch_year=a.launch_year,
            prev_recommendation=prev_action,
            prev_revenue=prev_revenue,
            company_investment_rub_mln=a.company_investment_rub_mln)
        result = {
            "molecule_id": molecule_id,
            "scenarios": scenarios,
            "recommended_action": hyp["recommended_action"],
            "recommended_action_ru": hyp["recommended_action_ru"],
            "decision_change_explanation": hyp["decision_change_explanation"],
            "base_totals": base["totals"],
        }
        with db.get_db(db_path) as c:
            c.execute(
                "INSERT INTO radar_market_runs (molecule_id, created_at, "
                "assumptions_json, result_json, recommended_action, "
                "decision_change_note) VALUES (?, datetime('now'), ?,?,?,?)",
                (molecule_id, json.dumps(a.to_dict()),
                 json.dumps(result, ensure_ascii=False),
                 hyp["recommended_action"],
                 hyp["decision_change_explanation"]))
            c.commit()
        return result

    @app.get("/dedup")
    async def radar_dedup(request: Request):
        from .api_server import check_auth
        check_auth(request)
        with db.get_db(db_path) as c:
            rows = db.rows_to_dicts(c.execute(
                "SELECT molecule_id, registry, registry_id, country, phase, "
                "dedup_cluster_id, is_duplicate, duplicate_reason, "
                "n_patients FROM radar_events WHERE is_duplicate=1").fetchall())
            all_rows = db.rows_to_dicts(c.execute(
                "SELECT COUNT(*) AS n, snapshot_id FROM radar_events "
                "GROUP BY snapshot_id").fetchall())
        return {"duplicates": [jsonl(json.dumps(r), r) for r in rows],
                "snapshots": all_rows}

    @app.get("/patents")
    async def radar_patents(request: Request, molecule_id: str = ""):
        from .api_server import check_auth
        check_auth(request)
        with db.get_db(db_path) as c:
            if molecule_id:
                rows = db.rows_to_dicts(c.execute(
                    "SELECT * FROM radar_patents WHERE molecule_id=?",
                    (molecule_id,)).fetchall())
            else:
                rows = db.rows_to_dicts(c.execute(
                    "SELECT * FROM radar_patents").fetchall())
        return {"patents": rows}

    @app.get("/quality")
    async def radar_quality(request: Request, snapshot_id: str = "radar-t2-2026q1"):
        from .api_server import check_auth
        check_auth(request)
        snaps = load_snapshots_from_assets()
        snap = snaps["t2"] if "t2" in snapshot_id else snaps["t1"]
        return de.generate_quality_report(snap)

    @app.get("/export/{kind}")
    async def radar_export(kind: str, request: Request,
                           molecule_id: str = "mol-saruparib"):
        from .api_server import check_auth, app_state
        settings = app_state["settings"]
        check_auth(request)
        out_dir = settings.export_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        snaps = load_snapshots_from_assets()
        if kind.startswith("market_model:"):
            mid = kind.split(":", 1)[1]
            with db.get_db(db_path) as c:
                row = c.execute("SELECT * FROM radar_dossiers WHERE molecule_id=?",
                                (mid,)).fetchone()
            if row is None:
                raise HTTPException(404, f"досье {mid} не найдено")
            d = db.row_to_dict(row)
            # [GUARD-2] JSON-колонки -> объекты; реконструкция вложенного формата
            parsed = {}
            for col in ("cohort_block_json", "regimen_ru_block_json",
                        "clinical_block_json", "comparability_json",
                        "market_assumptions_json", "market_result_json",
                        "hypothesis_block_json", "patents_json",
                        "data_gaps_json", "conflicts_json",
                        "score_breakdown_json"):
                parsed[col] = jsonl(d.pop(col, None), [])
                parsed[col] = jsonl(parsed[col] if isinstance(parsed[col], str) else json.dumps(parsed[col], ensure_ascii=False), [])
            nested = {
                "molecule_id": d.get("molecule_id"),
                "block1_cohort": parsed["cohort_block_json"] or {},
                "block2_regimen_ru": {"alternatives_ru": (parsed.get("regimen_ru_block_json") or {}).get("alternatives_ru") or []},
                "block3_clinical": {},
                "block4_market": {
                    "assumptions": parsed["market_assumptions_json"] or {},
                    "base_totals": parsed["market_result_json"] or {},
                    "assumptions_meta": {},
                },
                "block5_hypothesis": {"patents": parsed["patents_json"] or []},
                "data_gaps": parsed["data_gaps_json"] or [],
                "conflicts": parsed["conflicts_json"] or [],
            }
            path = ex.export_radar_market_model_xlsx(
                nested, out_dir / f"radar_market_model_{mid}.xlsx")
            return FileResponse(path, filename=path.name,
                                media_type="application/vnd.openxmlformats-"
                                           "officedocument.spreadsheetml.sheet")
        if kind == "issue_html":
            path = ex.export_radar_issue_html(
                {"t1": snaps["t1"], "t2": snaps["t2"], "diff": snaps["diff"]},
                out_dir / "radar_issue.html")
            return FileResponse(path, filename="radar_issue.html",
                                media_type="text/html")
        if kind == "snapshot_t1":
            path = SNAPSHOT_ASSETS["radar-t1-2025q4"]
            return FileResponse(path, filename="radar_snapshot_t1.json",
                                media_type="application/json")
        if kind == "snapshot_t2":
            path = SNAPSHOT_ASSETS["radar-t2-2026q1"]
            return FileResponse(path, filename="radar_snapshot_t2.json",
                                media_type="application/json")
        if kind == "diff_json":
            path = out_dir / "radar_snapshot_diff.json"
            path.write_text(json.dumps(snaps["diff"], ensure_ascii=False,
                                       indent=2), encoding="utf-8")
            return FileResponse(path, filename="radar_snapshot_diff.json",
                                media_type="application/json")
        raise HTTPException(404, f"unknown radar export kind {kind}")


def unique_stats(events: list[dict]) -> dict:
    from .entity_resolver import unique_trial_stats as _uts
    return _uts(events)
