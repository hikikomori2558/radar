"""S6 Competitor Map (МП §S6, КС слайд 8 п.03): альтернативы РФ + мировые программы.

- (а) зарегистрированные в РФ: из reference/grls.csv (МНН, форма, дата регистрации, ЖНВЛП)
- (б) разрабатываемые в мире: фазы II/III той же когорты по УНИКАЛЬНЫМ ПРОГРАММАМ (П6)
- (в) клинические рекомендации РФ: reference/guidelines.csv (линия, схема, уровень)
- «Нет данных по РФ» помечается ОТДЕЛЬНО от «альтернатив нет» (МП §S6).
- Стоимость курса и доступность финансирования (ЖНВЛП) — слайд 8 КС.
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from radar.provenance.atomic import atomic_write_text


class ReferenceUnavailableError(Exception):
    """Справочник отсутствует — «нет данных по РФ», не «альтернатив нет»."""


@dataclass
class CompetitorMap:
    cohort_features: frozenset[str]
    rf_registered: list[dict[str, str]]
    rf_data_available: bool  # False = справочника нет / unavailable
    rf_cost_per_course: str | None
    rf_financing: str | None  # ЖНВЛП / ОМС / ВМП
    world_programs: list[str]  # program_key фаз II/III
    guidelines: list[dict[str, str]]
    source_refs: list[str] = field(default_factory=list)
    # F5.10: статус справочников (ГРЛС/цены/КР/патенты): ok | missing | stale
    gaps: list[dict[str, str]] = field(default_factory=list)

    def to_json(self) -> str:
        from radar.provenance.atomic import dumps_json

        payload = dict(self.__dict__)
        payload["cohort_features"] = sorted(self.cohort_features)  # frozenset → список
        return dumps_json(payload)


def load_reference_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise ReferenceUnavailableError(str(path))
    with path.open("r", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_meta(path: Path) -> dict[str, str]:
    """Чтение .meta.yml: source, as_of (обязательны для FACT — МП §6.2)."""
    if not path.exists():
        raise ReferenceUnavailableError(str(path))
    meta: dict[str, str] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if "source" not in meta or "as_of" not in meta:
        raise ReferenceUnavailableError(f"{path}: .meta.yml обязан иметь source и as_of")
    return meta


PHASE_23 = {"phase2", "phase3", "phase2_3"}


def per_program_pressure(
    cohorts: dict[str, dict[str, Any]],
    world_programs: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """D-03: давление конкурентов ПО ПРОГРАММЕ — другие программы II/III той же когорты.

    Программы дедуплицируются по program_key (записи реестров не считаются).
    Пустая когорта (нет известных признаков) — count=None/status=unknown, не 0:
    «не посчитали» и «конкурентов нет» — разные утверждения.
    """
    featured: dict[str, frozenset[str]] = {}
    for item in world_programs:
        program = str(item.get("program_key") or "")
        if not program or str(item.get("phase") or "") not in PHASE_23:
            continue
        features = frozenset(str(value) for value in item.get("cohort_features") or [])
        featured[program] = featured.get(program, frozenset()) | features
    out: dict[str, dict[str, object]] = {}
    for program in sorted(cohorts):
        raw = cohorts[program].get("cohort_features") or []
        features = frozenset(str(value) for value in raw)
        if not features:
            out[program] = {
                "cohort_features": [],
                "world_programs": [],
                "count": None,
                "status": "unknown",
                "reason": "признаки когорты не извлечены",
            }
            continue
        peers = sorted(
            other for other, other_features in featured.items() if other != program and other_features == features
        )
        out[program] = {
            "cohort_features": sorted(features),
            "world_programs": peers,
            "count": len(peers),
            "status": "ok",
        }
    return out


def build_competitor_map(
    cohort_features: frozenset[str],
    world_programs: list[dict[str, Any]],
    reference_dir: Path = Path("data/reference"),
    extra_gaps: list[dict[str, str]] | None = None,
) -> CompetitorMap:
    """(а) ГРЛС по МНН; (б) мировые программы по program_key; (в) КР РФ.

    world_programs: [{program_key, phase, cohort_features:[...]}] — уже канонизированы
    по программам (П6), записи реестров НЕ считаются отдельно.
    """
    source_refs: list[str] = []
    rf_registered: list[dict[str, str]] = []
    rf_available = False
    rf_cost = None
    rf_financing = None

    grls_path = reference_dir / "grls.csv"
    meta_path = reference_dir / "grls.csv.meta.yml"
    try:
        rows = load_reference_csv(grls_path)
        meta = load_meta(meta_path)
        rf_available = True
        source_refs.append(f"grls.csv (source={meta['source']}, as_of={meta['as_of']})")
        rf_registered.extend(
            {
                "inn": row.get("inn", ""),
                "brand": row.get("brand", ""),
                "form": row.get("form", ""),
                "dosage": row.get("dosage", ""),
                "registration_date": row.get("registration_date", ""),
                "status": row.get("status", ""),
                "zhnvl": row.get("zhnvl", ""),
            }
            for row in rows
        )
        cost_path = reference_dir / "procurement_prices.csv"
        if cost_path.exists():
            cost_meta = load_meta(reference_dir / "procurement_prices.csv.meta.yml")
            cost_rows = load_reference_csv(cost_path)
            rf_cost = "; ".join(f"{r.get('inn', '')}: {r.get('cost_per_course_rub', '')} ₽" for r in cost_rows)
            source_refs.append(f"procurement_prices.csv (source={cost_meta['source']}, as_of={cost_meta['as_of']})")
            if any(r.get("financing") for r in cost_rows):
                rf_financing = "; ".join(
                    f"{r.get('inn', '')}: {r['financing']}" for r in cost_rows if r.get("financing")
                )
    except ReferenceUnavailableError:
        rf_available = False  # «нет данных по РФ» — показываем явно (не «альтернатив нет»)

    guidelines: list[dict[str, str]] = []
    try:
        g_rows = load_reference_csv(reference_dir / "guidelines.csv")
        g_meta = load_meta(reference_dir / "guidelines.csv.meta.yml")
        source_refs.append(f"guidelines.csv (source={g_meta['source']}, as_of={g_meta['as_of']})")
        guidelines = [
            {
                "line": r.get("line", ""),
                "regimen": r.get("regimen", ""),
                "recommendation_level": r.get("recommendation_level", ""),
                "version": g_meta.get("version", ""),
            }
            for r in g_rows
        ]
    except ReferenceUnavailableError:
        pass

    world = sorted(
        {wp["program_key"] for wp in world_programs if str(wp.get("phase", "")) in ("phase2", "phase3", "phase2_3")}
    )

    gaps_status: list[dict[str, str]] = []
    for source_name, present, meta_path in (
        ("grls.csv", rf_available, reference_dir / "grls.csv.meta.yml"),
        ("procurement_prices.csv", rf_cost is not None, reference_dir / "procurement_prices.csv.meta.yml"),
        ("guidelines.csv", bool(guidelines), reference_dir / "guidelines.csv.meta.yml"),
    ):
        if not present:
            gaps_status.append({"source": source_name, "status": "missing", "as_of": ""})
        elif meta_path.exists():
            import yaml as _yaml

            meta = _yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
            gaps_status.append({"source": source_name, "status": "ok", "as_of": str(meta.get("as_of", ""))})
    gaps_status.extend(extra_gaps or [])
    return CompetitorMap(
        cohort_features=cohort_features,
        rf_registered=rf_registered,
        rf_data_available=rf_available,
        rf_cost_per_course=rf_cost,
        rf_financing=rf_financing,
        world_programs=world,
        guidelines=guidelines,
        source_refs=source_refs,
        gaps=gaps_status,
    )


def write_stub_references(reference_dir: Path) -> None:
    """Синтетические заглушки справочников (vымышленные МНН) для тестов и demo-empty.

    Реальные данные вносит человек (TODO_HUMAN §20 п.3) — сюда же с .meta.yml.
    """
    reference_dir.mkdir(parents=True, exist_ok=True)
    grls = "inn,brand,form,dosage,registration_date,status,zhnvl\n"
    grls += "Zexaromide,Zexarо,tablets,250 mg,2024-05-12,registered,yes\n"
    grls += "Prostavir,Prostavir-K,injection,80 mg/mL,2023-11-01,registered,no\n"
    atomic_write_text(reference_dir / "grls.csv", grls)
    atomic_write_text(
        reference_dir / "grls.csv.meta.yml",
        "source: synthetic-stub (synthetic=true; реальные данные — TODO_HUMAN §20 п.3)\n"
        f"as_of: {dt.date(2026, 11, 28).isoformat()}\n",
    )

    guidelines = "line,regimen,recommendation_level\n"
    guidelines += "1L,ADT + Zexaromide,1\n"
    guidelines += "2L,cabazitaxel + Prednisolon,2\n"
    atomic_write_text(reference_dir / "guidelines.csv", guidelines)
    atomic_write_text(
        reference_dir / "guidelines.csv.meta.yml",
        "source: synthetic-stub (synthetic=true; КР РФ — TODO_HUMAN §20 п.3)\n"
        f"as_of: {dt.date(2026, 11, 28).isoformat()}\nversion: stub-0.1\n",
    )

    prices = "inn,cost_per_course_rub,financing\n"
    prices += "Zexaromide,84000,ЖНВЛП\n"
    prices += "Prostavir,62000,ОМС\n"
    atomic_write_text(reference_dir / "procurement_prices.csv", prices)
    atomic_write_text(
        reference_dir / "procurement_prices.csv.meta.yml",
        "source: synthetic-stub (проверить по регламенту ЖНВЛП/закупок — МП §S7)\n"
        f"as_of: {dt.date(2026, 11, 28).isoformat()}\n",
    )
