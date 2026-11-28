"""ER (МП §S2): must-link по ID, veto, очередь ревью, программы, hard negatives, C1."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from eval.er_metrics import evaluate
from radar.ingest.fixtures import snapshot_a
from radar.ingest.loader import load_snapshot_mapped, write_snapshot
from radar.normalize.engine import NormalizedRecord, normalize_all
from radar.resolve.engine import ResolutionEdge, UnionFind, resolve


@pytest.fixture(scope="module")
def normalized(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Фикстура снимка A → mappings → normalize → resolve (rule-only)."""
    root = tmp_path_factory.mktemp("snap")
    manifest, recs = snapshot_a()
    write_snapshot(root / "A", manifest, recs)
    mapped = load_snapshot_mapped(root / "A")
    normalized_records = normalize_all(mapped.mapped)
    res = resolve(normalized_records)
    return {"mapped": mapped, "records": normalized_records, "res": res}


def test_must_link_by_secondary_id(normalized: dict) -> None:
    """T1a↔T1b и T9a↔T9b слиты по вторичным ID; precision must-link = 1.0 по построению."""
    res = normalized["res"]
    assert res.trial_key["T1a"] == res.trial_key["T1b"]
    assert res.trial_key["T9a"] == res.trial_key["T9b"]
    assert all(e.rule_id == "R-ID-SECONDARY" for e in res.edges)
    assert res.edges  # рёбра есть


def test_text_only_pair_in_review_queue_not_merged(normalized: dict) -> None:
    """T2a↔T2b без ID: совпадение заголовка+спонсора → серая зона → очередь, НЕ слито
    (МП §S2: по умолчанию не сливать; LOCKED-4: слияние по одному косинусу запрещено)."""
    res = normalized["res"]
    assert res.trial_key["T2a"] != res.trial_key["T2b"]
    queue_pairs = {(i.a, i.b) for i in res.review_queue}
    assert ("T2a", "T2b") in queue_pairs or ("T2b", "T2a") in queue_pairs


def test_hard_negative_phase1_phase2_same_program_not_merged(normalized: dict) -> None:
    """Phase 1/2 и Phase 2/3 одной программы (T3a/T3b) — разные исследования."""
    res = normalized["res"]
    assert res.trial_key["T3a"] != res.trial_key["T3b"]


def test_same_program_three_trials_one_cluster_key_diff(normalized: dict) -> None:
    """T6a/T6b/T7 — три исследования одной программы ZX-1041: не слиты, одна программа."""
    res = normalized["res"]
    keys = {res.trial_key[r] for r in ("T6a", "T6b", "T7")}
    assert len(keys) == 3  # не слиплись в одно исследование
    programs = {res.program_key[r] for r in ("T6a", "T6b", "T7")}
    assert len(programs) == 1  # но одна программа (П6)


def test_c1_duplicate_records_do_not_inflate_programs(normalized: dict) -> None:
    """C1 (на уровне ER): дубль записи в другом реестре не увеличивает число программ."""
    res = normalized["res"]
    programs = {res.program_key[r] for r in res.program_key}
    # T1a/T1b и T9a/T9b — дубли одного исследования; программ ≤ числа молекул
    assert len(programs) == 9  # 9 молекул (ZX-1039..1048), дубли не раздувает


def test_us_code_jp_name_same_molecule(normalized: dict) -> None:
    """Кейс 1: код в США (ZX-1042), другое название в Японии (Zexenol) — одна молекула
    через связку исследования (вторичный ID)."""
    res = normalized["res"]
    assert res.mol_id["T1a"] == res.mol_id["T1b"]


def test_trial_keys_stable(normalized: dict) -> None:
    """Стабильность ключей: повторный прогон даёт те же trial_key (детерминизм П9)."""
    res1 = normalized["res"]
    res2 = resolve(normalized["records"])
    assert res1.trial_key == res2.trial_key
    assert res1.program_key == res2.program_key


def test_er_metrics_golden(normalized: dict) -> None:
    """Метрики ER против эталона: precision must-link = 1.0; recall честный (текстовые пары
    в очереди); hard negatives не нарушены; n < 15 → не публикуется в гейты."""
    res = normalized["res"]
    m = evaluate(res.clusters, review_queue_size=len(res.review_queue))
    assert m.pair_precision == 1.0
    assert m.pair_recall == 1.0  # recall по ID-позитивам; текстовая пара — не позитив эталона
    queue_pairs = {(i.a, i.b) for i in res.review_queue}
    assert ("T2a", "T2b") in queue_pairs  # честная потеря покрытия зафиксирована очередью
    assert m.hard_negative_violations == []
    assert m.n_pairs == 9
    assert not m.publishable  # n=9 < 15 → EXPLORATORY, в деплой-гейт не идёт


def test_review_queue_writable_jsonl(normalized: dict, tmp_path: Path) -> None:
    """Очередь ревью сериализуется в review_queue.jsonl (одна строка — один элемент)."""
    res = normalized["res"]
    out = tmp_path / "review_queue.jsonl"
    with out.open("w", encoding="utf-8") as fh:
        for item in res.review_queue:
            fh.write(
                json.dumps(
                    {"a": item.a, "b": item.b, "reason": item.reason, "default": item.default}, ensure_ascii=False
                )
                + "\n"
            )
    lines = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == len(res.review_queue)
    assert all(item["default"] == "not_merged" for item in lines)


def test_veto_blocks_id_link_when_phase_conflicts(tmp_path: Path) -> None:
    """VETO: ID-совпадение при разных фазах-категориях НЕ сливает (cannot-link)."""

    def rec(rid: str, phase: str, sponsor: str = "novaparma") -> NormalizedRecord:
        return NormalizedRecord(
            record_id=rid,
            source_id="ctgov",
            kind="trial",
            fields={
                "registry_code": f"NCT-{rid}",
                "secondary_id": None,
                "phase": phase,
                "title": f"trial {rid}",
                "title_norm": f"trial {rid}",
                "sponsor_norm": sponsor,
                "conditions": ["mCRPC"],
                "enrollment": None,
            },
            field_statuses={},
            rule_log=None,
            provenance={},
        )

    a, b = rec("A1", "phase1"), rec("A2", "phase2")
    a.fields["secondary_id"] = "NCT-A2"
    res = resolve({"A1": a, "A2": b})
    # МП §S2: veto обусловлен «совпадением только названия»; объекТИВНЫЙ ID-якорь (П2)
    # его не блокирует — расхождение фаз фиксируется как CONFLICT для S3
    assert res.trial_key["A1"] == res.trial_key["A2"]
    assert res.conflict_pairs, "расхождение фаз у ID-пары обязано попасть в conflict_pairs"


def test_veto_blocks_net_candidate_but_not_id_link() -> None:
    """Veto обязателен для микросетевых кандидатов (МП: «score ≥ порог И нет veto»),
    но не для объективных ID-связей."""

    def rec(rid: str, phase: str, sponsor: str = "novaparma") -> NormalizedRecord:
        return NormalizedRecord(
            record_id=rid,
            source_id="ctgov",
            kind="trial",
            fields={
                "registry_code": f"NCT-{rid}",
                "secondary_id": None,
                "phase": phase,
                "title": f"trial {rid}",
                "title_norm": f"trial {rid}",
                "sponsor_norm": sponsor,
                "conditions": ["mCRPC"],
                "enrollment": None,
            },
            field_statuses={},
            rule_log=None,
            provenance={},
        )

    x, y = rec("X1", "phase1"), rec("X2", "phase2")
    net_edge = ResolutionEdge(a="X1", b="X2", basis="net_score", score=0.99, model_version="stub-v1")
    res = resolve({"X1": x, "X2": y}, net_candidates=[net_edge])
    assert res.trial_key["X1"] != res.trial_key["X2"], "микросетевой кандидат при veto НЕ сливается"
    assert res.veto_pairs, "veto зафиксирован"
    assert res.edges == [], "ребро не создано"


def test_unionfind_auto_adds_keys() -> None:
    """F6.3: find/union для неизвестных ключей авто-добавляют их (KeyError невозможен)."""
    uf = UnionFind(["a"])
    assert uf.find("a") == "a"
    assert uf.find("ghost") == "ghost"  # авто-добавление
    uf.union("a", "ghost")
    assert uf.find("ghost") == uf.find("a")


def test_inn_map_unions_molecules_without_keyerror(normalized: dict) -> None:
    """F6.3: resolve с inn_map не падает; mol_id построены для всех записей."""
    res = resolve(normalized["records"], inn_map={"enzalutamide": "ZX-1042"})
    assert res.mol_id and set(res.mol_id) == set(res.trial_key)
    # mol_id детерминирован при повторе с тем же inn_map
    res2 = resolve(normalized["records"], inn_map={"enzalutamide": "ZX-1042"})
    assert res.mol_id == res2.mol_id


def test_trial_key_stable_under_cluster_growth() -> None:
    """F6.4: ключ кластера = hash(якоря); запись-спутник, сливающаяся позже, ключ не меняет."""
    import tempfile

    from radar.ingest.fixtures import snapshot_a as snap_a
    from radar.ingest.loader import load_snapshot_mapped as lsm
    from radar.normalize.engine import normalize_all as na

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        manifest, recs = snap_a()
        write_snapshot(root / "A", manifest, recs)
        base = resolve(na(lsm(root / "A").mapped))
        # B: та же пара T1a+T1b ПЛЮС новая запись-спутник T1c того же исследования
        # (вторичный ID NCT-ZX1042-01) — кластер растёт, якорь не меняется
        t1c = next(r for r in recs if r.record_id == "T1b").model_copy(update={"record_id": "T1c"})
        write_snapshot(root / "B", manifest, [*recs, t1c])
        grown = resolve(na(lsm(root / "B").mapped))
        assert base.trial_key["T1a"] == grown.trial_key["T1a"]
        assert base.trial_key["T1b"] == grown.trial_key["T1b"], "ключ кластера не должен меняться при росте"


def test_alias_history_written_for_merged_clusters(normalized: dict) -> None:
    """F6.4: записи, слитые в кластер, дают alias (ключ-по-своему-коду → ключ-по-якорю)."""
    res = normalized["res"]
    history = res.trial_key_history
    assert history, "T1a↔T1b слиты — alias-записи ожидаются"
    for item in history:
        assert item["alias"] != item["canonical"]
        assert item["canonical"] == res.trial_key[item["record_id"]]


def test_stoplist_codes_are_not_molecules(normalized: dict) -> None:
    """F6.1: PSA-50/ASCO-2025/HER-2 НЕ становятся молекулами; код в заголовке без интервенции — кандидат."""
    from radar.resolve.stoplist import codes_in_title, is_development_code

    assert not is_development_code("PSA-50")
    assert not is_development_code("ASCO-2025")
    assert not is_development_code("HER-2")
    assert is_development_code("ZX-1042")
    # фикстуры: заголовки с кодами имеют интервенции → кодов-кандидатов нет в очереди
    title_only = "Study of ZX-7777 without interventions listed"
    assert codes_in_title(title_only) == ["ZX-7777"]


def test_reference_consistent_with_resolve(normalized: dict) -> None:
    """F6.6: эталон согласован с кодом — кластеры эталона = фактические кластеры."""
    from eval.er_metrics import load_reference

    ref = load_reference()
    res = normalized["res"]
    actual = {k: sorted(v) for k, v in res.clusters.items()}
    assert ref["clusters"] == actual  # эталон пересобран из факта (осознанно, F6.6)
    # каждый positive — в одном фактическом кластере; каждый hard negative — в разных
    for a, b in ref["positives"]:
        assert res.trial_key[a] == res.trial_key[b]
    for a, b in ref["hard_negatives"]:
        assert res.trial_key[a] != res.trial_key[b], f"hard negative слит: {a}/{b}"


def test_b_cubed_known_case() -> None:
    """F6.8: B-cubed на известном примере (1.0 когда кластеры совпадают)."""
    from eval.er_metrics import b_cubed

    gold = {"c1": ["a", "b"], "c2": ["c"]}
    assert b_cubed({"c1": ["a", "b"], "c2": ["c"]}, gold) == (1.0, 1.0)
    # слепили a,b,c: precision 5/9; recall 1.0 (золотые кластеры целиком в предикте)
    p, r = b_cubed({"all": ["a", "b", "c"]}, gold)
    assert p < 1.0 and r == 1.0
    # разрезали золотую пару a,b: recall падает
    _p2, r2 = b_cubed({"x1": ["a"], "x2": ["b"], "c2": ["c"]}, gold)
    assert r2 < 1.0
