"""S15 plugins (МП §8): стык с белковым модулем — интерфейс, не реализация.

- Загрузка через entry-points `radar.plugins`; по умолчанию no-op.
- Упавший плагин НЕ валит пайплайн → status UNAVAILABLE.
- Плагин не имеет доступа к рекомендации; факты COMPUTED показываются отдельно.
- Снапшот знаний (ADR-0012/ADR-0014): путь задаёт ЯВНО пайплайн — от корня
  состояния (RADAR_HOME), не от текущего каталога; содержимое файла и состав
  плагинов входят в ключ кэша шага enrich.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from contracts.dossier import ComputedFactsBlock
from contracts.plugins import CandidateEnricher, EnrichmentFact

from radar.paths import data_dir
from radar.provenance.chain import canonical_json, sha256_hex

# Офлайн-снапшот знаний OncoCore (ADR-0012/0017; LD-12 — артефакты в data/artifacts/).
KNOWLEDGE_SNAPSHOT_RELPATHS = (
    "artifacts/oncocore-snapshot-v2.json",
    "artifacts/oncocore-snapshot-v1.json",
)
KNOWLEDGE_SNAPSHOT_RELPATH = KNOWLEDGE_SNAPSHOT_RELPATHS[-1]  # compat: v1 по умолчанию


def knowledge_snapshot_path() -> Path:
    """Явный путь к снапшоту знаний: v2, иначе v1, иначе v1-путь (missing)."""
    for rel in KNOWLEDGE_SNAPSHOT_RELPATHS:
        candidate = data_dir() / rel
        if candidate.is_file():
            return candidate
    return data_dir() / KNOWLEDGE_SNAPSHOT_RELPATH


def knowledge_snapshot_digest() -> str:
    """sha256 содержимого снапшота знаний или 'missing' (класс входов knowledge_snapshot)."""
    from radar.provenance.manifest import file_sha256

    return file_sha256(knowledge_snapshot_path()) or "missing"


@dataclass(frozen=True)
class EnrichTarget:
    """Что плагин получает о молекуле: идентичность + гены-мишени (duck-typed Molecule).

    Аннотация контракта — Molecule, но плагины читают только `mol_id` и
    итерируемый `targets` (символы генов); Field[list[str]] контракта они не
    разбирают. Пока контракт заморожен, пайплайн передаёт эту форму (ADR-0014).
    """

    mol_id: str
    targets: tuple[str, ...]


@dataclass
class PluginRunResult:
    plugin_name: str
    plugin_version: str
    status: str  # ok | unavailable | no_plugins
    facts: list[EnrichmentFact]
    error: str | None = None


class NoOpEnricher:
    """Дефолтная реализация: фактов не поставляет (rule-only деградация)."""

    name = "noop"
    version = "0.1.0"

    def applicable(self, mol: Any) -> bool:
        return True

    def enrich(self, mol: Any) -> list[EnrichmentFact]:
        del mol
        return []


_broken_plugins: list[str] = []


def _instantiate(loaded: Any, init: dict[str, Any] | None) -> Any:
    """Класс → экземпляр с той частью init, что принимает конструктор; синглтон — как есть."""
    if not isinstance(loaded, type):
        return loaded
    params = inspect.signature(loaded).parameters
    if any(param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()):
        return loaded(**(init or {}))
    accepted = {key: value for key, value in (init or {}).items() if key in params}
    return loaded(**accepted) if accepted else loaded()


def load_enrichers(init: dict[str, Any] | None = None) -> list[CandidateEnricher]:
    """Entry-points группы radar.plugins + встроенный no-op последним.

    `init` — аргументы конструктора (напр. snapshot_path); плагину передаются
    только те, что принимает его конструктор. Сломанный entry-point не валит
    загрузку; факт поломки возвращается в broken_plugins_report(), а не
    проглатывается молча (S112). Порядок детерминирован — по имени entry-point.
    """
    _broken_plugins.clear()
    eps = entry_points()
    group = (
        eps.select(group="radar.plugins") if hasattr(eps, "select") else [e for e in eps if e.group == "radar.plugins"]
    )
    out: list[CandidateEnricher] = []
    for ep in sorted(group, key=lambda e: e.name):
        try:
            instance = _instantiate(ep.load(), init)
            if isinstance(instance, CandidateEnricher):
                out.append(instance)
        except Exception as exc:
            _broken_plugins.append(f"{ep.name}: {exc}")
            continue
    out.append(NoOpEnricher())
    return out


def broken_plugins_report() -> list[str]:
    """Список сломанных entry-points (для run manifest/досье «недоступно»)."""
    return list(_broken_plugins)


def package_sources_digest(enricher: CandidateEnricher) -> str:
    """sha256 всех *.py пакета плагина (пусто для встроенного no-op)."""
    if isinstance(enricher, NoOpEnricher):
        return ""
    try:
        package_dir = Path(inspect.getfile(type(enricher))).parent
    except (TypeError, OSError):  # класс без читаемого исходника: в ключе остаётся только версия
        return ""
    digest = hashlib.sha256()
    for path in sorted(package_dir.glob("*.py")):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def plugins_fingerprint(enrichers: list[CandidateEnricher] | None = None) -> list[dict[str, str]]:
    """Состав плагинов: имя, версия и хэш исходников пакета (класс входов plugins).

    Версия — договорённость, исходники — гарантия: правка кода плагина без bump
    версии всё равно меняет ключ кэша шага enrich.
    """
    return sorted(
        (
            {"name": enricher.name, "version": enricher.version, "sources": package_sources_digest(enricher)}
            for enricher in (enrichers if enrichers is not None else load_enrichers())
        ),
        key=lambda item: item["name"],
    )


def plugins_digest() -> str:
    """Хэш состава плагинов для ключа кэша (класс входов plugins)."""
    return sha256_hex(canonical_json(plugins_fingerprint()))


def run_enrichers(mol: Any, enrichers: list[CandidateEnricher] | None = None) -> list[PluginRunResult]:
    """Запуск всех плагинов с изоляцией падений (status=unavailable, не exception).

    `mol` — duck-typed Molecule (см. EnrichTarget): mol_id + targets.
    """
    results: list[PluginRunResult] = []
    for enricher in enrichers if enrichers is not None else load_enrichers():
        try:
            facts = enricher.enrich(mol) if enricher.applicable(mol) else []
            results.append(PluginRunResult(enricher.name, enricher.version, "ok", facts))
        except Exception as exc:
            results.append(
                PluginRunResult(enricher.name, getattr(enricher, "version", "?"), "unavailable", [], str(exc))
            )
    if not results:
        results.append(PluginRunResult("noop", NoOpEnricher.version, "no_plugins", []))
    return results


def to_computed_blocks(results: list[PluginRunResult]) -> list[ComputedFactsBlock]:
    """COMPUTED-факты — отдельные блоки досье (не смешиваются с клиническими).

    Не-строковые значения сериализуются JSON (список хотспотов — не Python-repr);
    факты без значения (unavailable/unknown) в блок не идут — только считаются.
    """
    blocks: list[ComputedFactsBlock] = []
    for res in results:
        if res.status != "ok":
            continue
        facts = [
            {
                "mol_id": f.mol_id,
                "key": f.key,
                "value": f.value if isinstance(f.value, str) else json.dumps(f.value, ensure_ascii=False),
                "unit": str(f.unit) if f.unit else "",
                "method": f.method,
                "tool_version": f.tool_version,
                "kind": f.kind,
            }
            for f in res.facts
            if f.value is not None
        ]
        if facts:
            blocks.append(
                ComputedFactsBlock(facts=facts, plugin_name=res.plugin_name, plugin_version=res.plugin_version)
            )
    return blocks
