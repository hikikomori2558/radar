# oncocore-facts — RADAR-плагин фактов мишеней (ADR-0012, МП §8)

Читает **офлайн-снапшот** знаний OncoCore (`data/artifacts/oncocore-snapshot-v1.json`,
путь переопределяется `ONCOCORE_SNAPSHOT_PATH`) и отдаёт `EnrichmentFact`
(kind=COMPUTED) по мишеням молекулы. Без сети; сломанный/отсутствующий снапшот —
rule-only деградация (правило МП §8: упавший плагин не валит пайплайн).

Установка в окружение радара: `uv pip install -e ./oncocore-facts`
(входная точка группы `radar.plugins` подхватится автоматически).
Сборка снапшота: `oncocore/scripts/make_snapshot.py` (см. ADR-0012).

Канарейка C8 (тест): факт без provenance никогда не попадает в выход.
