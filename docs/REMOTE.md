# Real HTTP Remote (МП §10.1)

Два процесса: **координатор** с SQLite WAL/очередью и **воркеры**, которые тянут
шаги по lease и возвращают артефакты. Сеть — только приватный overlay
(Tailscale/WireGuard); наружу порты не выставляются.

## Запуск

```bash
# координатор (только на coordinator-машине)
export RADAR_REMOTE_TOKEN='<long-random>'
export RADAR_QUEUE_DB=/var/lib/radar/queue.db
uv run uvicorn radar.orchestrator.coordinator_http:app_from_env --factory --host 127.0.0.1 --port 8080

# воркер (на worker-машине, с тем же кодом/config/data)
export RADAR_REMOTE_TOKEN='<long-random>'
uv run radar worker --coordinator http://100.x.y.z:8080 --capabilities cpu,io

# прогон через remote
uv run radar run ... --executor remote --remote-url http://100.x.y.z:8080
```

`run_pipeline(executor="remote", remote_client=...)` ставит каждый шаг DAG как job
(`cache_key`, deps, ctx), ждёт `done` и скачивает content-addressed артефакт.
Local и Remote обязаны дать одинаковые хэши — это проверяет e2e.

## Протокол

- `POST /v1/jobs` — enqueue JobSpec;
- `POST /v1/leases` — выдать job по capabilities/run_id (uuid4 lease token);
- `POST /v1/leases/{id}/heartbeat|complete|park|fail`;
- `GET /v1/jobs/{id}` — state;
- `GET /v1/artifacts/{cache_key}` — content + sha256;
- `GET /health`.

Bearer-токен обязателен для `/v1`; сравнение constant-time. Воркер исполняет
только allowlist `pipeline_steps.STEPS`, не импортирует произвольные строки.
Heartbeat продлевает lease; убитый воркер → TTL истекает → job переиздаётся.
`park` — «не моя вина» с причиной, `fail` — ошибка шага.

## Ограничения

- Один координатор на SQLite-файл (lock/PID); воркеры не шарят SQLite.
- Артефакты передаются content-addressed; coordinator проверяет sha256.
- В тестах сеть не открывается: FastAPI TestClient/ASGI.
