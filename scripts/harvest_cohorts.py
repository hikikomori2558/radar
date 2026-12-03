"""Когорты РФ из таблицы 51 Каприна (2024): факты + честные статусы (A5b).

Таблица 51 содержит C61: 59 405 новых пациентов, 343 636 на учёте, 18.1% IV стадии,
но НЕ содержит mHSPC/nmCRPC/mCRPC и запрещает переносить долю IV на контингент
(IV ≠ M1). Поэтому cohort_sizes.csv остаётся без строк для mCRPC: расчёт честно
даёт not_defined, а факты и ограничения фиксируются в meta.

Запуск: uv run python scripts/harvest_cohorts.py --dump data/external/registry_dump.txt
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from radar.cohort.sizes import SizeRecord, validate_size_records  # noqa: E402

ROW_RE = re.compile(
    r"^\[(?P<sheet>[^!\]]+)!r\d+\]\s*(?P<label>[^|]+?)\s*\|\s*(?P<value>[^|]*?)"
    r"\s*\|\s*(?P<unit>[^|]*?)\s*\|\s*(?P<page>[^|]*?)\s*\|\s*(?P<source>[^|]*?)\s*$"
)
FACT_LABELS = {
    "incidence_patients": "впервые в жизни установленным диагнозом C61",
    "registered_tumors": "Зарегистрированные ЗНО C61",
    "on_register_end_of_year": "На учете на конец года",
    "on_register_5y": "На учете 5 лет и более",
    "stage_iv_share": "Стадия IV",
}


def _rows(text: str) -> Any:
    """Строки таблицы листа «РФ 2024» (только они)."""
    for line in text.splitlines():
        match = ROW_RE.match(line.strip())
        if match and match.group("sheet").strip() == "РФ 2024":
            yield match


def _fact_for(label: str, value: str) -> tuple[str, float | int] | None:
    if not value:
        return None
    for key, needle in FACT_LABELS.items():
        if key == "on_register_5y" and label.startswith("Доля"):
            continue  # «Доля на учете ≥5 лет» — процент, не численность
        if needle.lower() in label.lower():
            try:
                return key, float(value) if "." in value else int(value)
            except ValueError:
                return None
    return None


def _limitation_for(label: str) -> str | None:
    markers = ("59 405", "IV стадия", "Контингент", "50.3%", "Доли стадий", "Данных о")
    if label.startswith(markers) or "нельзя переносить" in label or "не равен" in label:
        return label
    return None


def parse_table_51(text: str) -> tuple[dict[str, Any], list[str], str]:
    """Строки листа «РФ 2024» → факты, ограничения, URL источника."""
    facts: dict[str, Any] = {}
    limitations: list[str] = []
    source = ""
    for match in _rows(text):
        label = match.group("label").strip()
        value = match.group("value").strip()
        found = match.group("source").strip()
        if not source and found.startswith("http"):
            source = found
        fact = _fact_for(label, value)
        if fact is not None:
            facts[fact[0]] = fact[1]
        limitation = _limitation_for(label)
        if limitation is not None:
            limitations.append(limitation)
    return facts, limitations, source


def build_payload(text: str, *, as_of: date) -> dict[str, Any]:
    facts, limitations, source = parse_table_51(text)
    required = {"incidence_patients", "on_register_end_of_year", "stage_iv_share"}
    missing = sorted(required - set(facts))
    if missing:
        raise SystemExit(f"в таблице 51 не найдены обязательные факты: {missing}")
    if not source:
        raise SystemExit("не найден URL источника таблицы 51")
    return {
        "as_of": as_of.isoformat(),
        "source": source,
        "table": "51",
        "status": "verified",
        "strict": True,
        "facts": facts,
        "not_defined": ["mcrpc", "mhspc", "nmcrpc"],
        "reason": "таблица 51 не содержит численности mHSPC/nmCRPC/mCRPC; IV стадия ≠ M1",
        "limitations": limitations,
        "todo_human": "найти цитируемую численность mCRPC в РФ (реестр/когортное исследование)",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Когорты РФ: таблица 51 Каприна → cohort_sizes.csv + meta")
    parser.add_argument("--dump", default="data/external/registry_dump.txt")
    parser.add_argument("--out", default="data/reference-live")
    parser.add_argument("--as-of", default=date.today().isoformat())
    args = parser.parse_args(argv)
    text = Path(args.dump).read_text(encoding="utf-8", errors="ignore")
    payload = build_payload(text, as_of=date.fromisoformat(args.as_of))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows: list[SizeRecord] = []  # mCRPC нет: не выдумываем (явная причина в meta)
    validate_size_records(rows)
    lines = "".join(f"{r.features},{r.population},{r.status},{r.source}\n" for r in rows)
    (out / "cohort_sizes.csv").write_text("features,population,status,source\n" + lines, encoding="utf-8")
    (out / "cohort_sizes.csv.meta.yml").write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    print(f"cohorts: facts={payload['facts']}, not_defined={payload['not_defined']}, source={payload['source']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
