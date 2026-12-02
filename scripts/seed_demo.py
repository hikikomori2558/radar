#!/usr/bin/env python3
"""Наполнение живой базы OncoCore демо-данными (детерминированный сценарий).

Сценарий: встроенная эталонная когорта (24 профиля) -> полный аналитический
пайплайн с РЕАЛЬНЫМИ WT-последовательностями UniProt -> структуры AlphaFold
для топ-10 мишеней (работают 3D-вьюеры). CIViC детерминированно оффлайн —
клинический слой демо закрывается правилами КР МЗ РФ уровней 1–2.

Запуск: venv/bin/python scripts/seed_demo.py   (из корня проекта)
Повторный запуск безопасен: harvest обновляет образцы, analysis пересчитывает.
"""
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend import database as db
from backend import onco_client as oc
from backend.api_server import create_app, run_analysis, run_harvest, rescore_all
from backend.config import ANALYSIS_DEFAULTS, Settings
from backend.external_bio_apis import EnrichmentClient

N_ALPHAFOLD = 10


class StubReporter:
    job_id = 0

    async def stage(self, name, progress=None, message=""):
        print(f"[stage] {name} — {message}", flush=True)

    async def progress(self, progress, message="", throttle=0.6):
        pass

    async def log(self, message, level="info"):
        print(f"  · {message}", flush=True)

    def log_sync(self, message, level="info"):
        print(f"  · {message}", flush=True)


async def civic_offline(self, gene, variant_label="", conn=None):
    return {"items": [], "offline": True}


async def cbio_offline(self, *a, **k):
    raise oc.OncoClientError("demo seed: deterministic builtin cohort")


async def main() -> None:
    settings = Settings(data_dir=PROJECT_ROOT / "data")
    create_app(settings)  # инициализирует app_state (менеджер, БД, схема)

    # детерминизм демо: cBioPortal -> builtin, CIViC -> offline
    oc.OncoClient.fetch_study_cohort = cbio_offline
    EnrichmentClient.civic_for_gene_variant = civic_offline

    print("=== 1/4: когорта (встроенная эталонная панель, 24 образца) ===", flush=True)
    await run_harvest(StubReporter(), {"preset": "pancancer_reference"})

    print("=== 2/4: полный анализ (UniProt WT + NNLS COSMIC + КР МЗ РФ) ===", flush=True)
    result = await run_analysis(StubReporter(), {
        "enrich_uniprot": True, "enrich_alphafold": False, "enrich_civic": True})
    print(f"[done] analysis: {result}", flush=True)

    print(f"=== 3/4: структуры AlphaFold для топ-{N_ALPHAFOLD} мишеней ===", flush=True)
    enr = EnrichmentClient(settings.structures_dir)
    try:
        with db.get_db(settings.db_path) as c:
            rows = db.rows_to_dicts(c.execute(
                "SELECT id, gene, uniprot_acc FROM proteins WHERE uniprot_acc "
                "IS NOT NULL AND uniprot_acc != '' ORDER BY target_score DESC "
                f"LIMIT {N_ALPHAFOLD}").fetchall())
        done = 0
        for row in rows:
            with db.get_db(settings.db_path) as c:
                af = await enr.alphafold_structure(row["uniprot_acc"], conn=c)
            if af and af.get("local"):
                with db.get_db(settings.db_path) as c:
                    c.execute("UPDATE proteins SET af_model_id=?, structure_path=? "
                              "WHERE id=?",
                              (af.get("model_id"), af.get("local"), row["id"]))
                    c.commit()
                done += 1
                print(f"  · AF {row['gene']} ({row['uniprot_acc']}) скачана", flush=True)
            else:
                print(f"  · AF {row['gene']}: недоступна", flush=True)
        print(f"[done] alphafold: {done}/{len(rows)} структур", flush=True)
    finally:
        await enr.close()

    print("=== 4/4: переоценка OncoTarget Score (учёт 3D + клиники) ===", flush=True)
    rescore_all(ANALYSIS_DEFAULTS["target_weights"])

    print("=== ИТОГ ===", flush=True)
    with db.get_db(settings.db_path) as c:
        q = lambda sql: c.execute(sql).fetchone()[0]
        print(f"образцов: {q('SELECT COUNT(*) FROM samples')}", flush=True)
        print(f"вариантов: {q('SELECT COUNT(*) FROM variants')}", flush=True)
        print(f"драйверных генов: {q('SELECT COUNT(*) FROM gene_drivers')}", flush=True)
        print(f"белковых паспортов: {q('SELECT COUNT(*) FROM proteins')}", flush=True)
        print(f"структур AlphaFold: {q('SELECT COUNT(*) FROM proteins WHERE structure_path IS NOT NULL')}", flush=True)
        print(f"вызовов терапии (КР МЗ РФ): {q('SELECT COUNT(*) FROM therapy_calls')}", flush=True)
        print(f"снимков статистики: {q('SELECT COUNT(*) FROM stats_snapshots')}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
