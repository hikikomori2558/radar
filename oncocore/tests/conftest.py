"""Импорт `backend` из тестов не зависит от текущего каталога и rootdir pytest.

При запуске из oncocore/ корневой pyproject.toml репозитория перехватывает
rootdir, и `from backend import ...` падает с ModuleNotFoundError. Здесь
каталог oncocore/ явно добавляется в sys.path — так же, как это делают
run.py и scripts/*.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
