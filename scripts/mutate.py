"""Мутационная проверка тестов (FIX F6.6/F9.2): сломал → тест обязан покраснеть.

Начинается с Волны 1 и накапливается: после каждой волны в реестр добавляются
мутации того кода, который волна ввела. Скрипт:

1. требует ЧИСТОЕ дерево (иначе откат не гарантирован);
2. применяет точечную замену exact-подстроки (old → new) в файле;
3. запускает указанный тест и ждёт ПАДЕНИЕ (RED);
4. откатывает файл через git checkout и ждёт ПРОХОД (GREEN).

Использование:
    uv run python scripts/mutate.py --list
    uv run python scripts/mutate.py f7-content-hash
    uv run python scripts/mutate.py --all
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Mutation:
    """Точечная поломка: exact-замена + тест, который обязан её поймать."""

    mutation_id: str
    issue: str  # канарейка/пункт FIX, который эта мутация проверяет
    file: str
    old: str
    new: str
    test: str  # селектор pytest
    wave: int  # с какой волны мутация в реестре


MUTATIONS: dict[str, Mutation] = {
    m.mutation_id: m
    for m in [
        Mutation(
            mutation_id="f7-content-hash",
            issue="F7.2 (ключ кэша по содержимому снимка)",
            file="radar/pipeline.py",
            old="digest = hashlib.sha256()\n    for path in sorted",
            new=(
                "return hashlib.sha256(snapshot_dir.name.encode()).hexdigest()\n"
                "    digest = hashlib.sha256()\n    for path in sorted"
            ),
            test="tests/e2e/test_pipeline.py::test_cache_depends_on_snapshot_content_not_name",
            wave=1,
        ),
        Mutation(
            mutation_id="c7-step-config",
            issue="C7 (цена инвалидирует только calc→decide)",
            file="radar/pipeline.py",
            old='"assumptions": _hash_path(assumptions),',
            new='"assumptions": "",',
            test="tests/e2e/test_pipeline.py::test_price_change_invalidates_only_calc_branch",
            wave=1,
        ),
        Mutation(
            mutation_id="f1-missing-snapshot",
            issue="F1 (несуществующий снимок → понятная ошибка)",
            file="radar/pipeline.py",
            old='raise PipelineError(f"снимок не найден',
            new=(
                "return direct  # мутация: молча вернуть несуществующий путь\n"
                '    raise PipelineError(f"снимок не найден'
            ),
            test="tests/e2e/test_pipeline.py::test_pipeline_missing_snapshot_fails",
            wave=1,
        ),
        Mutation(
            mutation_id="f8-mapping-many",
            issue="F8.2 (many/item_path: списки v2 не склеиваются и не теряются)",
            file="radar/ingest/loader.py",
            old="items = value if isinstance(value, list) else [value]",
            new="items = [value]",
            test="tests/ingest/test_mappings_v2.py::test_mapping_extracts_v2_fields",
            wave=2,
        ),
        Mutation(
            mutation_id="f2-classifier",
            issue="F2.1/C8 (классификатор разделов: новая I-фазная запись → «I фаза»)",
            file="radar/issue/events.py",
            old="if phase in PHASE1_CODES:\n        sections.append(SECTION_PHASE1)",
            new="sections.append(SECTION_PHASE2)",
            test="tests/canary/test_c8_new_phase1.py::test_c8_new_phase1_lands_in_section",
            wave=4,
        ),
        Mutation(
            mutation_id="f6-regex-merge",
            issue="F6.1 (стоп-лист: PSA-50/ASCO-2025 не молекулы)",
            file="radar/resolve/stoplist.py",
            old="return not any(pattern.match(candidate) for pattern in STOPLIST_PATTERNS)",
            new="return True",
            test="tests/resolve/test_engine.py::test_stoplist_codes_are_not_molecules",
            wave=3,
        ),
        Mutation(
            mutation_id="f5-blocked-rights",
            issue="F5-C (BLOCKED-права в приоритет-блоке: без обхода → DEPRIORITIZE)",
            file="radar/decide/engine.py",
            old="if inp.rights_status is RightsStatus.BLOCKED and inp.rights_owner_available is not True:",
            new="if False and inp.rights_status is RightsStatus.BLOCKED:",
            test="tests/decide/test_engine.py::test_blocked_never_gives_high_actions",
            wave=2,
        ),
        Mutation(
            mutation_id="f7-code-hash",
            issue="F7.2 (хэш кода шага различает шаги — иначе кэш слеп к правкам кода)",
            file="radar/pipeline.py",
            old="return digest.hexdigest()\n\n\n@dataclass\nclass _StepRun:",
            new='return "const"\n\n\n@dataclass\nclass _StepRun:',
            test="tests/e2e/test_pipeline.py::test_step_code_hash_distinguishes_steps",
            wave=2,
        ),
        Mutation(
            mutation_id="f4-word-boundary",
            issue="F4.2 (границы слов: mCRPC не внутри nmCRPC)",
            file="radar/cohort/text.py",
            old=r"""return re.compile(rf"(?<![\w-]){re.escape(term)}{suffix}(?![\w-])", re.IGNORECASE | re.UNICODE)""",
            new=r"""return re.compile(rf"{re.escape(term)}{suffix}", re.IGNORECASE | re.UNICODE)""",
            test="tests/cohort/test_extractor_v2.py::test_word_boundary_hyphen_prefix_not_a_match",
            wave=2,
        ),
        Mutation(
            mutation_id="f2-grounding",
            issue="П7 (grounding: число текста вне фактов отклоняет рендер досье)",
            file="radar/issue/grounding.py",
            old="ok=not ungrounded,",
            new="ok=True,",
            test="tests/e2e/test_full_acceptance.py::test_render_rejects_number_outside_facts",
            wave=4,
        ),
        Mutation(
            mutation_id="f8-plugin-isolation",
            issue="МП §8 (упавший плагин не валит пайплайн: unavailable, не исключение)",
            file="radar/plugins/loader.py",
            old="except Exception as exc:\n            results.append(",
            new="except ZeroDivisionError as exc:\n            results.append(",
            test="tests/plugins/test_enrich_step.py::test_failing_plugin_is_unavailable_not_fatal",
            wave=7,
        ),
        Mutation(
            mutation_id="f7-snapshot-key",
            issue="ADR-0014 (снапшот знаний в ключе кэша: его смена пересчитывает enrich-ветку)",
            file="radar/pipeline.py",
            old='"knowledge_snapshot": knowledge_snapshot_digest(),',
            new='"knowledge_snapshot": "",',
            test="tests/plugins/test_enrich_step.py::test_snapshot_swap_recomputes_only_enrich_branch",
            wave=7,
        ),
        Mutation(
            mutation_id="c1-merge",
            issue="C1 (must-link по вторичному ID: дубль не раздувает программы)",
            file="radar/resolve/engine.py",
            old="if sec and sec in by_code and by_code[sec] != rid:",
            new="if sec and sec in by_code and by_code[sec] == rid:",
            test="tests/canary/test_canaries_full.py::test_c1_duplicate_does_not_inflate",
            wave=5,
        ),
        Mutation(
            mutation_id="c2-duplicate-cohort",
            issue="C2 (пересечение когорт: дубль подгруппы — ошибка, не удвоение)",
            file="radar/cohort/algebra.py",
            old='raise ValueError(f"пересечение листьев: подгруппа {sg.name} дублируется")',
            new="seen_markers.add(sg.name)",
            test="tests/canary/test_canaries_full.py::test_c2_nested_cohort_no_growth",
            wave=5,
        ),
        Mutation(
            mutation_id="c3-future-filter",
            issue="C3 (point-in-time: ingest_date > as_of не влияет на срез)",
            file="radar/ingest/loader.py",
            old="if not backfilled and prov.ingest_date > as_of:\n            future = True",
            new="if False:\n            future = True",
            test="tests/canary/test_canaries_full.py::test_c3_future_ingest_does_not_change_hashes",
            wave=5,
        ),
        Mutation(
            mutation_id="c4-negative",
            issue="C4 (терминация/отзыв → строго ниже, R-negative-outcome)",
            file="radar/decide/engine.py",
            old="if inp.reg_event_negative:",
            new="if False and inp.reg_event_negative:",
            test="tests/canary/test_canaries_full.py::test_c4_negative_outcome_deprioritizes",
            wave=5,
        ),
        Mutation(
            mutation_id="c5-unavailable",
            issue="C5 (недоступный источник виден в выпуске и досье)",
            file="radar/pipeline_steps.py",
            old='unavailable_sources=list(side["unavailable_sources"])',
            new="unavailable_sources=[]",
            test="tests/canary/test_canaries_full.py::test_c5_unavailable_source_visible",
            wave=5,
        ),
        Mutation(
            mutation_id="c7-price-branch",
            issue="C7 (смена цены пересчитывает ровно calc-ветку)",
            file="radar/pipeline.py",
            old='"assumptions": _hash_path(assumptions),',
            new='"assumptions": "",',
            test="tests/canary/test_canaries_full.py::test_c7_price_change_recomputes_exactly_calc_branch",
            wave=5,
        ),
        Mutation(
            mutation_id="c9-unresolved",
            issue="C9 (безымянные записи — unresolved, не программы)",
            file="radar/resolve/engine.py",
            old='unresolved.append({"record_id": rid, "reason": "молекула не определена (нет интервенций/кода)"})',
            new="pass  # мутация: безымянные теряются молча",
            test="tests/canary/test_canaries_full.py::test_c9_unnamed_records_do_not_inflate_programs",
            wave=5,
        ),
        Mutation(
            mutation_id="c10-launch-year",
            issue="C10 (год запуска за горизонтом обнуляет horizon_total и меняет действие)",
            file="radar/calc/engine.py",
            old="        packs_year = packs_calendar_view(\n",
            new="        packs_year = ZERO  # мутация\n        _unused = packs_calendar_view(\n",
            test="tests/canary/test_canaries_full.py::test_c10_launch_year_changes_horizon_and_action",
            wave=5,
        ),
        Mutation(
            mutation_id="f6-unstable-key",
            issue="F6.4 (ключ кластера стабилен при росте — по якорю, не по составу)",
            file="radar/resolve/engine.py",
            old='key = "t-" + sha256_hex(anchor_code)[:16]',
            new=(
                'codes_sorted = sorted(str(records[r].fields.get("registry_code") or r) for r in rids)\n'
                '        key = "t-" + sha256_hex("|".join(codes_sorted))[:16]'
            ),
            test="tests/resolve/test_engine.py::test_trial_key_stable_under_cluster_growth",
            wave=3,
        ),
        Mutation(
            mutation_id="m-novelty",
            issue="C19/M7 (мишень вне портфеля A помечается, а не теряется)",
            file="radar/issue/novelty.py",
            old="new_targets = sorted(set(genes) - portfolio) if genes else []",
            new="new_targets = []",
            test="tests/canary/test_canaries_mechanism.py::test_c19_novelty_flags_new_target_and_class",
            wave=9,
        ),
        Mutation(
            mutation_id="m-verified",
            issue="C12 (unverified-правило не даёт высокого действия)",
            file="radar/pipeline_steps.py",
            old='rules_verified=(all(rule.get("verified_by") for rule in mech_rules) if mech_rules else None),',
            new="rules_verified=True,",
            test="tests/canary/test_canaries_mechanism.py::test_c12_unverified_rule_caps_watch",
            wave=8,
        ),
        Mutation(
            mutation_id="m-crowding-records",
            issue="C14 (записи одной программы не растят crowding)",
            file="radar/mechanism/crowding.py",
            old="phases.setdefault(program, set()).add(phase)",
            new='phases.setdefault(f"{program}:{rid}", set()).add(phase)',
            test="tests/canary/test_canaries_mechanism.py::test_c14_duplicate_records_do_not_grow_crowding",
            wave=8,
        ),
        Mutation(
            mutation_id="m-eligible-default",
            issue="C17 (нет численности → not_defined, не учебный eligible)",
            file="radar/calc/engine.py",
            old="if cohort_size_missing:",
            new="if False and cohort_size_missing:",
            test="tests/canary/test_canaries_mechanism.py::test_c17_missing_cohort_size_is_not_defined",
            wave=8,
        ),
        Mutation(
            mutation_id="m-skip-exclusion",
            issue="F4.1/C15 (exclusion-биомаркер не становится признаком когорты)",
            file="radar/cohort/extractor.py",
            old='if in_exclusion or any(span.section == "exclusion" for _k, span in neg):',
            new='if False and (in_exclusion or any(span.section == "exclusion" for _k, span in neg)):',
            test="tests/cohort/test_extractor_v2.py::test_sections_only_inclusion_for_traits",
            wave=8,
        ),
        Mutation(
            mutation_id="m-prevalence-source",
            issue="C13 (known prevalence без citation отвергается)",
            file="radar/mechanism/snapshot.py",
            old='if not (entry.get("source") or {}).get("citation"):',
            new="if False:",
            test="tests/canary/test_canaries_mechanism.py::test_c13_prevalence_requires_citation",
            wave=8,
        ),
        Mutation(
            mutation_id="m-mechanism-cache",
            issue="C16 (смена снапшота инвалидирует mechanism)",
            file="radar/orchestrator/graph.py",
            old="    return out\n\n\ndef is_assumption_sensitive",
            new='    out.discard("mechanism")\n    return out\n\n\ndef is_assumption_sensitive',
            test="tests/canary/test_canaries_mechanism.py::test_c16_snapshot_change_invalidates_mechanism",
            wave=8,
        ),
    ]
}


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["/usr/bin/git", *args], cwd=ROOT, capture_output=True, text=True, check=check
    )


def _require_clean_target(file: str) -> None:
    """Мутируемый файл обязан быть чистым (индекс и рабочее дерево).

    Откат делается `git checkout -- file`, поэтому чужие незакоммиченные правки
    в ДРУГИХ файлах не мешают и не затираются.
    """
    staged = _git("diff", "--cached", "--quiet", "--", file, check=False).returncode
    worktree = _git("diff", "--quiet", "--", file, check=False).returncode
    if staged != 0 or worktree != 0:
        print(f"FAIL: {file} изменён — откат не гарантирован. Закоммить правки этого файла.")
        raise SystemExit(2)


def _run_pytest(selector: str) -> int:
    return subprocess.run(  # noqa: S603 — uv запускается из PATH
        [shutil.which("uv") or "uv", "run", "pytest", selector, "-q", "-x"], cwd=ROOT, check=False
    ).returncode


def verify(mutation: Mutation) -> bool:
    """RED с мутацией → GREEN после отката. Возвращает успех проверки."""
    _require_clean_target(mutation.file)
    path = ROOT / mutation.file
    original = path.read_text(encoding="utf-8")
    if original.count(mutation.old) != 1:
        print(f"FAIL[{mutation.mutation_id}]: подстрока для замены не найдена однозначно в {mutation.file}")
        return False
    try:
        path.write_text(original.replace(mutation.old, mutation.new, 1), encoding="utf-8")
        red = _run_pytest(mutation.test)
        if red == 0:
            print(f"FAIL[{mutation.mutation_id}]: тест {mutation.test} НЕ покраснел — мутация не поймана")
            return False
        print(f"  RED ok: {mutation.test} упал как должен")
    finally:
        _git("checkout", "--", mutation.file)
    green = _run_pytest(mutation.test)
    if green != 0:
        print(f"FAIL[{mutation.mutation_id}]: после отката тест {mutation.test} не позеленел")
        return False
    print(f"  GREEN ok: {mutation.test} прошёл после отката")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Мутационная проверка канареек")
    parser.add_argument("mutation_id", nargs="?", help="id мутации")
    parser.add_argument("--list", action="store_true", help="список мутаций")
    parser.add_argument("--all", action="store_true", help="все мутации (волна ≤ MAX_WAVE)")
    parser.add_argument("--max-wave", type=int, default=1, help="проверять мутации до этой волны")
    args = parser.parse_args()

    if args.list or not (args.mutation_id or args.all):
        for m in sorted(MUTATIONS.values(), key=lambda x: (x.wave, x.mutation_id)):
            print(f"  [{m.wave}] {m.mutation_id}: {m.issue} → {m.test}")
        return 0

    selected = [m for m in MUTATIONS.values() if m.wave <= args.max_wave] if args.all else [MUTATIONS[args.mutation_id]]
    results = {m.mutation_id: verify(m) for m in sorted(selected, key=lambda x: x.mutation_id)}
    for mutation_id, ok in results.items():
        print(f"{'PASS' if ok else 'FAIL'}: {mutation_id}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
