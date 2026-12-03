"""API три экрана (МП §13): индикаторы, числа с источником, объяснение «без LLM»."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from radar.api.main import _explanation, app
from radar.calc.recalc import RecalcOutput, recalc

client = TestClient(app)


def test_index_links_three_screens() -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "/run" in r.text and "/dossier/" in r.text and "/recalc" in r.text


def test_run_screen_source_indicators(tmp_path: Path) -> None:
    """Экран «Запуск»: ok / partial / unavailable видны (КС слайд 13), снимки — реальные файлы."""
    from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
    from radar.ingest.loader import write_snapshot

    write_snapshot(tmp_path / SNAPSHOT_A, *snapshot_a())
    write_snapshot(tmp_path / SNAPSHOT_B, *snapshot_b())
    r = client.get(
        "/run",
        params={"from_snapshot": str(tmp_path / SNAPSHOT_A), "to_snapshot": str(tmp_path / SNAPSHOT_B)},
    )
    assert r.status_code == 200
    assert "unavailable" in r.text  # nmpa виден, не молча
    assert "ok" in r.text


def test_run_screen_missing_snapshot_is_honest() -> None:
    """Нет снимка → честная ошибка страницы, не синтетические события."""
    r = client.get("/run?from_snapshot=2099-01-01&to_snapshot=2099-02-01")
    assert r.status_code == 404
    assert "снимок не найден" in r.text


def test_dossier_screen_numbers_with_source() -> None:
    """Экран «Досье»: у каждого числа — источник; дисклеймер обязателен."""
    r = client.get("/dossier/demo")
    assert r.status_code == 200
    assert "бизнес-разведки" in r.text
    assert "источник" in r.text


def test_recalc_explanation_deterministic_and_no_llm() -> None:
    """Экран «Пересчёт»: объяснение детерминированное (два вызова — равны) и помечено «без LLM»."""
    r1 = client.get("/recalc?price=50000&prescribing=0.3")
    r2 = client.get("/recalc?price=50000&prescribing=0.3")
    assert r1.status_code == 200 and r2.status_code == 200
    assert "без LLM" in r1.text
    # детерминизм: одно и то же объяснение при тех же входах
    assert _explanation(_recalc_out()) == _explanation(_recalc_out())
    assert r1.text.count("без LLM") >= 1


def _recalc_out() -> RecalcOutput:
    from decimal import Decimal

    from contracts.calc import DemandViewKind, Override, ScenarioKind
    from radar.calc.inputs import load_assumptions, load_thresholds

    values = load_assumptions("config/calc_defaults.yml")
    return recalc(
        values_before=values,
        overrides=[Override(key="price_per_pack", value=Decimal("50000"), scenario=None)],
        scenario=ScenarioKind.BASE,
        view_before=DemandViewKind.COHORT,
        view_after=DemandViewKind.COHORT,
        thresholds=load_thresholds("config/calc_defaults.yml"),
        config={
            "horizon_start": 2028,
            "horizon_end": 2030,
            "view_year": 2028,
            "ramp_months": 6,
            "survival_kind": "fixed",
        },
    )


def test_run_result_api_exposes_model_status(tmp_path, monkeypatch) -> None:
    import json

    import radar.api.main as api
    from fastapi.testclient import TestClient

    run = tmp_path / "run-x"
    run.mkdir()
    (run / "run_result.json").write_text(
        json.dumps({"model_status": {"status": "served", "version": "v1"}, "decisions": {}}), encoding="utf-8"
    )
    monkeypatch.setattr(api, "run_dir", lambda _rid: run)
    response = TestClient(api.app).get("/api/run/run-x")
    assert response.status_code == 200
    assert response.json()["model_status"]["status"] == "served"
