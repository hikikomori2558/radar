"""Бэкап состояния (МЗ §42.2): SQLite .backup → gzip → ротация → integrity_check.

Приёмник — роль VERIFIER (независимая машина); здесь — процедура локального
снапшота + проверка целостности при восстановлении.
"""

from __future__ import annotations

import gzip
import sqlite3
import time
from pathlib import Path

from radar.provenance.atomic import atomic_write_text

RETENTION_DAYS = 30


def backup_db(db_path: str | Path, out_dir: Path) -> Path:
    """Консистентный снапшот SQLite через .backup API (не копирование файла!)."""
    src = sqlite3.connect(str(db_path))
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = str(int(Path(db_path).stat().st_mtime))
    target = out_dir / f"queue-{stamp}.db"
    dst = sqlite3.connect(str(target))
    src.backup(dst)
    dst.close()
    src.close()
    gz_path = target.with_suffix(".db.gz")
    gz_path.write_bytes(gzip.compress(target.read_bytes()))
    target.unlink(missing_ok=True)
    return gz_path


def rotate_backups(out_dir: Path, keep_days: int = RETENTION_DAYS) -> list[str]:
    """Ротация: удалять старше keep_days; возвращает список удалённых."""
    removed: list[str] = []
    cutoff = time.time() - keep_days * 86400
    for f in sorted(out_dir.glob("queue-*.db.gz")):
        if f.stat().st_mtime < cutoff:
            f.unlink(missing_ok=True)
            removed.append(f.name)
    return removed


def integrity_check(db_path: str | Path) -> str:
    """PRAGMA integrity_check при восстановлении (МЗ §42.2)."""
    conn = sqlite3.connect(str(db_path))
    result: str = conn.execute("PRAGMA integrity_check").fetchone()[0]
    conn.close()
    return result


def restore_from_gzip(gz_path: Path, target: Path) -> Path:
    """Восстановление из gzip + проверка целостности."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(gzip.decompress(gz_path.read_bytes()))
    check = integrity_check(target)
    if check != "ok":
        raise RuntimeError(f"восстановленная база повреждена: {check}")
    return target


def write_backup_manifest(out_dir: Path, files: list[Path]) -> None:
    lines = "\n".join(f"{f.name}\t{f.stat().st_size}" for f in files)
    atomic_write_text(out_dir / "backup.manifest.txt", lines + "\n")
