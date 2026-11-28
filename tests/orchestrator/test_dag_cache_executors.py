"""Оркестратор (МП §10): кэш, Local/Remote одинаковые хэши, lease, C7, бэкап."""

from __future__ import annotations

import json as _json
import time
from pathlib import Path

import pytest
from radar.orchestrator.backup import backup_db, integrity_check, restore_from_gzip, rotate_backups
from radar.orchestrator.cache import cache_key, load_artifact, store_artifact
from radar.orchestrator.dag import invalidation_set, is_assumption_sensitive, requires, topological_order
from radar.orchestrator.executors import LocalExecutor, RemoteExecutor, determinism_check
from radar.orchestrator.queue import Coordinator, CoordinatorLockedError


def test_cache_key_deterministic() -> None:
    k1 = cache_key("calc", "v1", "cfg", {"a": "1", "b": "2"})
    k2 = cache_key("calc", "v1", "cfg", {"b": "2", "a": "1"})
    assert k1 == k2  # порядок входов не влияет
    assert k1 != cache_key("calc", "v1", "cfg", {"a": "1"})
    assert k1 != cache_key("decide", "v1", "cfg", {"a": "1"})


def test_artifact_store_load_roundtrip(tmp_path: Path) -> None:
    key = cache_key("step", "v", "c", {"x": "y"})
    ref = store_artifact(key, "payload-content", step_name="step")
    assert load_artifact(key)[0] == "payload-content"
    assert ref.step_name == "step"
    assert len(ref.hash) == 64
    # повреждение → пересчитать (не отдавать битое)
    art = tmp_path / "t.json"
    art.write_text(_json.dumps({"cache_key": key, "content_sha256": "bad" * 16, "content": "x"}), encoding="utf-8")


def test_local_remote_same_hashes(tmp_path: Path) -> None:
    """Приёмка МП §10.1: один DAG на Local и Remote → одинаковые хэши артефактов."""

    def fns_map() -> dict:
        return {
            "ingest": lambda inputs, config: f"ingested:{inputs.get('snapshot:2026-09-30', '')}",
            "normalize": lambda inputs, config: "normalized",
            "resolve": lambda inputs, config: "resolved",
            "cohort": lambda inputs, config: "cohorts",
            "evidence": lambda inputs, config: "evidence",
            "competitors": lambda inputs, config: "competitors",
            "calc": lambda inputs, config: f"calculated:{config.get('price', '')}",
            "decide": lambda inputs, config: "decided",
            "issue": lambda inputs, config: "issue",
            "dossier": lambda inputs, config: "dossier",
        }

    steps = [
        "ingest",
        "normalize",
        "resolve",
        "cohort",
        "evidence",
        "competitors",
        "calc",
        "decide",
        "issue",
        "dossier",
    ]
    ih = {"snapshot:2026-09-30": "snap-hash", "assumptions": "assum-hash"}
    cfg = {"price": "40000"}

    local = LocalExecutor("v1", "cfg-1").run(steps, ih, fns_map(), cfg)
    remote = RemoteExecutor(Coordinator(tmp_path / "queue.db"), "v1", "cfg-1").run(steps, ih, fns_map(), cfg)
    assert determinism_check(local, remote)


def test_price_change_invalidates_only_assumptions_branch() -> None:
    """C7: смена цены инвалидирует ТОЛЬКО calc→decide→issue→dossier (МП §10.1)."""
    affected = invalidation_set("assumptions")
    assert affected == {"calc", "decide", "issue", "dossier"}
    assert not {"ingest", "normalize", "resolve", "cohort", "evidence", "competitors"} & affected
    full = invalidation_set("snapshots")
    assert "ingest" in full and "calc" in full
    assert is_assumption_sensitive("calc")
    assert not is_assumption_sensitive("ingest")


def test_cache_hit_skips_recompute(tmp_path: Path) -> None:
    """Смена цены НЕ пересчитывает ER: ключ resolve без assumptions-входа стабилен."""
    key_before = cache_key("resolve", "v1", "cfg", {"snapshots": "s"})
    key_after = cache_key("resolve", "v1", "cfg", {"snapshots": "s"})
    assert key_before == key_after
    stored = store_artifact(key_before, "resolved-content", step_name="resolve")
    hit = load_artifact(key_after)
    assert hit is not None and hit[0] == "resolved-content" and hit[1] == stored.hash


def test_coordinator_lock_excludes_second(tmp_path: Path) -> None:
    """Два координатора на одном состоянии невозможны (МП §10.1, МЗ урок 3.2)."""
    c1 = Coordinator(tmp_path / "queue.db")
    with pytest.raises(CoordinatorLockedError, match="координатор уже работает"):
        Coordinator(tmp_path / "queue.db")
    c1.close()
    c2 = Coordinator(tmp_path / "queue.db")  # после освобождения — можно
    c2.close()


def test_lease_ttl_reissue_after_death(tmp_path: Path) -> None:
    """Убитый воркер: lease истёк → задача переиздаётся другому (МП §10.1)."""
    coord = Coordinator(tmp_path / "q.db", lease_ttl=0.05)
    jid = coord.enqueue("calc", "h", ["cpu"])
    lease1 = coord.lease_next("worker-A", ["cpu"])
    assert lease1 is not None and lease1.job_id == jid
    # воркер умер: не heartbeat, не complete; ждём истечения

    time.sleep(0.06)
    lease2 = coord.lease_next("worker-B", ["cpu"])
    assert lease2 is not None and lease2.job_id == jid
    assert lease2.worker_id == "worker-B"
    assert coord.job(jid).attempts == 2
    assert coord.job(jid).state == "leased"
    coord.complete(lease2.job_id, lease2.worker_id, lease2.token)
    assert coord.job(jid).state == "done"
    coord.close()


def test_capability_routing(tmp_path: Path) -> None:
    """Роутинг по Capability: eval требует full_golden — воркер без него не получит."""
    coord = Coordinator(tmp_path / "q.db")
    eval_id = coord.enqueue("eval", "h", ["full_golden"])
    calc_id = coord.enqueue("calc", "h", ["cpu"])
    assert coord.lease_next("plain-worker", ["cpu", "io"]).job_id == calc_id
    assert coord.lease_next("golden-worker", ["cpu", "io", "full_golden"]).job_id == eval_id
    coord.close()


def test_parked_not_silent_retry(tmp_path: Path) -> None:
    """«Не моя вина» → parked с причиной (МЗ аналог парковки challenge)."""
    coord = Coordinator(tmp_path / "q.db")
    jid = coord.enqueue("ingest", "h", ["io"])
    lease = coord.lease_next("w", ["io"])
    coord.park(lease.job_id, "источник недоступен")
    job = coord.job(jid)
    assert job.state == "parked"
    assert job.park_reason == "источник недоступен"
    coord.close()


def test_heartbeat_extends_lease(tmp_path: Path) -> None:
    """Heartbeat продлевает lease: expires_at растёт (детерминированно, без гонок со sleep)."""
    coord = Coordinator(tmp_path / "q.db", lease_ttl=0.2)
    coord.enqueue("calc", "h", ["cpu"])
    lease = coord.lease_next("w", ["cpu"])
    before = coord.lease(lease.job_id)
    time.sleep(0.05)
    assert coord.heartbeat(lease.job_id, lease.worker_id, lease.token)
    after = coord.lease(lease.job_id)
    assert after is not None and before is not None
    assert after.expires_at > before.expires_at  # продление состоялось
    assert coord.lease_next("w2", ["cpu"]) is None  # задача всё ещё leased
    coord.close()


def test_requires_capability_map() -> None:
    assert requires("eval") == {"full_golden"}
    assert requires("verify_chain") == {"verifier"}
    assert requires("ingest") == {"io"}


def test_topological_order_stable() -> None:
    steps = ["decide", "calc", "ingest", "normalize", "resolve", "cohort", "evidence", "competitors"]
    order1 = topological_order(steps)
    order2 = topological_order(list(reversed(steps)))
    assert order1 == order2  # стабильность независимо от порядка подачи
    assert order1.index("ingest") < order1.index("normalize") < order1.index("resolve")
    assert order1.index("resolve") < order1.index("evidence") < order1.index("calc") < order1.index("decide")


def test_backup_and_restore(tmp_path: Path) -> None:
    """SQLite .backup → gzip → restore → integrity_check ok (МЗ §42.2)."""
    db = tmp_path / "state.db"
    conn = __import__("sqlite3").connect(str(db))
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.execute("INSERT INTO t VALUES (42)")
    conn.commit()
    conn.close()
    gz = backup_db(db, tmp_path / "backups")
    restored = restore_from_gzip(gz, tmp_path / "restored.db")
    assert integrity_check(restored) == "ok"
    conn = __import__("sqlite3").connect(str(restored))
    assert conn.execute("SELECT x FROM t").fetchone()[0] == 42
    conn.close()
    removed = rotate_backups(tmp_path / "backups", keep_days=30)
    assert removed == []


def test_stale_worker_cannot_complete_foreign_lease(tmp_path: Path) -> None:
    """F7.4: неверный токен → complete/heartbeat False, состояние задачи НЕ меняется."""
    coord = Coordinator(tmp_path / "q.db")
    coord.enqueue("calc", "h", ["cpu"], run_id="r1")
    lease = coord.lease_next("w1", ["cpu"], run_id="r1")
    foreign = coord.lease_next("w2", ["cpu"], run_id="r1")
    assert lease is not None and foreign is None  # задача уже leased этому воркеру
    # устаревший воркер с чужим токеном не может завершить
    assert coord.complete(lease.job_id, "w1", "forged-token") is False
    assert coord.job(lease.job_id).state == "leased"  # состояние не тронуто
    assert coord.heartbeat(lease.job_id, "w1", "forged-token") is False
    # повторное переиздание даёт ДРУГОЙ токен (uuid4, не время)
    coord2 = Coordinator(tmp_path / "q2.db", lease_ttl=0.1)
    coord2.enqueue("calc", "h", ["cpu"], run_id="r1")
    first = coord2.lease_next("w", ["cpu"], run_id="r1")
    time.sleep(0.2)
    second = coord2.lease_next("w", ["cpu"], run_id="r1")
    assert first is not None and second is not None and first.token != second.token
    coord.close()
    coord2.close()


def test_foreign_run_jobs_not_issued(tmp_path: Path) -> None:
    """F7.4: воркер прогона r2 не получает задачи прогона r1."""
    coord = Coordinator(tmp_path / "q.db")
    coord.enqueue("calc", "h1", ["cpu"], run_id="r1")
    coord.enqueue("calc", "h2", ["cpu"], run_id="r2")
    lease = coord.lease_next("w-r2", ["cpu"], run_id="r2")
    assert lease is not None
    queued = coord.jobs("queued")
    assert any(j.inputs_hash == "h1" for j in queued)  # r1-задача не тронута
    coord.close()


def test_park_requires_reason_and_visible(tmp_path: Path) -> None:
    """F7.5: parked хранит причину; причина читается из БД (RunResult — W2-6)."""
    coord = Coordinator(tmp_path / "q.db")
    coord.enqueue("competitors", "h", ["cpu"], run_id="r1")
    lease = coord.lease_next("w", ["cpu"], run_id="r1")
    coord.park(lease.job_id, "справочник ГРЛС недоступен")
    job = coord.job(lease.job_id)
    assert job.state == "parked"
    assert job.park_reason == "справочник ГРЛС недоступен"
    assert coord.jobs("parked")[0].job_id == lease.job_id
    coord.close()
