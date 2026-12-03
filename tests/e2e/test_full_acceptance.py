"""Полная приёмка F1 (Волна 4, issue #58): выпуск → досье → grounding на реальном прогоне.

Прогон на фикстурах A/B обязан дать: 3–5 кандидатов выпуска, ≥2 досье на разных
молекулах, grounding ПОЛНОГО MD (числа текста ⊆ факты, П7), провенанс когорты
досье = провенанс записи среза, ноль stub-шагов. Только публичный вход run_pipeline.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from contracts.base import Field
from contracts.calc import DemandResult
from contracts.dossier import Dossier, Gap
from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
from radar.ingest.loader import write_snapshot
from radar.issue.dossier import render_markdown
from radar.pipeline import run_pipeline


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Полный прогон на фикстурах A/B (детерминированных)."""
    root = tmp_path_factory.mktemp("accept")
    snap = root / "snap"
    write_snapshot(snap / SNAPSHOT_A, *snapshot_a())
    write_snapshot(snap / SNAPSHOT_B, *snapshot_b())
    out = root / "run"
    # Явная изоляция состояния: иначе module-scope fixture видит data/artifacts репозитория
    old_home = os.environ.get("RADAR_HOME")
    os.environ["RADAR_HOME"] = str(root)
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    try:
        run_pipeline(snap / SNAPSHOT_A, snap / SNAPSHOT_B, out_dir=out, run_id="accept-1")
    finally:
        if old_home is None:
            os.environ.pop("RADAR_HOME", None)
        else:
            os.environ["RADAR_HOME"] = old_home
    return {"snap": snap, "out": out}


def _payload(out: Path, step: str) -> dict:
    return json.loads((out / "steps" / f"{step}.json").read_text(encoding="utf-8"))


def test_no_stub_steps(run: dict[str, Path]) -> None:
    """F1: полный прогон — все шаги реальные, честных заглушек нет."""
    result = json.loads((run["out"] / "run_result.json").read_text(encoding="utf-8"))
    assert result["stub_steps"] == []


def test_issue_releases_three_to_five(run: dict[str, Path]) -> None:
    """F2.7: выпуск 3–5 кандидатов (или честная нехватка — на фикстурах её нет)."""
    issue = _payload(run["out"], "issue")["issue"]
    assert 3 <= issue["candidates_count"] <= 5
    assert not issue["honest_shortage"]
    assert len(issue["selected_programs"]) == issue["candidates_count"]


def test_two_dossiers_differ(run: dict[str, Path]) -> None:
    """F1: ≥2 досье; молекулы различны; action/eligible согласованы с решением и расчётом."""
    dossiers = _payload(run["out"], "dossier")["dossiers"]
    calc = _payload(run["out"], "calc")
    decisions = _payload(run["out"], "decide")["decisions"]
    assert len(dossiers) >= 2
    assert len({d["molecule"] for d in dossiers.values()}) >= 2
    for pk, d in dossiers.items():
        doc = Dossier.model_validate(d)
        assert doc.decision.action.value == decisions[pk]["action"]
        demand = DemandResult.model_validate(calc["demands"][pk]["scenarios"]["base"])
        assert doc.ru_demand.eligible == demand.eligible


def test_dossier_markdown_grounded(run: dict[str, Path]) -> None:
    """П7: полный MD каждого досье проходит number-grounding; файлы json/md/xlsx материализованы."""
    dossier_payload = _payload(run["out"], "dossier")
    calc = _payload(run["out"], "calc")
    assert dossier_payload["dossiers"]
    for pk, d in dossier_payload["dossiers"].items():
        doc = Dossier.model_validate(d)
        demand = DemandResult.model_validate(calc["demands"][pk]["scenarios"]["base"])
        assert render_markdown(doc, demand)  # ValueError, если число текста вне фактов
        for suffix in ("json", "md", "xlsx"):
            assert (run["out"] / "dossiers" / f"dossier-{pk}.{suffix}").exists()


def test_dossier_provenance_links_to_snapshot(run: dict[str, Path]) -> None:
    """Провенанс полей когорты досье — raw_sha256 реальной записи среза (синтетика запрещена, П4)."""
    dossiers = _payload(run["out"], "dossier")["dossiers"]
    normalize = _payload(run["out"], "normalize")["to"]
    snapshot_raw = {rec["provenance"]["raw_sha256"] for rec in normalize.values()}
    for d in dossiers.values():
        doc = Dossier.model_validate(d)
        fields = [
            value
            for _name, value in doc.cohort
            if isinstance(value, Field) and value.status is not None and value.provenance
        ]
        assert fields  # когорта на фикстурах распознаётся — есть KNOWN-поля с провенансом
        assert {p.raw_sha256 for f in fields for p in f.provenance} <= snapshot_raw


def test_cache_hit_run_still_materializes_files(tmp_path: Path) -> None:
    """Кэш-hit (F7.2): функции шагов не выполняются, но файлы досье/лог материализуются.

    Регрессия W4-3: шаги чистые (контент в артефактах), файлы пишет пайплайн каждый
    прогон — иначе повторный прогон в новом каталоге терял md/xlsx и лог кандидатов.
    """
    snap = tmp_path / "snap"
    write_snapshot(snap / SNAPSHOT_A, *snapshot_a())
    write_snapshot(snap / SNAPSHOT_B, *snapshot_b())
    run_pipeline(snap / SNAPSHOT_A, snap / SNAPSHOT_B, out_dir=tmp_path / "run1", run_id="cache-acc-1")
    run_pipeline(snap / SNAPSHOT_A, snap / SNAPSHOT_B, out_dir=tmp_path / "run2", run_id="cache-acc-2")
    result2 = json.loads((tmp_path / "run2" / "run_result.json").read_text(encoding="utf-8"))
    assert result2["recomputed"] == []  # все шаги из кэша — функции шагов не выполнялись
    dossiers = json.loads((tmp_path / "run2" / "steps" / "dossier.json").read_text(encoding="utf-8"))["dossiers"]
    assert dossiers
    for pk in dossiers:
        for suffix in ("md", "xlsx"):
            assert (tmp_path / "run2" / "dossiers" / f"dossier-{pk}.{suffix}").exists()
    assert (tmp_path / "run2" / "radar_candidates_log.jsonl").exists()


def test_render_rejects_number_outside_facts(run: dict[str, Path]) -> None:
    """Подмена: число в тексте досье, отсутствующее в фактах, отклоняет рендер (П7)."""
    dossiers = _payload(run["out"], "dossier")["dossiers"]
    calc = _payload(run["out"], "calc")
    pk = next(iter(sorted(dossiers)))
    doc = Dossier.model_validate(dossiers[pk])
    demand = DemandResult.model_validate(calc["demands"][pk]["scenarios"]["base"])
    tampered = doc.model_copy(deep=True)
    tampered.gaps.append(Gap(what="упомянута дата 2019 года", affects="тест", how_to_close="нет"))
    with pytest.raises(ValueError, match="неграндированные"):
        render_markdown(tampered, demand)


def test_computed_block_is_explicit_without_snapshot(run: dict[str, Path]) -> None:
    """W7-2 (МП §8): блок COMPUTED в каждом досье; без снапшота — явная причина, не тишина."""
    dossiers = _payload(run["out"], "dossier")["dossiers"]
    enrich = _payload(run["out"], "enrich")
    assert enrich["stage"] == "real" and enrich["snapshot"]["status"] == "missing"
    for pk, d in dossiers.items():
        doc = Dossier.model_validate(d)
        assert not doc.computed_facts  # снапшота нет — фактов нет, честно
        base = DemandResult.model_validate(_payload(run["out"], "calc")["demands"][pk]["scenarios"]["base"])
        assert "COMPUTED" in render_markdown(doc, base) and "недоступны" in render_markdown(doc, base)
    assert enrich["programs"][pk]["status"] == "no_snapshot"
