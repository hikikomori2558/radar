"""oncocore-facts: RADAR-плагин поверх снапшота знаний OncoCore (ADR-0012)."""

from .plugin import OncoCoreEnricher, SnapshotError

__all__ = ["OncoCoreEnricher", "SnapshotError"]
