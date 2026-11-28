"""Когорты (МП §S3, §S4): rule-LF, offset-провенанс, CONFLICT-валидаторы, алгебра листьев."""

from __future__ import annotations

from decimal import Decimal

import pytest
from contracts.base import FieldStatus
from hypothesis import given
from hypothesis import strategies as st
from radar.cohort.algebra import CohortNode, SubgroupDecl, disjoint_leaves, intersect, leaf_share, subtract
from radar.cohort.extractor import extract_cohort, load_lexicon

from tests.conftest import make_provenance

PROV = [make_provenance()]


def test_extract_mcrpc_brca() -> None:
    """Кейс 7 фикстур: mCRPC после ARPI с BRCA1/2 — все ключевые поля KNOWN."""
    text = "Confirmed pathogenic BRCA1/2 variant; mCRPC after progression on ARPI; prior docetaxel"
    ex = extract_cohort(text, cohort_key_seed="t7", provenance=PROV)
    ds = ex.cohort.disease_state
    assert ds.status is FieldStatus.KNOWN and ds.value == "mcrpc"
    assert ex.cohort.line_of_therapy.status is FieldStatus.KNOWN
    assert ex.cohort.line_of_therapy.value in ("after_arpi", "after_taxane")
    brca = ex.cohort.biomarkers["brca1_2"]
    assert brca.status is FieldStatus.KNOWN
    # offset-провенанс: BRCA найден в тексте по смещению (не «на весь документ»)
    assert ex.spans
    assert all(s.offset >= 0 for s in ex.spans)
    assert any("BRCA" in s.text for s in ex.spans)


def test_offset_provenance_points_at_fragment() -> None:
    """Провенанс привязан к ФРАГМЕНТУ текста с офсетом (МП §S3)."""
    text = "Patients with mCRPC are eligible. Prior abiraterone allowed."
    ex = extract_cohort(text, cohort_key_seed="x", provenance=PROV)
    mcrpc_span = next(s for s in ex.spans if s.text.lower() == "mcrpc")
    assert text[mcrpc_span.offset : mcrpc_span.offset + 5].lower() == "mcrpc"
    abi_span = next(s for s in ex.spans if "abiraterone" in s.text.lower())
    assert text[abi_span.offset :].lower().startswith("abiraterone")


def test_conflict_mhspc_after_arpi() -> None:
    """Валидатор: mHSPC + «после прогрессии на ARPI» → CONFLICT (МП §S3)."""
    text = "mHSPC patients after progression on ARPI"
    ex = extract_cohort(text, cohort_key_seed="bad", provenance=PROV)
    assert any("disease_state×line_of_therapy" in c for c in ex.conflict_fields)


def test_conflict_mcrpc_hormone_sensitive() -> None:
    """Противоречивый текст не «разрешается» молча: CONFLICT виден (F4.4/валидаторы)."""
    text = "castration-resistant metastatic disease, hormone-sensitive"
    ex = extract_cohort(text, cohort_key_seed="bad2", provenance=PROV)
    # «hormone-sensitive» + «castration-resistant» — разные значения одного поля:
    # фиксируем CONFLICT поля либо валидатор mCRPC×sensitive; тихого выбора нет.
    assert "hormone_sensitivity" in ex.conflict_fields or any(
        "hormone_sensitivity×disease_state" in c for c in ex.conflict_fields
    )


def test_unknown_fields_visible_not_guessed() -> None:
    """Где правила молчат → UNKNOWN (легальный результат, МП П3)."""
    text = "Advanced prostate cancer patients welcome"  # ни одного термина таксономии
    ex = extract_cohort(text, cohort_key_seed="unk", provenance=PROV)
    assert "disease_state" in ex.unknown_fields
    assert ex.cohort.disease_state.status is FieldStatus.UNKNOWN


def test_ru_terms_recognized() -> None:
    text = "МКРРПЖ после доцетаксела; патогенный вариант BRCA1/2"
    ex = extract_cohort(text, cohort_key_seed="ru", provenance=PROV)
    assert ex.cohort.disease_state.value == "mcrpc"
    assert ex.cohort.biomarkers["brca1_2"].status is FieldStatus.KNOWN


# ---------- алгебра когорт ----------


def _node(name: str, features: set[str], pop: int | None) -> CohortNode:
    return CohortNode(name=name, features=frozenset(features), population=pop)


DECL: list[SubgroupDecl] = [
    SubgroupDecl(node=_node("BRCA+", {"brca"}, 200), relation="mutually_exclusive_with"),
    SubgroupDecl(node=_node("HRR−", {"hrr_neg"}, 300), relation="mutually_exclusive_with"),
]


def test_parent_leaves_invariant() -> None:
    """МП §S4: сумма листьев ≤ родитель (отношения объявлены — листья точны)."""
    parent = _node("mCRPC", {"mcrpc", "prostate"}, 1000)
    sub1 = _node("BRCA+", {"brca"}, 200)
    sub2 = _node("HRR−", {"hrr_neg"}, 300)
    res = disjoint_leaves(parent, [sub1, sub2], DECL)
    assert res.leaves_total is not None
    assert res.leaves_total <= parent.population
    assert len(res.leaves) == 3  # 2 листа + остаток
    assert res.mode == "exact"


def test_leaves_disjoint_by_features() -> None:
    """Листья попарно НЕпересекающиеся по признакам (добавленный признак подгруппы)."""
    parent = _node("mCRPC", {"mcrpc"}, 500)
    s1 = _node("BRCA+", {"brca"}, 100)
    s2 = _node("MSI-H", {"msi"}, 50)
    res = disjoint_leaves(parent, [s1, s2], DECL)
    feature_sets = [tuple(sorted(leaf.features)) for leaf in res.leaves]
    assert len(set(feature_sets)) == len(feature_sets)


def test_unknown_population_not_zero() -> None:
    """Нет численности → «не определено» + перечень входов, НЕ ноль (МП §S4)."""
    parent = _node("mCRPC", {"mcrpc"}, None)
    s1 = _node("BRCA+", {"brca"}, None)
    res = disjoint_leaves(parent, [s1], [SubgroupDecl(node=s1, relation="subset_of")])
    assert not res.defined
    inputs = res.undefined_inputs
    assert inputs  # перечень недостающих входов
    assert res.leaves_total is None


def test_duplicate_subgroup_raises() -> None:
    """Дубликат подгруппы не раздувает листья (пересечение когорт не растёт, C2-подготовка)."""
    parent = _node("mCRPC", {"mcrpc"}, 500)
    s1 = _node("BRCA+", {"brca"}, 100)
    with pytest.raises(ValueError, match="дублируется"):
        disjoint_leaves(parent, [s1, _node("BRCA+", {"brca"}, 50)], DECL)


def test_intersect_unknown_stays_unknown() -> None:
    a = _node("A", {"f1"}, None)
    b = _node("B", {"f1"}, 100)
    res = intersect(a, b)
    assert res.population is None  # UNKNOWN не превращается в 0


def test_subtract_marks_exclusion() -> None:
    """Вычитание = дополнение в рамках родителя с маркером (МП §S4)."""
    a = _node("mCRPC", {"mcrpc"}, 500)
    b = _node("BRCA+", {"brca"}, 100)
    res = subtract(a, b)
    assert "−BRCA+" in res.features
    assert res.population == 400
    unknown = _node("X", {"f"}, None)
    assert subtract(a, unknown).population is None  # UNKNOWN не превращается в 0


def test_leaf_share_decimal() -> None:
    leaf = _node("L", {"f1"}, 200)
    assert leaf_share(leaf, 1000) == Decimal("0.2")


def test_hypothesis_sum_leaves_le_parent() -> None:
    """Property-тест (hypothesis, МП §S4): произвольные наборы подкогорт — сумма ≤ родитель."""

    @given(
        parent_pop=st.integers(min_value=0, max_value=10_000),
        sub_pops=st.lists(st.integers(min_value=0, max_value=5_000), min_size=1, max_size=5),
    )  # hypothesis: произвольные наборы
    def run(parent_pop: int, sub_pops: list[int]) -> None:
        parent = _node("P", {"p"}, parent_pop)
        subs = [_node(f"S{i}", {f"f{i}"}, pop) for i, pop in enumerate(sub_pops)]
        res = disjoint_leaves(parent, subs)
        if res.leaves_total is not None:
            assert res.leaves_total <= parent_pop

    run()


def test_lexicon_loads_with_review_flag() -> None:
    lex = load_lexicon()
    assert lex["meta"]["review_status"] == "TODO_HUMAN"
    assert "mcrpc" in lex["disease_state"]
