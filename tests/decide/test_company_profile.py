"""Профиль компании из записи открытия (W2-4): FACT/ASSUMPTION, таймкоды, загрузчик."""

from __future__ import annotations

from decimal import Decimal

from contracts.entities import RightsStatus
from contracts.enums import Comparable, RecommendationAction
from radar.decide.engine import (
    DecisionInput,
    decide,
    load_company_profile,
    load_rules_config,
)

RULES = load_rules_config()


def test_every_claim_has_source_and_timecode() -> None:
    """Каждое утверждение профиля несёт источник и таймкод записи."""
    import yaml
    from radar.paths import config_dir

    data = yaml.safe_load((config_dir() / "company_profile.yml").read_text(encoding="utf-8"))
    claims = data["claims"]
    assert len(claims) >= 5  # профиль раскрыт блоком утверждений, не одной строкой
    for claim in claims:
        assert claim["source"] and claim["timecode"]
        assert claim["kind"] in ("FACT", "ASSUMPTION")


def test_fact_requires_verbatim_quote() -> None:
    """FACT без дословной цитаты — ошибка конфига (правило FIX)."""
    import yaml
    from radar.paths import config_dir

    data = yaml.safe_load((config_dir() / "company_profile.yml").read_text(encoding="utf-8"))
    facts = [c for c in data["claims"] if c["kind"] == "FACT"]
    assert facts, "в профиле должен быть хотя бы один FACT (приоритет — онкология)"
    for claim in facts:
        assert claim["verbatim_quote"]


def test_loaded_profile_feeds_decider() -> None:
    """Загруженный профиль делает DEVELOP достижимым для модальности из профиля."""
    profile = load_company_profile()
    assert profile.known
    assert "small_molecule" in profile.modalities_develop
    # киназные/PARP-ингибиторы — малые молекулы: разработка заявлена
    from tests.decide.test_engine import demand

    d = decide(
        DecisionInput(
            program_key="p-x",
            cohort_key="c-x",
            demand=demand(),
            evidence_comparable=Comparable.YES,
            evidence_grade="A",
            rights_status=RightsStatus.KNOWN,
            scenario_revenues={"pessimistic": Decimal("1"), "base": Decimal("1"), "optimistic": Decimal("1")},
            modality="small_molecule",
            company_profile=profile,
            rules_verified=True,
            mechanism_status="ok",
        ),
        RULES,
    )
    assert d.action is RecommendationAction.DEVELOP
    assert not d.limited_by_unknown_profile
