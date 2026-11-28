"""Нормализация (МП §S1): таблицы, журнал, идемпотентность, UNKNOWN, совмещённые фазы."""

from __future__ import annotations

from radar.normalize.engine import (
    RuleLog,
    _norm_sponsor,
    load_table,
    normalize_int,
    normalize_phase,
    normalize_record,
    normalize_status,
)


def _log() -> RuleLog:
    return RuleLog()


def test_combined_phases_preserved() -> None:
    """Совмещённые фазы 1/2 и 2/3 сохраняются, не схлопываются (КС слайд 10)."""
    tables = {"phase": load_table("phase")}
    v1, u1 = normalize_phase("1/2", "ctgov", tables, _log())
    v2, u2 = normalize_phase("2/3", "ctgov", tables, _log())
    assert (v1, u1) == ("phase1_2", False)
    assert (v2, u2) == ("phase2_3", False)


def test_unknown_phase_not_guessed() -> None:
    """Незнакомое значение → UNKNOWN, не угадывается (МП §S1)."""
    v, unknown = normalize_phase("phase 5", "ctgov", {"phase": load_table("phase")}, _log())
    assert v is None and unknown


def test_unknown_status_not_guessed() -> None:
    v, unknown = normalize_status("temporarily paused", "ctgov", {"status": load_table("status")}, _log())
    assert v is None and unknown


def test_status_by_registry_synonyms() -> None:
    tables = {"status": load_table("status")}
    assert normalize_status("not yet recruiting", "ctgov", tables, _log())[0] == "planned"
    assert normalize_status("enrolling by invitation", "ctgov", tables, _log())[0] == "recruiting"


def test_int_coercion_rejects_zero_guess() -> None:
    """Битое число → UNKNOWN; не превращаем в 0 (МП §S4: нет данных ≠ 0)."""
    v, unknown = normalize_int("abc", "enrollment", _log())
    assert v is None and unknown
    v2, unknown2 = normalize_int("  600 ", "enrollment", _log())
    assert v2 == 600 and not unknown2


def test_record_normalization_idempotent() -> None:
    """Идемпотентность: повторная нормализация не меняет результат (МП §S1)."""
    mapped = {
        "record_id": "X",
        "source_id": "ctgov",
        "kind": "trial",
        "registry_code": "NCT-1",
        "title": "ZX-1000 phase 1/2",
        "phase": "1/2",
        "status": "Recruiting",
        "sponsor": "NovaParma, Inc",
        "conditions": ["mCRPC"],
        "provenance": {},
    }
    n1 = normalize_record(mapped)
    mapped2 = dict(mapped)
    mapped2.update(n1.fields)
    mapped2["phase"] = n1.fields["phase"]  # type: ignore[union-attr]
    mapped2["status"] = str(n1.fields["status"]).title()  # регистр не важен
    n2 = normalize_record(mapped2)
    assert n1.fields["phase"] == n2.fields["phase"]
    assert n1.fields["status"] == n2.fields["status"]
    assert n1.fields["title_norm"] == n2.fields["title_norm"]
    assert n1.fields["sponsor_norm"] == n2.fields["sponsor_norm"]


def test_rule_log_records_transformations() -> None:
    """Журнал (rule_id, input, output) обязателен для объяснимости (МП §S1)."""
    log = _log()
    normalize_phase("1/2", "ctgov", {"phase": load_table("phase")}, log)
    assert log.entries[0]["rule_id"] == "phase.ctgov"
    assert log.entries[0]["input"] == "1/2"
    assert log.entries[0]["output"] == "phase1_2"


def test_tables_exist_for_all_trial_sources() -> None:
    for src in ("ctgov", "jrct", "jprn", "cde", "chictr"):
        assert src in load_table("phase"), src
        assert src in load_table("status"), src


def test_v2_phase_list_to_combined_code() -> None:
    """F8.2: список фаз API v2 → совмещённый код по набору (не строка списка)."""
    tables = {"phase": load_table("phase")}
    assert normalize_phase(["PHASE1", "PHASE2"], "ctgov", tables, _log()) == ("phase1_2", False)
    assert normalize_phase(["PHASE2", "PHASE3"], "ctgov", tables, _log()) == ("phase2_3", False)
    assert normalize_phase(["PHASE3"], "ctgov", tables, _log()) == ("phase3", False)
    # неизвестная комбинация — UNKNOWN, а не догадка
    v, unknown = normalize_phase(["PHASE1", "PHASE3"], "ctgov", tables, _log())
    assert v is None and unknown


def test_v2_status_enums_with_underscores() -> None:
    """F8.2: ACTIVE_NOT_RECRUITING и подобные enums v2 распознаются."""
    tables = {"status": load_table("status")}
    assert normalize_status("ACTIVE_NOT_RECRUITING", "ctgov", tables, _log())[0] == "active"
    assert normalize_status("NOT_YET_RECRUITING", "ctgov", tables, _log())[0] == "planned"
    assert normalize_status("ENROLLING_BY_INVITATION", "ctgov", tables, _log())[0] == "recruiting"


def test_vocabulary_carries_verified_and_source_ref() -> None:
    """F8.2: словарь знает, проверен ли он и по какому источнику."""
    from radar.normalize.engine import load_vocabularies

    vocab = load_vocabularies("phase")["ctgov"]
    assert vocab.verified is False  # живой API не проверялся
    assert vocab.source_ref and "CT.gov" in vocab.source_ref


def test_nfkc_normalizes_fullwidth_text() -> None:
    """F8.2: NFKC — полноширинные формы приводятся к обычным (ＺＸ－１０４２ → ZX-1042)."""
    rec = normalize_record(
        {
            "record_id": "X",
            "source_id": "ctgov",
            "kind": "trial",
            "title": "ＺＸ－１０４２ ｔｒｉａｌ",
            "phase": "2",
            "status": "recruiting",
            "enrollment": 10,
        }
    )
    assert "Ｚ" not in rec.fields["title"]
    assert "zx" in rec.fields["title_norm"]
    assert rec.field_statuses["title"] == "known"
    assert rec.field_statuses["sponsor"] == "unknown"  # поля нет — честный UNKNOWN
    assert rec.vocabulary_refs["phase"]
    assert "phase" in rec.vocabulary_unverified


def test_sponsor_legal_suffixes_stripped() -> None:
    """F6.7: юридические суффиксы и точки снимаются; алиасы канонизируют имена."""
    assert _norm_sponsor("Pfizer Inc.") == _norm_sponsor("pfizer")
    assert _norm_sponsor("Novartis Pharma AG") == _norm_sponsor("Novartis")
    assert _norm_sponsor("Janssen Pharmaceutica") == _norm_sponsor("Johnson & Johnson")
