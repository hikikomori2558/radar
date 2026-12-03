"""A5b: таблица 51 Каприна парсится с источником; mCRPC не выдумывается; статусы строгие."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from radar.cohort.sizes import SizeRecord, load_sizes, validate_size_records

DUMP = (
    "########## SHEET: РФ 2024 ##########\n"
    "[РФ 2024!r4] Источник: Каприн, Старинский, 2025. Таблица 51. |  |  |  |\n"
    "[РФ 2024!r7] Пациенты с впервые в жизни установленным диагнозом C61, взятые на учет"
    " | 59405.0 | пациенты | 142.0 | https://glavonco.ru/upload/onco2024.pdf\n"
    "[РФ 2024!r8] Зарегистрированные ЗНО C61 без посмертно учтенных"
    " | 65200.0 | ЗНО | 144.0 | https://glavonco.ru/upload/onco2024.pdf\n"
    "[РФ 2024!r9] На учете на конец года"
    " | 343636.0 | пациенты | 142.0 | https://glavonco.ru/upload/onco2024.pdf\n"
    "[РФ 2024!r15] Стадия IV"
    " | 18.1 | % зарегистрированных ЗНО | 144.0 | https://glavonco.ru/upload/onco2024.pdf\n"
    "[РФ 2024!r26] IV стадия не тождественна M1: IVA включает N1M0, IVB — M1. |  |  |  |\n"
    "[РФ 2024!r30] Данных о численности mHSPC, nmCRPC, mCRPC, молекулярных подгрупп"
    " и текущих линий в этой таблице нет. |  |  |  |\n"
    "[Другой!r1] Посторонняя строка | 1 | шт | 1 | https://example.org\n"
)


def test_parse_table_51_facts_and_limitations() -> None:
    from scripts.harvest_cohorts import build_payload

    payload = build_payload(DUMP, as_of=date(2026, 12, 3))
    assert payload["facts"]["incidence_patients"] == 59405
    assert payload["facts"]["on_register_end_of_year"] == 343636
    assert payload["facts"]["stage_iv_share"] == 18.1
    assert payload["source"] == "https://glavonco.ru/upload/onco2024.pdf"
    assert payload["not_defined"] == ["mcrpc", "mhspc", "nmcrpc"]
    assert any("M1" in item for item in payload["limitations"])


def test_known_without_source_rejected() -> None:
    with pytest.raises(ValueError, match="без source"):
        validate_size_records([SizeRecord(features="mcrpc", population=1000, status="known")])


def test_derived_requires_formula() -> None:
    with pytest.raises(ValueError, match="formula"):
        validate_size_records(
            [SizeRecord(features="mcrpc", population=1000, status="derived", source="https://example.org")]
        )


def test_strict_meta_rejects_unknown_without_source(tmp_path: Path) -> None:
    (tmp_path / "cohort_sizes.csv").write_text(
        "features,population,status,source\nmcrpc,1000,known,\n", encoding="utf-8"
    )
    (tmp_path / "cohort_sizes.csv.meta.yml").write_text("strict: true\n", encoding="utf-8")
    with pytest.raises(ValueError, match="без source"):
        load_sizes(tmp_path)


def test_non_strict_fixture_still_loads(tmp_path: Path) -> None:
    (tmp_path / "cohort_sizes.csv").write_text("features,population\nmcrpc,1000\n", encoding="utf-8")
    assert load_sizes(tmp_path) == {"mcrpc": 1000}


def test_relation_parent_matches_cohort_features(tmp_path: Path) -> None:
    """parent= mcrpc — признак когорты, а не program_key: подгруппы попадают в листья."""
    from radar.ingest.fixtures import SNAPSHOT_A, SNAPSHOT_B, snapshot_a, snapshot_b
    from radar.ingest.loader import write_snapshot
    from radar.pipeline_steps import STEPS, StepContext

    write_snapshot(tmp_path / SNAPSHOT_A, *snapshot_a())
    write_snapshot(tmp_path / SNAPSHOT_B, *snapshot_b())
    ctx = StepContext(
        from_dir=str(tmp_path / SNAPSHOT_A),
        to_dir=str(tmp_path / SNAPSHOT_B),
        assumptions_path=str(Path("config/calc_defaults.yml").resolve()),
        reference_dir=str(Path("data/fixtures/reference").resolve()),
        calc_config={},
    )
    ingest = json.loads(STEPS["ingest"]({}, ctx))
    normalize = json.loads(STEPS["normalize"]({"ingest": ingest}, ctx))
    resolve = json.loads(STEPS["resolve"]({"normalize": normalize}, ctx))
    cohort = json.loads(STEPS["cohort"]({"resolve": resolve, "normalize": normalize}, ctx))
    mcrpc = next(c for c in cohort["cohorts"].values() if "mcrpc" in c["cohort_features"])
    assert any("⊂BRCA+" in "|".join(leaf["features"]) for leaf in mcrpc["leaves"])
