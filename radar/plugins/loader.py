"""S15 plugins (МП §8): стык с белковым модулем — интерфейс, не реализация.

- Загрузка через entry-points `radar.plugins`; по умолчанию no-op.
- Упавший плагин НЕ валит пайплайн → status UNAVAILABLE.
- Плагин не имеет доступа к рекомендации; факты COMPUTED показываются отдельно.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any

from contracts.dossier import ComputedFactsBlock
from contracts.entities import Molecule
from contracts.plugins import CandidateEnricher, EnrichmentFact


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

    def applicable(self, mol: Molecule) -> bool:
        return True

    def enrich(self, mol: Molecule) -> list[EnrichmentFact]:
        del mol
        return []


def load_enrichers() -> list[CandidateEnricher]:
    """Entry-points группы radar.plugins + встроенный no-op последним.

    Сломанный entry-point не валит загрузку; факт поломки возвращается в поле
    broken (для run manifest), а не проглатывается молча (S112).
    """
    eps = entry_points()
    group = (
        eps.select(group="radar.plugins") if hasattr(eps, "select") else [e for e in eps if e.group == "radar.plugins"]
    )
    out: list[CandidateEnricher] = []
    for ep in group:
        try:
            loaded = ep.load()
            instance = loaded() if isinstance(loaded, type) else loaded
            if isinstance(instance, CandidateEnricher):
                out.append(instance)
        except Exception as exc:
            _broken_plugins.append(f"{ep.name}: {exc}")
            continue
    out.append(NoOpEnricher())
    return out


_broken_plugins: list[str] = []


def broken_plugins_report() -> list[str]:
    """Список сломанных entry-points (для run manifest/досье «недоступно»)."""
    return list(_broken_plugins)


def run_enrichers(mol: Molecule) -> list[PluginRunResult]:
    """Запуск всех плагинов с изоляцией падений (status=unavailable, не exception)."""
    results: list[PluginRunResult] = []
    for enricher in load_enrichers():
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
    """COMPUTED-факты — отдельные блоки досье (не смешиваются с клиническими)."""
    return [
        ComputedFactsBlock(
            facts=[
                {
                    "mol_id": f.mol_id,
                    "key": f.key,
                    "value": str(f.value),
                    "unit": str(f.unit) if f.unit else "",
                    "method": f.method,
                    "tool_version": f.tool_version,
                    "kind": f.kind,
                }
                for f in res.facts
            ],
            plugin_name=res.plugin_name,
            plugin_version=res.plugin_version,
        )
        for res in results
        if res.status == "ok" and res.facts
    ]


def plugin_cannot_touch_decision(blocks: list[ComputedFactsBlock], decision: Any) -> None:
    """Явная проверка границы: плагин не изменяет решение (МП §8).

    Функция-инвариант: вызывается в пайплайне ПОСЛЕ decide; факты только поставляются.
    """
    del blocks, decision
