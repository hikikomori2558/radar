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


def test_dossier_screen_numbers_with_source(tmp_path: Path, monkeypatch) -> None:
    """Экран «Досье»: только артефакт прогона; источник и дисклеймер."""
    import json

    import radar.api.main as api

    run = tmp_path / "run-demo"
    (run / "dossiers").mkdir(parents=True)
    (run / "run_result.json").write_text(
        json.dumps({"model_status": {"status": "served", "version": "v1"}, "decisions": {}}), encoding="utf-8"
    )
    (run / "dossiers" / "dossier-demo.json").write_text(
        json.dumps(
            {
                "dossier_id": "demo",
                "molecule": "ZX-1042",
                "as_of": "2026-12-03",
                "cohort": {"cohort_key": "c-demo"},
                "evidence": {"grade": "B"},
                "ru_demand": {"eligible": 1000},
                "decision": {"action": "watch", "primary_basis": "x", "primary_risk": "y"},
                "mechanism": {"status": "ok", "genes": ["AR"], "rules": []},
                "disclaimer": "Аналитический инструмент бизнес-разведки",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(api, "_run_path", lambda _rid: run)
    r = client.get("/dossier/demo?run_id=run-demo")
    assert r.status_code == 200
    assert "бизнес-разведки" in r.text
    assert "источник" in r.text
    assert "serve" in r.text or "served" in r.text or "model" in r.text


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
    monkeypatch.setattr(api, "_run_path", lambda _rid: run)
    response = TestClient(api.app).get("/api/run/run-x")
    assert response.status_code == 200
    assert response.json()["model_status"]["status"] == "served"


def test_run_screen_reads_artifacts(tmp_path: Path, monkeypatch) -> None:
    """Экран «Запуск» по run_id читает run_result/issue/mechanism, не пересчитывает."""
    import json

    import radar.api.main as api

    run = tmp_path / "run-art"
    (run / "steps").mkdir(parents=True)
    (run / "run_result.json").write_text(
        json.dumps(
            {
                "model_status": {"status": "served", "version": "v1"},
                "decisions": {"p-1": {"action": "watch", "triggered_rule_ids": ["R-mechanism-unverified"]}},
                "dossiers": {"p-1": {}},
            }
        ),
        encoding="utf-8",
    )
    (run / "steps" / "mechanism.json").write_text(json.dumps({"programs": {"p-1": {"status": "ok"}}}), encoding="utf-8")
    (run / "steps" / "issue.json").write_text(json.dumps({"events": []}), encoding="utf-8")
    monkeypatch.setattr(api, "_run_path", lambda _rid: run)
    r = client.get("/run?run_id=run-art")
    assert r.status_code == 200
    assert "served" in r.text and "p-1" in r.text and "R-mechanism-unverified" in r.text


def test_run_screen_unknown_run_is_404() -> None:
    assert client.get("/run?run_id=no-such-run").status_code == 404
    assert client.get("/dossier/x").status_code == 404


def test_recalc_four_sliders() -> None:
    r = client.get("/recalc?price=50000&prescribing=0.3&access=0.5&launch_year=2029")
    assert r.status_code == 200
    assert "2029" in r.text and "Доступ" in r.text


def test_url_prefix_applied_to_links(monkeypatch) -> None:
    """За прокси с обрезкой префикса (RADAR_URL_PREFIX) ссылки шаблонов ведут под префикс."""
    monkeypatch.setenv("RADAR_URL_PREFIX", "/radar-api")
    r = client.get("/")
    assert r.status_code == 200 and 'href="/radar-api/run"' in r.text
    r2 = client.get("/recalc")
    assert r2.status_code == 200 and 'action="/radar-api/recalc"' in r2.text
    # редирект со слэша вёл бы мимо префикса — его нет
    assert client.get("/run/", follow_redirects=False).status_code == 404


def test_url_prefix_empty_by_default(monkeypatch) -> None:
    monkeypatch.delenv("RADAR_URL_PREFIX", raising=False)
    r = client.get("/")
    assert r.status_code == 200 and 'href="/run"' in r.text and "/radar-api/" not in r.text
