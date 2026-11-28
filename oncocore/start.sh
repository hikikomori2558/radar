#!/usr/bin/env bash
# OncoCore Workbench — one-shot launcher for a headless Linux VM.
# Creates a virtualenv, installs dependencies, starts Uvicorn on 0.0.0.0:8080.
# Usage: ./start.sh [--host 0.0.0.0] [--port 8080] [--data-dir ./data]
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

PY="${PYTHON:-python3}"
VENV_DIR="$PROJECT_DIR/venv"

if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "[oncocore] creating virtualenv in $VENV_DIR"
    "$PY" -m venv "$VENV_DIR"
fi

echo "[oncocore] installing / verifying dependencies"
"$VENV_DIR/bin/pip" install --quiet --upgrade pip
"$VENV_DIR/bin/pip" install --quiet -r "$PROJECT_DIR/requirements.txt"

# Optional .env support without extra dependencies (sourced if present).
if [ -f "$PROJECT_DIR/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$PROJECT_DIR/.env"
    set +a
fi

# Warn instead of an obscure uvicorn traceback when the port is taken.
PORT="${ONCOCORE_PORT:-8080}"
prev=""
for arg_arg in "$@"; do
    if [ "$prev" = "--port" ]; then PORT="$arg_arg"; fi
    prev="$arg_arg"
done
if command -v ss >/dev/null 2>&1 && ss -tln "sport = :$PORT" 2>/dev/null | grep -q LISTEN; then
    echo "[oncocore] ERROR: port $PORT is already in use." >&2
    echo "[oncocore]   another OncoCore instance may be running — check:" >&2
    echo "[oncocore]     ss -tlnp 'sport = :$PORT'" >&2
    echo "[oncocore]   stop it (kill <pid>) or start on another port:" >&2
    echo "[oncocore]     ./start.sh --port 8081" >&2
    exit 1
fi

echo "[oncocore] starting server (SIGTERM/SIGINT aware)"
exec "$VENV_DIR/bin/python" "$PROJECT_DIR/run.py" "$@"
