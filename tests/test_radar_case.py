"""Тест-кейс «Изварино Фарма» (Фаза 7): 10+ проверок на живом пайплайне.

1. Тройные даты и источники + валидация схемы
2. Покрытие 3 стран + фазы I/II/регистрация (включая совмещённые)
3. Entity Resolution и анти-дубли
4. Негативный сигнал: детерминированное снижение приоритета
5. Учебный пример модели РФ: 1000 → 720 уп. → 28,8 млн ₽
6. Помесячная динамика + 3 сценария (low < base < high)
7. Пересчёт на защите: изменение цены → объяснение
8. Живые формулы Excel [GUARD-1]
9. 5-блочное досье + пробелы/конфликты + [GUARD-2]
10. API smoke: все /api/radar/* маршруты HTTP 200
"""
import json
import sys
import tempfile
import shutil
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend import dossier_engine as de  # noqa: E402
from backend import radar_scoring as rs  # noqa: E402
from backend import rf_market_model as fm  # noqa: E402
from backend.entity_resolver import (  # noqa: E402
    EntityResolver, deduplicate_events, unique_trial_stats)

from backend.api_server import create_app  # noqa: E402
from backend.config import Settings  # noqa: E402


@pytest.fixture(scope="module")
def snapshots():
    t1 = json.loads(
        (PROJECT_ROOT / "backend/assets/snapshots/radar_snapshot_t1.json")
        .read_text(encoding="utf-8"))
    t2 = json.loads(
        (PROJECT_ROOT / "backend/assets/snapshots/radar_snapshot_t2.json")
        .read_text(encoding="utf-8"))
    return t1, t2


@pytest.fixture(scope="module")
def schema():
    from jsonschema import Draft202012Validator
    return Draft202012Validator(
        json.loads((PROJECT_ROOT / "schemas/radar-snapshot-v1.schema.json")
                   .read_text(encoding="utf-8")))


# --- Тест 1: тройные даты + схема -------------------------------------------
def test_1_triple_dates_and_schema(snapshots, schema):
    t1, t2 = snapshots
    for snap in (t1, t2):
        errs = list(schema.iter_errors(snap))
        assert not errs, errs[:3]
        for e in snap["events"]:
            assert e["event_date"], "event_date пуст"
            assert e["publication_date"], "publication_date пуст"
            assert e["fetched_at"], "fetched_at пуст"
            assert e["source_url"], "source_url пуст"
            assert e["event_date"] != e["publication_date"] or e["fetched_at"] != e["event_date"], \
                "даты схлопнуты — AUDIT-1"


# --- Тест 2: покрытие 3 стран + фазы ----------------------------------------
def test_2_three_countries_and_phases(snapshots):
    t1, t2 = snapshots
    for snap in (t1, t2):
        countries = {e["country"] for e in snap["events"]}
        assert {"US", "JP", "CN"} <= countries, f"нет стран: {countries}"
    # фазы: T1 обязан иметь ранние фазы; T2 — поздние (эволюция рана)
    p1 = {e["phase"] for e in t1["events"]}
    assert "Phase I" in p1 or "Phase I/II" in p1, "нет фазы I в T1"
    p2 = {e["phase"] for e in t2["events"]}
    assert "Phase II/III" in p2 or "Phase III" in p2 or "Approved" in p2, \
        "нет поздних фаз в T2"


# --- Тест 3: Entity Resolution + анти-дубли ---------------------------------
def test_3_entity_resolution_and_dedup(snapshots):
    t1, _ = snapshots
    resolver = EntityResolver(t1["molecules"])
    # склейка: код США + японическое название + китайский код → один molecule_id
    ids = {resolver.resolve(a) for a in ("AZD5305", "サルパリブ", "CTR2025-01871",
                                         "NCT06112345")}
    assert ids == {"mol-saruparib"}, ids
    # дедупликация
    saru = [e for e in t1["events"] if e["molecule_id"] == "mol-saruparib"]
    st = unique_trial_stats(saru)
    assert st["events_duplicate"] == 1
    n_all = sum(e["cohort_criteria"]["n_patients"] for e in saru)
    n_uniq = sum(e["cohort_criteria"]["n_patients"] for e in saru
                 if not e["is_duplicate"])
    assert n_uniq < n_all, "дубли пациентов раздули счётчик!"
    dup = next(e for e in saru if e["is_duplicate"])
    assert dup["dedup_cluster_id"] == "dedup-saruparib-ph12"
    assert "NCT06112345" in (dup.get("duplicate_reason") or "")


# --- Тест 4: негативный сигнал ----------------------------------------------
def test_4_negative_signal_reduces_priority(snapshots):
    t1, t2 = snapshots
    m1 = next(m for m in t1["molecules"] if m["molecule_id"] == "mol-tiragolumab")
    m2 = next(m for m in t2["molecules"] if m["molecule_id"] == "mol-tiragolumab")
    e1 = [e for e in t1["events"] if e["molecule_id"] == "mol-tiragolumab"]
    e2 = [e for e in t2["events"] if e["molecule_id"] == "mol-tiragolumab"]
    s1 = rs.score_candidate(m1, e1)
    s2 = rs.score_candidate(m2, e2, prev_score=s1["total_score"])
    assert s2["total_score"] < s1["total_score"], "негатив не снизил приоритет"
    assert s2["priority_tier"] == "Снизить приоритет"
    neg_events = [e for e in e2 if e.get("is_negative")]
    assert neg_events, "нет негативного события в T2"
    assert neg_events[0]["event_type"].lower().startswith("terminat")


# --- Тест 5: учебный пример модели РФ ---------------------------------------
def test_5_textbook_example():
    a = fm.MarketAssumptions(
        eligible_patients_year=1000, access_rate=0.60, prescription_share=0.20,
        treatment_duration_months=6.0, packs_per_month=1.0, net_price_rub=40_000.0,
        mode="steady_state")
    res = fm.monthly_model(a)
    totals = res["totals"]
    assert totals["new_patients_year"] == 120.0
    assert totals["packs_year"] == 720.0
    assert totals["revenue_rub_year"] == 28_800_000.0


# --- Тест 6: помесячная динамика + 3 сценария -------------------------------
def test_6_monthly_and_scenarios():
    a = fm.MarketAssumptions(
        eligible_patients_year=1000, access_rate=0.60, prescription_share=0.20,
        treatment_duration_months=6.0, packs_per_month=1.0, net_price_rub=40_000.0)
    sc = fm.three_scenarios(a)
    assert len(sc["base"]["new_patients"]) == 12
    assert len(sc["base"]["continuing_patients"]) == 12
    assert len(sc["base"]["revenue_rub"]) == 12
    lo = sc["low"]["totals"]["revenue_rub_year"]
    base = sc["base"]["totals"]["revenue_rub_year"]
    hi = sc["high"]["totals"]["revenue_rub_year"]
    assert lo < base < hi, f"low({lo}) < base({base}) < high({hi}) нарушено"


# --- Тест 7: пересчёт на защите ---------------------------------------------
@pytest.fixture(scope="module")
def api_client():
    tmp = Path(tempfile.mkdtemp(prefix="radar_case_"))
    app = create_app(Settings(data_dir=tmp))
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        yield client, tmp
    shutil.rmtree(tmp, ignore_errors=True)


def test_7_recalculate(api_client):
    client, tmp = api_client
    r = client.post("/api/radar/market/recalculate",
                    json={"molecule_id": "mol-saruparib", "net_price_rub": 200_000})
    assert r.status_code == 200
    rec = r.json()
    assert rec["base_totals"]["revenue_rub_year"] > 0
    assert rec["decision_change_explanation"], "пустое объяснение пересчёта"
    assert rec["recommended_action"] in ("own_rd", "licensing", "manufacturing",
                                         "watch", "deprioritize")


# --- Тест 8: живые формулы Excel [GUARD-1] ----------------------------------
def test_8_xlsx_live_formulas(api_client):
    client, tmp = api_client
    r = client.get("/api/radar/export/market_model:mol-saruparib")
    assert r.status_code == 200
    from openpyxl import load_workbook
    import io
    wb = load_workbook(io.BytesIO(r.content), data_only=False)
    ws2 = wb["Помесячная модель РФ"]
    formulas = [c.value for row in ws2.iter_rows() for c in row
                if isinstance(c.value, str) and c.value.startswith("=")]
    assert formulas, "нет формул Excel на листе 2"
    for f in formulas:
        for cyr in ("СУММ", "ЕСЛИ", "МИН", "МАКС", "ОКРУГЛ"):
            assert cyr not in f, f"кириллическая функция {cyr} в формуле: {f}"
    ws3 = wb["Сценарии (Низкий-Баз-Выс)"]
    f3 = [c.value for row in ws3.iter_rows() for c in row
          if isinstance(c.value, str) and c.value.startswith("=")]
    assert any("IF(" in f for f in f3), "нет =IF() на листе сценариев"


# --- Тест 9: 5-блочное досье + аудит ----------------------------------------
def test_9_dossier_blocks_and_gaps(api_client):
    client, tmp = api_client
    r = client.get("/api/radar/dossier/mol-ivonescimab")
    assert r.status_code == 200
    d = r.json()
    # [GUARD-2] все JSON-поля — объекты/массивы, не строки
    assert isinstance(d["data_gaps"], list)
    assert isinstance(d["conflicts"], list)
    assert isinstance(d["hypothesis_block"], dict)
    assert isinstance(d["market_result"], dict)
    # 5 блоков (ключи = колонки DB минус _json)
    assert d["cohort_block"]
    assert d["regimen_ru_block"]
    assert d["clinical_block"]
    assert d["market_result"]
    assert d["hypothesis_block"]
    # пробелы и противоречия непустые
    assert d["data_gaps"], "data_gaps пуст — AUDIT-4"
    assert d["conflicts"], "conflicts пуст — AUDIT-4"
    # protein_id (мишень в oncocore)
    if d.get("protein_id"):
        assert isinstance(d["protein_id"], int)


# --- Тест 10: API smoke ------------------------------------------------------
def test_10_api_smoke(api_client):
    client, tmp = api_client
    for url in ("/api/radar/snapshots", "/api/radar/issue", "/api/radar/diff",
                "/api/radar/dedup", "/api/radar/patents", "/api/radar/quality",
                "/api/radar/export/issue_html", "/api/radar/export/snapshot_t1",
                "/api/radar/export/snapshot_t2", "/api/radar/export/diff_json",
                "/api/radar/export/market_model:mol-saruparib"):
        r = client.get(url)
        assert r.status_code == 200, f"{url}: {r.status_code}"
