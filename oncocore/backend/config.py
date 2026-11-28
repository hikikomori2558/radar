"""OncoCore Workbench configuration.

All runtime settings come from (in order of precedence):
1. CLI flags accepted by run.py (--host/--port/--data-dir/...)
2. environment variables (ONCOCORE_*)
3. an optional .env file in the project root
4. sane defaults below.

No hostnames are ever hardcoded for the frontend; the server binds on a single
port and serves static files, REST API and WebSockets together.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Reference system of coordinates: human GRCh38 (hg38), primary assembly
# ---------------------------------------------------------------------------
REFERENCE_GENOME = "GRCh38"
REFERENCE_ORGANISM = "Homo sapiens"
REFERENCE_LENGTH = 3_088_269_832   # chr1..chr22 + chrX + chrY, primary assembly
REFERENCE_TAXID = 9606
# Canonical ordering used by the Circos view and the linear browser; exact
# chromosome lengths / centromere coordinates live in onco_knowledge.
GRCH38_CHROMS = [f"chr{i}" for i in range(1, 23)] + ["chrX", "chrY"]

# Bundled, scientifically authoritative assets (shipped with the app so the
# knowledge base survives even if upstream repos move).
ASSETS_DIR = PROJECT_ROOT / "backend" / "assets"
BUNDLED_MINZDRAV_ONCO_JSON = ASSETS_DIR / "minzdrav_ru_onco.json"

# ---------------------------------------------------------------------------
# Okabe-Ito colorblind-safe palette (shared with the frontend design system)
# ---------------------------------------------------------------------------
OKABE_ITO = [
    "#1D4ED8", "#0F766E", "#B45309", "#B91C1C", "#556B2F",
    "#8C6D31", "#4B009E", "#0072B2", "#E69F00", "#56B4E9",
    "#009E73", "#F0E442", "#D55E00", "#CC79A7", "#999999",
]

# ---------------------------------------------------------------------------
# External CLI tools the pipeline transparently uses when present.
# The pure-Python engine is always the fallback.
# ---------------------------------------------------------------------------
EXTERNAL_TOOLS = ["bcftools", "samtools", "tabix", "vep"]

# ---------------------------------------------------------------------------
# Presets for the cohort harvester (cBioPortal / NCI GDC / builtin fallback)
# ---------------------------------------------------------------------------
ONCO_PRESETS = [
    {
        "id": "pancancer_reference",
        "label": "Эталонная пан-онкологическая панель",
        "description": (
            "Сбалансированный набор солидных опухолей и онкогематологии "
            "(НМРЛ, РМЖ, КРР, меланома, рак яичников, поджелудочной железы, "
            "глиобластома, ОМЛ, ХМЛ, ХЛЛ). Данные тянутся из cBioPortal; "
            "при недоступности API мгновенно разворачивается детерминированный "
            "встроенный эталонный набор из 24 клинико-геномных профилей."
        ),
        "source": "cbioportal",
        "builtin_fallback": True,
    },
    {
        "id": "by_cancer_type",
        "label": "Выбор по локализации (cBioPortal / OncoTree)",
        "description": (
            "Укажите нозологию (код OncoTree или МКБ-10) — платформа найдёт "
            "опубликованные исследования cBioPortal и загрузит когорту."
        ),
        "source": "cbioportal",
        "builtin_fallback": False,
    },
    {
        "id": "custom_study",
        "label": "Конкретное исследование cBioPortal (studyId) или проект TCGA/GDC",
        "description": (
            "Прямой импорт по studyId (например, 'luad_tcga_gdc') или по "
            "идентификатору проекта GDC/TCGA (например, 'TCGA-LUAD')."
        ),
        "source": "cbioportal",
        "builtin_fallback": False,
    },
]

# ---------------------------------------------------------------------------
# Analysis defaults (exposed in the UI, persisted per analysis run)
# ---------------------------------------------------------------------------
ANALYSIS_DEFAULTS = {
    # Effective target region size (Mb) for TMB normalisation: the user adapts
    # this to their panel (e.g. ~1.5 Mb for a focused therapy panel, ~34 Mb
    # for exome-like captures). Default reflects a broad 38 Mb pan-cancer panel.
    "tmb_capture_mb": 38.0,
    "tmb_high_threshold": 10.0,      # мут./Мб — граница TMB-H (эскат I-C PD-1)
    "min_vaf": 0.02,                 # отбросить варианты ниже 2% VAF
    "clonal_vaf_threshold": 0.25,    # граница clonal / subclonal при отсутствии purity
    "min_recurrence_pct": 5.0,       # порог реккурентности драйвера в когорте
    "use_external_tools": True,      # auto-detect bcftools/samtools/tabix/vep
    "enrich_uniprot": True,
    "enrich_alphafold": False,       # heavy on big cohorts; opt-in
    "enrich_civic": True,
    # OncoTarget Score weights (7 factors, sum normalised at runtime).
    "target_weights": {
        "recurrence": 20,
        "pan_cancer_breadth": 15,
        "positive_selection": 15,
        "druggability_motif": 15,
        "structure_3d": 10,
        "clinical_evidence": 15,
        "neoantigen_potential": 10,
    },
    # scoring presets for POST /api/proteins/rescore
    "score_presets": {
        "balanced": {
            "recurrence": 20, "pan_cancer_breadth": 15, "positive_selection": 15,
            "druggability_motif": 15, "structure_3d": 10, "clinical_evidence": 15,
            "neoantigen_potential": 10,
        },
        "small_molecule": {
            "recurrence": 15, "pan_cancer_breadth": 10, "positive_selection": 15,
            "druggability_motif": 25, "structure_3d": 15, "clinical_evidence": 15,
            "neoantigen_potential": 5,
        },
        "neoantigen_vaccine": {
            "recurrence": 20, "pan_cancer_breadth": 15, "positive_selection": 10,
            "druggability_motif": 5, "structure_3d": 10, "clinical_evidence": 10,
            "neoantigen_potential": 30,
        },
    },
}


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    host: str = "0.0.0.0"
    port: int = 8080
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "data")
    max_workers: int = 0                       # 0 -> auto
    cbioportal_token: str = ""                 # optional cBioPortal API token
    gdc_token: str = ""                        # optional NCI GDC / TCGA token
    auth_token: str = ""                       # optional bearer token guard
    proxy_headers: bool = False                # trust X-Forwarded-* behind a reverse proxy
    reload: bool = False

    # ---- derived paths -------------------------------------------------
    @property
    def db_path(self) -> Path:
        return self.data_dir / "oncocore.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def structures_dir(self) -> Path:
        return self.data_dir / "structures"

    @property
    def export_dir(self) -> Path:
        return self.data_dir / "export"

    @property
    def workers(self) -> int:
        if self.max_workers > 0:
            return self.max_workers
        return max(1, (os.cpu_count() or 2) - 1)

    def ensure_dirs(self) -> None:
        for p in (self.data_dir, self.uploads_dir, self.cache_dir,
                  self.structures_dir, self.export_dir):
            p.mkdir(parents=True, exist_ok=True)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["data_dir"] = str(self.data_dir)
        d["db_path"] = str(self.db_path)
        d["workers"] = self.workers
        d["has_cbio_token"] = bool(self.cbioportal_token)
        d["has_gdc_token"] = bool(self.gdc_token)
        d["has_auth"] = bool(self.auth_token)
        d["cbioportal_token"] = "***" if self.cbioportal_token else ""
        d["gdc_token"] = "***" if self.gdc_token else ""
        d["auth_token"] = "***" if self.auth_token else ""
        return d

    @classmethod
    def load(cls, cli_overrides: Optional[dict] = None) -> "Settings":
        s = cls(
            host=os.environ.get("ONCOCORE_HOST", "0.0.0.0"),
            port=int(os.environ.get("ONCOCORE_PORT", "8080")),
            data_dir=Path(os.environ.get("ONCOCORE_DATA_DIR", str(PROJECT_ROOT / "data"))),
            max_workers=int(os.environ.get("ONCOCORE_MAX_WORKERS", "0")),
            cbioportal_token=os.environ.get("ONCOCORE_CBIO_TOKEN", ""),
            gdc_token=os.environ.get("ONCOCORE_GDC_TOKEN", ""),
            auth_token=os.environ.get("ONCOCORE_AUTH_TOKEN", ""),
            proxy_headers=_env_bool("ONCOCORE_PROXY_HEADERS", False),
            reload=_env_bool("ONCOCORE_RELOAD", False),
        )
        for key, value in (cli_overrides or {}).items():
            if value is None:
                continue
            if key == "data_dir":
                s.data_dir = Path(value)
            elif hasattr(s, key):
                setattr(s, key, value)
        return s


def load_env_file() -> None:
    """Minimal .env loader (KEY=VALUE lines) without external dependencies."""
    env_path = PROJECT_ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


SETTINGS: Settings = None  # type: ignore[assignment]  # initialised in run.py
