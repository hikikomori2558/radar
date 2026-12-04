"""Единый источник графа пайплайна (F7.1): StepSpec для каждого шага.

STEPS — ЕДИНСТВЕННОЕ место, где описаны зависимости (deps), требуемые возможности
воркера (requires) и классы входов (input_classes). Всё остальное — topological_order,
invalidation_set, requires(), DEPS — ВЫВОДИТСЯ отсюда; дублирование описания графа
запрещено guard-тестом «один источник».

input_classes — что шаг реально читает снаружи артефактов зависимостей:
- snapshots:   содержимое пары снимков (шаги-источники);
- assumptions: config/calc_defaults.yml;
- config:<файл>: конкретный файл конфигурации (decide_rules, evidence_rules);
- reference:   справочники data/reference/ (ГРЛС/закупки/клинические рекомендации);
- lexicon:     лексикон вертикали (verticals/<v>/lexicon.yml);
Ключ кэша (F7.2) включает только эти классы + артефакты прямых deps.
"""

from __future__ import annotations

from dataclasses import dataclass

from contracts.enums import Capability

InputClass = str  # snapshots | assumptions | reference | lexicon | config:<file>


@dataclass(frozen=True)
class StepSpec:
    """Спецификация шага: прямые зависимости, возможности, классы входов."""

    deps: tuple[str, ...] = ()
    requires: tuple[str, ...] = ("cpu",)
    input_classes: frozenset[str] = frozenset()
    note: str = ""


STEPS: dict[str, StepSpec] = {
    "ingest": StepSpec(
        deps=(),
        requires=("io",),
        input_classes=frozenset({"snapshots"}),
        note="S0: чтение снимков + point-in-time (ADR-0010)",
    ),
    "diff": StepSpec(
        deps=("ingest",),
        requires=("cpu",),
        input_classes=frozenset({"snapshots"}),
        note="S0.5: SnapshotDiff двух снимков (для выпуска F2)",
    ),
    "normalize": StepSpec(
        deps=("ingest",),
        requires=("cpu", "io"),
        input_classes=frozenset({"snapshots"}),  # словари читаются пакетно (код)
        note="S1: нормализация по словарям",
    ),
    "resolve": StepSpec(
        deps=("normalize",),
        requires=("cpu",),
        # C7-фикс: resolve читает molecules.csv/rights из reference → смена справочника
        # обязана пересчитать resolve (иначе канонические mol_id застревают в кэше);
        # B4: сервисная модель (digest PASS-записей) — вход resolve, смена → пересчёт
        input_classes=frozenset({"snapshots", "reference", "models"}),
        note="S2: entity resolution, rule-only или микросеть после гейта",
    ),
    "enrich": StepSpec(
        deps=("resolve",),  # НЕ вход decide: плагин не меняет решение (МП §8)
        requires=("cpu",),
        input_classes=frozenset({"reference", "knowledge_snapshot", "plugins"}),
        note="S15: COMPUTED-факты enricher-плагинов (мишени из справочника, снапшот знаний)",
    ),
    "cohort": StepSpec(
        deps=("resolve", "normalize"),
        requires=("cpu",),
        input_classes=frozenset({"lexicon", "reference", "oncocore_snapshot"}),
        note="S3: rule-LF когорты (лексикон) + численности/отношения + prevalence (v2, C13)",
    ),
    "mechanism": StepSpec(
        deps=("resolve", "cohort", "normalize"),
        requires=("cpu",),
        input_classes=frozenset({"oncocore_snapshot", "config:mechanism_rules.yml"}),
        note="S16 (W2): механизм — правила КР по (опухоль, гены) из снапшота v2; "
        "НЕ вход decide (ADR-0015: подключение в W3/M6), в досье — справка RUO",
    ),
    "evidence": StepSpec(
        deps=("cohort", "normalize", "resolve"),
        requires=("cpu",),
        input_classes=frozenset({"lexicon", "config:evidence_rules.yml"}),
        note="S5: сопоставимость/грейд (пороги — evidence_rules.yml)",
    ),
    "competitors": StepSpec(
        deps=("evidence", "cohort", "normalize", "resolve"),
        requires=("cpu", "io"),
        input_classes=frozenset({"reference"}),
        note="S6: карта конкурентов (ГРЛС/закупки/рекомендации)",
    ),
    "calc": StepSpec(
        deps=("evidence", "competitors", "cohort"),  # F3.8: eligible из листьев когорты
        requires=("cpu",),
        input_classes=frozenset({"assumptions"}),
        note="S7: расчёт спроса/выручки",
    ),
    "decide": StepSpec(
        deps=("calc", "resolve", "evidence", "cohort", "competitors", "diff", "normalize", "mechanism"),
        requires=("cpu",),
        input_classes=frozenset({"assumptions", "config:decide_rules.yml", "config:company_profile.yml"}),
        note="S8: решение по таблице правил + профилю + механизму (crowding/resistance) + негативам (C4)",
    ),
    "issue": StepSpec(
        deps=("decide", "diff", "resolve", "normalize", "mechanism"),
        requires=("cpu",),
        input_classes=frozenset({"assumptions", "reference", "config:issue_selection.yml"}),
        note="S9: выпуск — события, M7-новизна механизма, отбор 3–5 (F2)",
    ),
    "dossier": StepSpec(
        deps=(
            "decide",
            "issue",
            "diff",
            "resolve",
            "normalize",
            "cohort",
            "evidence",
            "competitors",
            "calc",
            "enrich",
            "mechanism",
        ),
        requires=("cpu",),
        input_classes=frozenset({"assumptions", "reference", "config:issue_selection.yml"}),
        note="S10: досье top-кандидатов (W4-3) — все артефакты программы + справочники",
    ),
    "verify_chain": StepSpec(
        deps=("ingest",),
        requires=("verifier",),
        input_classes=frozenset({"snapshots"}),
        note="верификация цепи — роль VERIFIER (standalone-скрипт)",
    ),
    "eval": StepSpec(
        deps=("dossier",),
        requires=("full_golden",),
        input_classes=frozenset({"snapshots"}),
        note="эвал по золоту (n≥150 для гейта)",
    ),
}


def spec(name: str) -> StepSpec:
    if name not in STEPS:
        raise ValueError(f"неизвестный шаг DAG: {name}")
    return STEPS[name]


def dependencies(name: str) -> tuple[str, ...]:
    """Прямые зависимости шага (для StepContext.upstream и ключа кэша)."""
    return spec(name).deps


def requires(name: str) -> set[Capability]:
    """Возможности воркера шага (роутинг по Capability, не «именам машин»)."""
    return {Capability(req) for req in spec(name).requires}


def topological_order(steps: list[str]) -> list[str]:
    """Стабильная топологическая сортировка подграфа шагов (детерминизм П9)."""
    unknown = [s for s in steps if s not in STEPS]
    if unknown:
        raise ValueError(f"шаги вне DAG: {unknown}")
    chosen = set(steps)
    ordered: list[str] = []
    visited: set[str] = set()

    def visit(node: str, stack: set[str]) -> None:
        if node in visited or node not in chosen:
            return
        if node in stack:
            raise ValueError(f"цикл в DAG: {node}")
        stack.add(node)
        for dep in STEPS[node].deps:
            visit(dep, stack)
        stack.discard(node)
        visited.add(node)
        ordered.append(node)

    for step in sorted(steps):  # стабильность по имени
        visit(step, set())
    return ordered


# Сервисные шаги вне регулярного прогона (не входят в PIPELINE_STEPS пайплайна):
# их инвалидация от допущений не считается в C7.
SERVICE_STEPS = frozenset({"verify_chain", "eval"})


def steps_with_input_class(input_class: str) -> set[str]:
    """Шаги, читающие данный класс входов (основа invalidation_set)."""
    return {name for name, step in STEPS.items() if input_class in step.input_classes}


def invalidation_set(changed_inputs: str) -> set[str]:
    """Множество шагов, подлежащих пересчёту при изменении класса входов.

    'assumptions' → шаги с assumptions + все их потомки (C7: calc→decide→issue→dossier);
    'snapshots' → весь пайплайн.
    """
    if changed_inputs == "snapshots":
        return {name for name in STEPS if name not in SERVICE_STEPS}
    roots = steps_with_input_class(changed_inputs) - SERVICE_STEPS
    out: set[str] = set()
    for name in topological_order([n for n in STEPS if n not in SERVICE_STEPS]):
        if name in roots or any(dep in out for dep in STEPS[name].deps):
            out.add(name)
    return out


def is_assumption_sensitive(name: str) -> bool:
    """Шаг пересчитывается при смене исходных условий (цена/доля/год) — C7."""
    return "assumptions" in spec(name).input_classes


def deps_map() -> dict[str, tuple[str, ...]]:
    """Карта «шаг → прямые зависимости» (для старых вызовов topological_order/DEPS)."""
    return {name: step.deps for name, step in STEPS.items()}


DEPS = deps_map()
