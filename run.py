#!/usr/bin/env python3
"""OncoCore Workbench launcher.

    python3 run.py --host 0.0.0.0 --port 8080 --data-dir ./data

Environment (.env file or exported): ONCOCORE_HOST, ONCOCORE_PORT,
ONCOCORE_DATA_DIR, ONCOCORE_MAX_WORKERS, ONCOCORE_CBIO_TOKEN,
ONCOCORE_GDC_TOKEN, ONCOCORE_AUTH_TOKEN, ONCOCORE_PROXY_HEADERS.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description="OncoCore Workbench server")
    parser.add_argument("--host", default=None,
                        help="bind address (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=None,
                        help="port (default 8080)")
    parser.add_argument("--data-dir", default=None,
                        help="data directory for uploads/SQLite/structures/exports")
    parser.add_argument("--workers", type=int, default=None,
                        help="process-pool workers (default cpu_count-1)")
    parser.add_argument("--cbioportal-token", default=None,
                        help="optional cBioPortal API token (raises rate limits)")
    parser.add_argument("--gdc-token", default=None,
                        help="optional NCI GDC / TCGA API token")
    parser.add_argument("--auth-token", default=None,
                        help="optional bearer token guarding the API")
    parser.add_argument("--proxy-headers", action="store_true",
                        help="trust X-Forwarded-* behind a reverse proxy")
    parser.add_argument("--reload", action="store_true",
                        help="dev autoreload (not for production)")
    args = parser.parse_args()

    from backend.config import load_env_file, Settings
    load_env_file()
    settings = Settings.load({
        "host": args.host, "port": args.port, "data_dir": args.data_dir,
        "max_workers": args.workers,
        "cbioportal_token": args.cbioportal_token,
        "gdc_token": args.gdc_token,
        "auth_token": args.auth_token,
        "proxy_headers": True if args.proxy_headers else None,
        "reload": True if args.reload else None,
    })
    settings.ensure_dirs()

    import uvicorn
    from backend.api_server import create_app
    app = create_app(settings)

    print(f"[oncocore] data dir : {settings.data_dir}")
    print(f"[oncocore] workers  : {settings.workers}")
    print(f"[oncocore] serving  : http://{settings.host}:{settings.port}")
    print("[oncocore] tunnel   : ssh -L 8080:127.0.0.1:8080 user@vm-ip")

    uvicorn.run(app, host=settings.host, port=settings.port,
                log_level="info", access_log=False,
                ws_max_size=8 * 1024 * 1024)


if __name__ == "__main__":
    main()
