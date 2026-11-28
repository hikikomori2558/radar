# OncoCore Workbench — pan-cancer genome analysis web workbench

**Linux VM Web-Edition.** Self-contained web application that harvests
pan-cancer cohorts from cBioPortal / NCI GDC (TCGA) or local VCF/MAF files,
classifies drivers against a curated 278-gene knowledge base (GRCh38),
decomposes COSMIC SBS signatures (96-trinucleotide NNLS), assembles WT → Mutant
protein passports with a built-in NumPy/biophysics engine (pH 7.4 vs 6.5
Warburg effect, Grantham distances, 9/15-mer neoantigen slicing), enriches
them with UniProt / AlphaFold / PDB / CIViC and produces publication-grade
statistics — all on a single port, state in SQLite (WAL).

Everything runs headless; closing the browser tab or dropping the SSH tunnel
never interrupts a pipeline.

---

## 1. Quick start on a Linux VM

```bash
./start.sh                          # venv + deps + serve 0.0.0.0:8080
# or explicitly:
python3 run.py --host 0.0.0.0 --port 8080 --data-dir ./data
```

Access options:

```bash
ssh -L 8080:127.0.0.1:8080 user@vm-ip      # SSH tunnel → http://localhost:8080
# or open http://<vm-ip>:8080 directly, or reverse-proxy with Nginx/Caddy.
```

### Configuration

CLI flags override environment variables; `ONCOCORE_*` variables override the
optional `.env` file:

| Variable | Default | Purpose |
|---|---|---|
| `ONCOCORE_HOST` | `0.0.0.0` | bind address |
| `ONCOCORE_PORT` | `8080` | single port for SPA + API + WS |
| `ONCOCORE_DATA_DIR` | `./data` | uploads, SQLite, structures, exports |
| `ONCOCORE_MAX_WORKERS` | `cpu_count-1` | process-pool size |
| `ONCOCORE_CBIO_TOKEN` | – | cBioPortal API token (recommended) |
| `ONCOCORE_GDC_TOKEN` | – | NCI GDC / TCGA token |
| `ONCOCORE_AUTH_TOKEN` | – | optional token guard (header/`?token=`/cookie) |
| `ONCOCORE_PROXY_HEADERS` | off | trust `X-Forwarded-*` |

### systemd unit

`/etc/systemd/system/oncocore.service`:

```ini
[Unit]
Description=OncoCore Workbench (pan-cancer genome analysis)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=CHANGE_ME
WorkingDirectory=/opt/oncocore_workbench
Environment=ONCOCORE_DATA_DIR=/opt/oncocore_workbench/data
Environment=ONCOCORE_HOST=127.0.0.1
Environment=ONCOCORE_PORT=8080
# Environment=ONCOCORE_CBIO_TOKEN=...
# Environment=ONCOCORE_AUTH_TOKEN=...
ExecStart=/opt/oncocore_workbench/venv/bin/python /opt/oncocore_workbench/run.py
Restart=on-failure
RestartSec=5
KillSignal=SIGTERM
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
```

### Nginx reverse proxy snippet

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;      # WebSocket passthrough
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 300s;
}
```

---

## 2. Workflow

1. **Cohorts & upload** — pick a preset:
   * *Эталонная пан-онко панель* — balanced solid + haemato-oncology cohort
     from cBioPortal; when the API is unreachable a deterministic built-in
     reference dataset of 24 realistic profiles deploys instantly (offline demo);
   * *По локализации* (OncoTree / МКБ-10) — pick a nosology, harvest a study;
   * *Своё исследование* — direct studyId or TCGA project import.
   Patient files (.vcf/.vcf.gz/.maf/.tsv) upload via drag-and-drop; free-text
   HGVS/CNV/fusion entry (`EGFR p.L858R, ERBB2 amp, EML4-ALK fusion, MSI-H`)
   is also supported. Pause / resume / cancel live in the bottom task console.
2. **Run analysis pipeline** (6 checkpointed stages): per-sample tumor analysis
   (VAF/CCF clonality, TMB, MSI/dMMR, HRD, 96-trinucleotide spectrum +
   NNLS COSMIC SBS decomposition, pathway damage) → cohort drivers
   (recurrence, Pan-Cancer Breadth, Shannon entropy over protein positions,
   hotspot calling, NG86-style dN/dS positive selection) → WT → Mutant protein
   passports (UniProt canonical isoforms, biophysics deltas, Grantham, onco-motifs,
   neoantigens, 7-factor OncoTarget Score) → enrichment (UniProt / AlphaFold /
   PDB / CIViC GraphQL) → 3-level clinical interpretation (КР МЗ РФ / RUSSCO /
   ESCAT tumor-agnostic → nosologic → CIViC fallback, RUO) → statistics snapshots.
3. Explore in **Genome Map** (D3 Circos: 24 chromosomes, mutation density,
   CNV, fusion chords + linear browser), **Drivers & Signatures** (lollipop +
   96-spectrum), **Protein Chemistry & 3D** (3Dmol: pLDDT / hotspots, WT/Mut deltas,
   neoantigens), **Onco-pharmacology** (oncoprint, TCGA pathways, therapy matrix,
   co-mutation/mutual exclusivity, КР МЗ РФ card), **Statistics & Export**
   (Plotly figures + 12 export formats incl. standalone Russian HTML report).

Keyboard: `/` focuses global search (gene symbol, `chr7:55000000-56000000`,
sample id, nosology), `Ctrl+B` collapses the sidebar, `Ctrl+K` — command palette.

---

## 3. Science inside

* **Reference coordinate system** — human GRCh38 (hg38) primary assembly,
  chromosomes `chr1..chr22, chrX, chrY` (3 088 269 832 bp), exact centromere
  bands bundled for the Circos view.
* **Driver knowledge base** — 278 canonical cancer drivers with GRCh38 loci,
  role (oncogene / TSG / dual), TCGA pathway, canonical hotspot codons
  (KRAS 12/13/61/117/146, BRAF 600, EGFR 719–861, TP53 hotspot cluster, …),
  UniProt accessions + functional domains for the top-50 targets.
* **COSMIC SBS signatures** — SBS1/2/3/4/5/6/7a/10a/13/15/31/35 as normalised
  96-trinucleotide vectors; NNLS decomposition (scipy) with cosine similarity.
* **dN/dS positive selection** — Nei & Gojobori (1986) with Jukes-Cantor
  correction, adapted to somatic mutation counts with the canonical N/S site
  ratio (~2.7); missense and truncating classes computed separately.
* **OncoTarget Score** — transparent 7-factor weighted score
  (recurrence, pan-cancer breadth, positive selection, druggability motif,
  3D structure, clinical evidence, neoantigen potential) with three profiles
  (balanced / small molecule / neoantigen vaccine).
* **Clinical interpretation (RUO)** — versioned JSON rules asset
  (`backend/assets/minzdrav_ru_onco.json`) built verbatim from КР МЗ РФ
  profile guidelines / RUSSCO / ESCAT; tumor-agnostic level (MSI-H, TMB-H,
  NTRK fusions, BRAF V600E with the CRC tissue caveat, RET fusions, HER2,
  HRD/BRCA1-2), nosologic rules (NSCLC, breast, CRC with RAS/anti-EGFR
  resistance, melanoma, stomach, pancreas, kidney, prostate, ovary/endometrium,
  CNS, thyroid, GIST with PDGFRA D842V, AML, CML with ABL1 T315I, CLL with
  BTK C481S, lymphomas), and a live CIViC GraphQL fallback with ESCAT mapping.
  The module is strictly informational (RUO): no dosing, no imperative
  prescriptions — the final decision belongs to the oncology tumour board.

## 4. Project layout

```
oncocore_workbench/
├── run.py                  # CLI launcher (uvicorn)
├── start.sh                # venv bootstrap + serve
├── requirements.txt
├── README.md               # this file
├── backend/
│   ├── config.py           # env/CLI settings, cohort presets, score presets
│   ├── database.py         # SQLite WAL schema + helpers
│   ├── job_manager.py      # asyncio jobs + process pool + WS hub
│   ├── onco_client.py      # cBioPortal / GDC clients + VCF/MAF/HGVS parsers
│   ├── onco_knowledge.py   # GRCh38, drivers, pathways, COSMIC SBS, Grantham
│   ├── tumor_analyzer.py   # driver calling, TMB/MSI/HRD, 96-trinuc + NNLS
│   ├── driver_engine.py    # recurrence, entropy, hotspots, dN/dS
│   ├── protein_assembler.py# WT→Mut biophysics, neoantigens, OncoTarget Score
│   ├── external_bio_apis.py# UniProt / AlphaFold / PDB / CIViC + SQLite cache
│   ├── stats_and_onco.py   # TMB, co-mutation Fisher/BH, pathways, PCA, gel
│   ├── minzdrav_onco_interpreter.py  # 3-level КР МЗ РФ / RUSSCO / CIViC (RUO)
│   ├── exporter.py         # 12 exports: FASTA/MAF/CSV/XLSX/JSON/HTML
│   └── api_server.py       # FastAPI routes + pipeline orchestration
└── frontend/
    ├── index.html
    ├── css/styles.css      # Swiss design system, light+dark
    └── js/
        ├── app.js          # state, API client, WS reconnect, telemetry
        ├── circos_view.js  # D3 Circos (24 chr + fusion chords) + browser
        ├── alignment_view.js # driver lollipop + 96-trinucleotide spectrum
        ├── protein_3d_view.js # 3Dmol + pLDDT/hotspot coloring
        └── charts_phylo.js # Plotly figures (oncoprint, PCA, TMB, gel…)
```

## 5. Notes

* Frontend uses only relative URLs and a dynamically derived WebSocket URL —
  identical behaviour on `localhost`, direct VM IP, or HTTPS proxy.
* D3 / Plotly / 3Dmol load from CDNs; when offline the app still works, the
  affected chart views show a degradation notice.
* All heavy work runs in server-side background jobs persisted in SQLite —
  reconnecting clients replay job state and logs from `/api/jobs` and the
  `/ws/jobs` broadcast hub.
* Clinical-genetic interpretation layer is RUO and never medical advice.

---

## Интеграция с RADAR (ADR-0012)

OncoCore — «снапшот-фабрика» знаний для [RADAR](../README.md): радар читает
**файл** снапшота через плагин `oncocore-facts` (entry-point `radar.plugins`),
без сети — по LOCKED_DECISIONS LD-1/LD-12.

| Инструмент | Фаза | Что делает |
|---|---|---|
| `schemas/oncocore-snapshot-v1.schema.json` | P0 | контракт снапшота v1 |
| `scripts/make_snapshot.py` | P1 | детерминированный эмиттер (KB 278 драйверов, правила КР, структуры из кэша, prevalence) |
| `../oncocore-facts/` | P2 | RADAR-плагин: `EnrichmentFact` (kind=COMPUTED) из снапшота; канарейка C8 |
| `scripts/make_lexicon_draft.py` | P3 | черновики вертикальных лексиконов (`review_status: TODO_HUMAN`) |
| `backend/assets/biomarker_prevalence_ru.json` | P4 | prevalence-справочник (known — только с источником; placeholder — без значения) |
| `scripts/snapshot_diff.py` | P6 | дифф-отчёт между снапшотами |

Сборка снапшота: `venv/bin/python scripts/make_snapshot.py --out ../data/artifacts/oncocore-snapshot-v1.json`
