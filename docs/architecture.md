# Architecture — construction monitoring

> Every box below was read out of the code, not guessed. References are `file:line` so you
> can jump straight to the source. Each diagram is given twice: **ASCII** (reads fine
> anywhere, no renderer needed) and **Mermaid** (renders on GitHub / VS Code preview).

---

## 0. The 60-second version

**One sentence:** a *stdlib-only HTTP server* that orchestrates *model subprocesses* on top
of a *folder-of-JSON storage*, plus an *optional PostgreSQL read-model* mirror of that folder.

| # | Piece | What it really is | Lives in |
|---|---|---|---|
| ① | **UI** | one vanilla HTML/JS page, no build step, no framework, no npm | `ui/` |
| ② | **App server** | the only entry point: static files + JSON API + job runner | `tools/app_server.py` (2 classes, 42 funcs) |
| ③ | **Vision compute** | Grounding DINO → SAM2 → SigLIP2, run as **batch subprocesses** | `scripts/pipeline.py`, `verify.py`, `render.py` |
| ④ | **Language** | VLM helpers: floor anchor, deep describe, progress narrative | `storey_identify.py`, `describe_element.py`, `progress_summary.py` |
| ⑤ | **Aggregation** | detections → per-capture counts & deltas → dashboard JSON | `scripts/progress_counts.py`, `photo_progress_summary.py` |
| ⑥ | **Storage** | plain JSON/png files, one folder per project — **the source of truth** | `projects/<id>/`, `config/`, `ui/data.json` |
| ⑦ | **Mirror** | optional PostgreSQL *read model* of ⑥ (never the writer of truth) | `tools/pg_sync.py`, `tools/pg_server.ps1` |
| ⑧ | **Tooling** | prompt tuning, eval, benchmarks, model download | `tools/*.py`, `eval/`, `notebooks/` |

Why it is shaped this way: the app must keep working when the "AI" doesn't. `tools/check_env.py`
and `/api/health` exist because Smart App Control can block torch; the server therefore
**never imports torch itself** and shows a red banner instead of dying (see §2).

---

## 1. Whole project — layers and flows

```
┌─ ① UI ───────────────────────────────────────────────────────────────────────────────┐
│ ui/index.html  ui/app.js (81 KB, vanilla ES2020)  ui/style.css  ui/custom.css         │
│   Dashboard (home)  ·  Workspace (one project)  ·  Element Inspector  ·  notes/CSV     │
└───────────────────────────────────┬─────────────────────────────────────────────────┘
                                    │  fetch() on 127.0.0.1:8000  (same-origin, no auth)
                                    ▼
┌─ ② APP SERVER — tools/app_server.py (stdlib only, threaded, port 8000) ───────────────┐
│  HTTP surface                                                                         │
│   static:  /ui/*  /outputs/*  /uploads/*  /sample_images/*  /projects/*               │
│   JSON:    /api/health /api/job /api/pending /api/settings                            │
│            /api/projects[/<id>[/touch]]  /api/project (POST)                          │
│            /api/projects/<id>/{query,search,upload,remove,analyze,cancel}             │
│            /api/captures/<stem>  …/elements  …/elements.csv  …/elements/<i>/{analyze,   │
│            describe,note,web,crop}  …/summary   + /api/(…/)captures/(…)/crop          │
│  Job engine: in-memory _JOB dict + background thread + one child process per batch    │
└───────┬──────────────────────────────┬───────────────────────────────┬───────────────┘
        │ in-process import            │ subprocess                    │ read/write JSON
        ▼                              ▼                               ▼
┌─ ③④⑤ IN-PROCESS HELPERS ─┐   ┌─ ③④ BATCH SUBPROCESSES ────┐   ┌─ ⑥ STORAGE ────────┐
│ progress_counts  (build   │   │ pipeline.py  <manifest>    │   │ projects/<id>/     │
│   data.json + CSV)        │   │   --fast | --verify |      │   │   project.json     │
│ photo_progress_summary    │   │   --verify --deep-scan     │   │   captures.json    │
│ progress_summary (narr.)  │   │ storey_identify.py <stem>  │   │   plan.json        │
│ element_analysis (crops)  │   │ element_analysis.py <el>   │   │   data.json        │
│ projects_store (CRUD)     │   │ describe_element.py <el>   │   │   progress_counts  │
│ pg_sync (the DB mirror)   │   │ (each = .venv python,      │   │   uploads/ outputs/│
│ PIL imported lazily       │   │  models load once/batch)   │   │   queries/<slug>/  │
└───────────────────────────┘   └──────────────┬─────────────┘   └────────┬───────────┘
                                               │ uses                     │ mirrored by
                                               ▼                          ▼ (best effort)
┌─ ⑦ MODELS & SERVICES ───────────────────────────────────┐   ┌─ ⑦ POSTGRES ───────────┐
│ models/hub  (HF cache, downloaded once)                 │   │ site.projects          │
│   grounding-dino-{tiny,base}    mm_grounding_dino_*     │   │ site.captures          │
│   sam2.1-hiera-tiny             siglip2-base-patch16-224│   │ site.project_files     │
│   moondream2 (VLM)                                      │   │ served read-only via   │
│ Ollama  http://127.0.0.1:11434  (moondream + text LLM)  │   │ /api/projects/<id> only│
│ optional cloud VLM (openai|openrouter|anthropic|gemini) │   │ conn.json lives in     │
│ Yandex text search — browser opens the tab, the server  │   │ %LOCALAPPDATA%\        │
│   never makes the outbound request (config/settings.*)  │   │   pgserver\ (outside)  │
└─────────────────────────────────────────────────────────┘   └────────────────────────┘
```

### Flow legend — the nine arrows that matter

| Flow | Trigger | Actual path |
|---|---|---|
| **1** | open the dashboard (`/ui/`) | `super().do_GET()` serves the file; `ui/app.js:161` then requests **`data.json`**, a static file → **no model, no DB** |
| **2** | open one project | `GET /api/projects/<id>` → `pg_sync.load_payload_fresh()` → PG if reachable **and** not stale, else the project's own `data.json` (`app_server.py:1157-1183`) |
| **3** | drop photos | `POST /api/…/upload` → raw bytes to `<project>/uploads/`, metadata appended to `captures.json` |
| **4** | press **Analyze** | `POST /api/…/analyze` → daemon thread → `scripts/pipeline.py --manifest … --verify` (`app_server.py:890`), one process per batch so models load once |
| **5** | pipeline finished | `_identify_storeys()` → `scripts/storey_identify.py` per capture → `outputs/<stem>.storey.json` |
| **6** | same moment | `_refresh_data()` → `progress_counts.main()` writes `data.json` + `progress_counts.csv` → `pg_sync.sync_after_refresh()` mirrors JSON → PG |
| **7** | click one box in the Inspector | `GET …/elements/<i>/crop` (Pillow crop of the original) → `POST …/analyze` (`element_analysis.py`: pixel stats + SigLIP2 zero-shot) → `POST …/describe` (`describe_element.py` → Ollama moondream) |
| **8** | type a question | `POST /api/…/query` → `scripts/pipeline.py --query "<phrase>"` into `queries/<slug>/` — a search can **never** clobber the structural outputs |
| **9** | every other read | JSON straight off disk: `captures.json`, `*_instances.json`, `elements/notes.json`, `data.json`, `*.storey.json`, `progress_counts.csv` |

Same map, as Mermaid (`flowchart`):

```mermaid
flowchart TB
    subgraph L1["① UI — ui/ (vanilla, no build)"]
        UI["index.html + app.js<br/>dashboard · workspace · element inspector"]
    end

    subgraph L2["② tools/app_server.py — stdlib HTTP server :8000"]
        SRV["Handler (16 methods)<br/>static files + /api/* + job engine"]
        JOB["_JOB state<br/>thread + child process"]
        SRV --- JOB
    end

    subgraph L3["③④⑤ compute"]
        PIPE["scripts/pipeline.py<br/>GDINO → SAM2 → render → instances.json"]
        VER["scripts/verify.py<br/>CropVerifier (SigLIP2)"]
        STOREY["scripts/storey_identify.py<br/>floor anchor (VLM ladder)"]
        EA["scripts/element_analysis.py<br/>per-element: pixels + SigLIP2"]
        DESC["scripts/describe_element.py<br/>deep describe (VLM)"]
        PC["scripts/progress_counts.py<br/>counts, deltas, data.json"]
        PPS["photo_progress_summary / progress_summary<br/>photo-to-photo + narrative"]
        PIPE --> VER
    end

    subgraph L4["⑥ storage — the source of truth"]
        TREES["projects/&lt;id&gt;/<br/>project.json · captures.json · plan.json<br/>data.json · progress_counts.csv<br/>uploads/ · outputs/ · queries/"]
        CFG["config/*.json<br/>classes · class_labels · settings"]
        LEGACY["legacy root layout<br/>ui/data.json · outputs/ · uploads/"]
    end

    subgraph L5["⑦ PostgreSQL read model (optional)"]
        PG[("site.projects<br/>site.captures<br/>site.project_files")]
    end

    subgraph L6["models & services"]
        HF["models/hub HF cache<br/>GDINO · MM-GDINO · SAM2.1 · SigLIP2 · moondream2"]
        OLL["Ollama 127.0.0.1:11434"]
    end

    UI -->|"GET data.json (flow 1)"| SRV
    UI -->|"GET /api/projects/&lt;id&gt; (flow 2)"| SRV
    UI -->|"upload / analyze / query (3,4,8)"| SRV
    JOB -->|subprocess| PIPE
    JOB -->|subprocess| STOREY
    JOB -->|subprocess| EA
    JOB -->|subprocess| DESC
    SRV -->|in-process| PC
    SRV -->|in-process| PPS
    PC -->|writes| TREES
    PIPE -->|writes| TREES
    STOREY --> TREES
    EA --> TREES
    SRV -->|pg_sync mirror| PG
    PG -->|load_payload_fresh| SRV
    TREES -->|load_payload_fresh fallback| SRV
    PIPE --> HF
    EA --> HF
    VER --> HF
    STOREY --> OLL
    DESC --> OLL
    PPS --> OLL
    CFG --> PIPE
    CFG --> PC
```

---

## 2. Where the code runs — process and import map

This is the load-bearing idea of the whole project: **torch never enters the server
process.** A blocked or broken engine becomes a red banner in the UI, not a dead app.

```
PROCESS A ── .venv\Scripts\python.exe tools\app_server.py        (§ never imports torch)
│
│ sys.path after startup (app_server.py:43-53):
│   [0] tools\             ← script dir    → `import pg_sync` works
│   [1] scripts\           ← inserted      → `import projects_store as PS`,
│                                            `progress_counts`, `element_analysis`, …
│
│ module-level imports: http.server, socketserver, json, threading, subprocess,
│                       time, re, os, functools, urllib.parse, webbrowser, pathlib, PS
│ lazy imports (inside functions, so a failure stays local):
│   PIL (crops)  ·  csv/io (exports)  ·  winreg (health)  ·  shutil  ·  socket
│   pg_sync (DB mirror)  ·  progress_counts (data.json)  ·  element_analysis
│   progress_summary (narrative)
│
└── spawns ──┐  (subprocess, one child per batch or per element, stdout streamed into _JOB)
            ▼
PROCESS B ── `.venv` python, this is the ONLY place torch exists
  scripts\pipeline.py         --manifest … --out … --device cpu --threads 8
                              [--fast | --verify | --verify --deep-scan | --query "…"]
                              loads GDINO + SAM2 once, loops the whole batch
  scripts\storey_identify.py  one capture → outputs/<stem>.storey.json (VLM ladder)
  scripts\element_analysis.py one element → pixels + SigLIP2 zero-shot
  scripts\describe_element.py one element → VLM text
  python -c "import torch, numpy, PIL"   ← /api/health probe, throwaway process
            │
            │ urllib (plain HTTP)
            ▼
  Ollama  http://127.0.0.1:11434   (moondream VLM · optional text LLM)
  HuggingFace hub                  (local cache in models/hub; cloud only when a key is set)
```

Import direction (who knows whom) — `tools/` may import `scripts/`, never the reverse:

```
tools/app_server.py ─▶ projects_store   (project CRUD)
                    ─▶ element_analysis ─▶ verify (CropVerifier → SigLIP2)
                    ─▶ progress_counts  ─▶ photo_progress_summary
                    ─▶ progress_summary ─▶ Ollama (optional)
                    ─▶ pg_sync          (PostgreSQL mirror)
tools/bench.py, probe_prompts.py ─▶ pipeline ─▶ verify + render
tools/serve_ui.py ─▶ progress_counts
scripts/storey_identify.py ─▶ progress_counts, describe_element (_ollama_generate)
```

---

## 3. Class diagram

The codebase is deliberately almost class-free: **25 Python modules, only 4 classes.**
Everything else is plain functions with explicit parameters, because the real structure lives
in the data (JSON on disk) rather than in objects. So the honest diagram is: *the two classes
in the server*, *the two in the verifier*, and then the module-level functions that do the work.

### 3.1 Classes that exist (there are only four)

```
┌─ class Handler   ·   tools/app_server.py:1001                                       ┐
│ process A · touches every HTTP request                                              │
│ extends: http.server.SimpleHTTPRequestHandler                                       │
├─────────────────────────────────────────────────────────────────────────────────────┤
│ no instance fields — state is module-level: _JOB (the job), _LOCK, _PORT, _srv      │
│ + do_GET    / _do_get     static files + every read route                           │
│                           /api/health · /api/job · /api/pending · /api/projects     │
│                           /api/projects/<id>  (PostgreSQL if fresh, else data.json) │
│                           /api/captures/<stem> · …/elements · …/elements.csv        │
│                           …/elements/<i>/crop · …/summary · /api/settings           │
│ + do_POST   / _do_post    /api/project (create) · …/touch · …/query|search          │
│                           …/upload · …/remove · …/analyze · /api/cancel             │
│                           …/elements/<i>/{analyze,describe,note,web}                │
│ + do_PUT    / _do_put     project + capture metadata updates                        │
│ + do_DELETE / _do_delete  delete project (+ pg_sync.delete_project_records)         │
│ + end_headers             CORS + no-store → the UI never sees stale JSON            │
│ + _json · _send_bytes · _send_csv · _fail · _body · log_message                     │
└─────────────────────────────────────────────────────────────────────────────────────┘

┌─ class ThreadingServer   ·   tools/app_server.py:2013                               ┐
│ process A · the socket the browser talks to                                         │
│ extends: socketserver.ThreadingMixIn + http.server.HTTPServer                       │
├─────────────────────────────────────────────────────────────────────────────────────┤
│ + server_bind()          dual-stack bind: localhost (::1) AND 127.0.0.1 both work   │
│ + daemon_threads = True  one thread per request, no shutdown wait                   │
└─────────────────────────────────────────────────────────────────────────────────────┘

┌─ class CropVerifier   ·   scripts/verify.py:36                                      ┐
│ process B (child) · the false-positive gate                                         │
├─────────────────────────────────────────────────────────────────────────────────────┤
│ - model       SigLIP2 base-patch16-224, loaded lazily                               │
│ - processor   AutoProcessor, else the manual fallback below                         │
│ + __init__(model_id, device)                                                        │
│ + _build_processor()                                                                │
│ + _crop(image, box)                                                                 │
│ + score_crops(crops, captions)                                                      │
│ + verify(dets, captions) → verdict · iou · matched caption, per detection           │
└─────────────────────────────────────────────────────────────────────────────────────┘

┌─ class _ManualSiglipProcessor   ·   scripts/verify.py:87                            ┐
│ process B (child) · offline fallback only                                           │
├─────────────────────────────────────────────────────────────────────────────────────┤
│ offline image processor: resize + pad + normalize                                   │
│ (no autoprocessor, no network, no downloads)                                        │
└─────────────────────────────────────────────────────────────────────────────────────┘

RELATIONSHIPS
  Handler           ──extends──▶  http.server.SimpleHTTPRequestHandler        (stdlib)
  ThreadingServer   ──extends──▶  socketserver.ThreadingMixIn + HTTPServer    (stdlib)
  ThreadingServer   ──creates──▶  Handler                     (one per request, threaded)
  CropVerifier      ──falls back to──▶  _ManualSiglipProcessor          (same file)
  pipeline.py       ──uses──▶  CropVerifier (:290) · build_class_captions (:771)
  element_analysis  ──uses──▶  CropVerifier (:260)

Not project code: models/hub/**/*.py (moondream2 etc.) is vendored model source.
```

### 3.2 The same class diagram, as Mermaid

```mermaid
classDiagram
    direction TB

    class ThreadingMixIn {
        <<stdlib>>
    }
    class HTTPServer {
        <<stdlib>>
    }
    class SimpleHTTPRequestHandler {
        <<stdlib>>
    }

    class ThreadingServer {
        +server_bind()
        +daemon_threads = True
    }

    class Handler {
        +do_GET() _do_get()
        +do_POST() _do_post()
        +do_PUT() _do_put()
        +do_DELETE() _do_delete()
        +end_headers()  CORS + no-store
        +_json(data, code)
        +_send_bytes(data, ctype)
        +_send_csv(rows, name)
        +_fail(msg, code)
        +_body()
        +log_message(fmt, args)
    }

    class CropVerifier {
        -model  SigLIP2 base, lazy
        -processor  auto or manual
        +__init__(model_id, device)
        +_build_processor()
        +_crop(image, box)
        +score_crops(crops, captions)
        +verify(dets, captions)
    }

    class _ManualSiglipProcessor {
        <<offline fallback>>
        +__call__(images, text, padding)
    }

    ThreadingMixIn <|-- ThreadingServer
    HTTPServer <|-- ThreadingServer
    SimpleHTTPRequestHandler <|-- Handler
    ThreadingServer ..> Handler : creates one per request
    CropVerifier ..> _ManualSiglipProcessor : falls back to

    note for Handler "No instance fields.<br/>State lives in module-level _JOB / _LOCK,<br/>so a job started by one request is visible to the next."
    note for CropVerifier "Called from pipeline.py:290 (--verify)<br/>and element_analysis.py:260 (verify_class)."
```

### 3.3 Why there are no more classes, and where the "objects" really are

| Instead of… | The project uses… | Why it works here |
|---|---|---|
| a `Project`, `Capture`, `Detection` class | plain `dict`s loaded from JSON (`instances.json`, `captures.json`) | the JSON *is* the API between the pipeline, the server and the UI — no ORM, no migrations |
| a `Job` class | one module-level `_JOB` dict + `threading.Lock` | the whole app is one process with N threads; a dict is enough |
| a `Repository` layer | `projects_store.py` functions (`project_dir`, `create_project`, `list_projects`, …) | paths *are* the identity (`projects/<slug>/`) |
| a UI framework / component tree | module-level state + `render()` functions in `app.js` | no build step, no npm, opens straight from disk |

The UI's "state model", since it is the other half of the picture:

```
ui/app.js — module-level variables (no classes, no framework)

  DATA               last server payload: captures[], groups, plan, deltas, summary
  ACTIVE_PROJECT_ID  null  → dashboard  → fetch("data.json")            (static, flow 1)
                     "x"   → workspace  → fetch("/api/projects/x")      (API/PG, flow 2)
  JOB                {state, stage, done, items{}}  ← polled while a batch runs
  PENDING            staged uploads shown in the drop zone
  HEALTH             /api/health → engine banner (torch blocked? device?)
  ELEMENT            inspector context {stem, index, record, crop url}
  POLL               timer handle for the job/pending polling loop
```

---

## 4. Module map — every Python file and its job

`scripts/` = the domain (usable from a terminal on its own). `tools/` = the app, the tuning and
the eval harness. Both are plain-function modules.

| Module | Role | Key functions |
|---|---|---|
| **`scripts/pipeline.py`** (48.6 KB, 29 funcs) | the only place detections are made: tiled Grounding DINO → SAM2 masks → optional SigLIP2 verify → annotated PNGs + `instances.json` | `load_models`, `detect`, `detect_batch`, `iter_tiles`, `detect_passes`, `segment`, `collect_detections`, `process_image`, `query_class`, `resolve_profile`, `match_class`, `geometry_ok`, `main` |
| **`scripts/progress_counts.py`** (45.1 KB, 32 funcs) | the aggregator: detections → per-capture counts, deltas, floor bands, `data.json` + `progress_counts.csv` | `captures_for`, `normalize_detections`, `levels_from_centroids`, `assign_floor_sequence`, `aggregate_capture`, `coverage`, `relative_pct`, `plan_pct`, `storey_anchor`, `load_storey`, `storey_anchor`, `main` |
| **`scripts/storey_identify.py`** (18.2 KB) | "which floor does this photo frame?" — VLM ladder (`hf` → `ollama`) + on-disk cache, manual value always wins | `ask_storey`, `_ask_hf`, `_ask_ollama`, `parse_storey_answer`, `manual_storey`, `process_stem`, `main` |
| **`scripts/element_analysis.py`** (28.8 KB) | one element, on click: crop, pixel stats, material guess, SigLIP2 attribute battery, re-detect | `crop_element`, `pixel_stats`, `material_guess`, `zero_shot_labels`, `attribute_battery`, `verify_class`, `redetect`, `element_summary`, `main` |
| **`scripts/describe_element.py`** (17.7 KB) | one element → VLM paragraph via Ollama moondream (or a cloud VLM if a key is set) | `build_prompt`, `parse_answer`, `cross_check`, `mine_tags`, `_ollama_generate`, `describe`, `main` |
| **`scripts/verify.py`** (7.8 KB, **classes**) | SigLIP2 zero-shot verdict per crop — the false-positive gate | `CropVerifier`, `_ManualSiglipProcessor`, `build_class_captions` |
| **`scripts/render.py`** (7.7 KB) | Pillow-only drawing (no OpenCV: no ARM64 Windows wheels) | `draw_boxes`, `draw_legend`, `render_annotated`, `render_mask_index`, `save_binary_masks`, `_mask_boundary` |
| **`scripts/photo_progress_summary.py`** (14.2 KB) | photo *n* vs photo *n−1*: net visible change, per-group deltas | `compare_captures`, `summarize_capture`, `summarize_sequence` |
| **`scripts/progress_summary.py`** (14.1 KB) | narrative text for a capture: deterministic core + optional LLM polish | `synthesize_deterministic_summary`, `query_ollama_summary`, `generate_summary` |
| **`scripts/element_attributes.py`** (3.1 KB) | tier-2 attribute battery (SigLIP2 only, no VLM) | `run_battery`, `summarize` |
| **`scripts/projects_store.py`** (5.8 KB) | multi-project store: one folder per site, index file, slug rules | `slugify`, `unique_slug`, `project_dir`, `create_project`, `touch_project`, `delete_project`, `update_project`, `list_projects` |
| **`scripts/setup.ps1`** | venv + PyTorch(CPU, ARM64 index) + requirements | — |
| **`tools/app_server.py`** (92.3 KB, 42 funcs, **2 classes**) | the app: static host + JSON API + job engine + DB mirror hook | `Handler`, `ThreadingServer`, `health`, `probe_engine`, `pending_list`, `build_element_crop`, `_refresh_data`, `_run_pipeline`, `_run_query`, `_identify_storeys`, `_spawn`, `_consume`, `main` |
| **`tools/serve_ui.py`** (1.2 KB) | minimal static-only UI host (no API) for a quick look | `main` |
| **`tools/pg_sync.py`** (16.8 KB) | PostgreSQL read-model mirror: schema, sidecar discovery, fresh-load with mtime gate, verify | `connect`, `_exec`, `ensure_schema`, `discover_sidecars`, `discover_projects`, `sync_project`, `load_payload_fresh`, `sync_after_refresh`, `delete_project_records`, `verify`, `main` |
| **`tools/pg_server.ps1`** (6.6 KB) | portable Postgres lifecycle: init / start / stop / status, generates passwords + `conn.json` | `New-Password`, `Start-PostgresDetached`, `init`, `start`, `stop`, `status` |
| **`tools/smoke_api.py`** (10.1 KB) | end-to-end API smoke test (upload → analyze → query → CSV) | `check`, `request`, `jrequest`, `wait_ready`, `poll_job`, `report`, `main` |
| **`tools/probe_prompts.py`** (7.4 KB) | evidence-based vocabulary: per-phrase hit counts + crop sheets | `probe_image`, `phrase_for`, `save_sheet`, `main` |
| **`tools/bench.py`** (7.3 KB) | A/B detector checkpoints on the same images | `load_gdino`, `bench_model`, `save_sheet`, `main` |
| **`tools/eval_detect.py`** (11.3 KB) | count-based evaluation against hand-counted ground truth | `run_pipeline`, `evaluate_instances`, `summarize`, `report_only`, `main` |
| **`tools/gt_sheet.py`** / **`gt_helper.py`** | build the human counting sheet / numbered crops that fill `eval/ground_truth.json` | `build_html`, `numbered_overlay`, `crop_sheet` |
| **`tools/check_env.py`** (3.7 KB) | environment verification (torch/Pillow/SAC state, device) | `main` |
| **`tools/download_models.py`** (4.8 KB) | fetch checkpoints into `models/hub` | `human`, `main` |
| **`tools/speed_ab.py`** (2.9 KB) | compare two run directories (stage timings, class counts) | `load_dir`, `main` |
| **`eval/_*_test.py`** | small regression scripts (floor ledger, summary text, gate) | — |

---

## 5. Runtime sequences

### 5.1 One analysis batch (the main path)

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser (ui/app.js)
    participant H as Handler :8000
    participant J as job thread
    participant P as pipeline.py (child)
    participant C as progress_counts (in-process)
    participant D as disk: projects/id
    participant G as PostgreSQL

    U->>H: POST /api/projects/id/analyze {mode}
    H->>H: _image_paths() → write outputs/_analysis_manifest.json
    H->>H: _JOB = {state: running}
    H-->>U: {ok, job}
    H->>J: start daemon thread
    par UI keeps polling
        U->>H: GET /api/job
        H-->>U: {stage, done, items, log tail}
    and worker runs
        J->>P: subprocess pipeline.py --manifest … --verify (or --fast / --deep-scan)
        P->>D: stem_instances.json, _annotated.png, _masks.png, masks/
        P-->>J: streamed stdout markers → _JOB
    end
    J->>D: storey_identify.py per capture → stem.storey.json
    J->>C: _refresh_data() → progress_counts.main()
    C->>D: data.json + progress_counts.csv
    J->>G: pg_sync.sync_after_refresh() (best effort — never raises)
    U->>H: GET /api/job → state: done
```

### 5.2 Clicking one element in the Inspector

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser
    participant H as Handler
    participant E as element_analysis.py
    participant V as describe_element.py
    participant O as Ollama :11434

    U->>H: GET …/captures/stem/elements/7/crop?size=768
    H->>H: build_element_crop() — Pillow crop of the original
    H-->>U: image/png
    U->>H: POST …/elements/7/analyze
    H->>E: subprocess — pixel stats + material guess + SigLIP2 zero-shot
    E-->>H: labels, attributes, confidence
    H->>H: merge into outputs/stem/elements/notes.json
    H-->>U: record JSON
    U->>H: POST …/elements/7/describe (optional, slower)
    H->>V: subprocess describe_element.py
    V->>O: POST /api/generate (model: moondream)
    O-->>V: text
    V-->>H: paragraph + mined tags + cross-check
    H->>H: persist in notes.json
    H-->>U: record JSON
    U->>H: POST …/elements/7/web {"q": "…"}
    H-->>U: search URL (the BROWSER opens it — no server-side outbound call)
```

### 5.3 The two read paths — and where Postgres really sits

```mermaid
sequenceDiagram
    autonumber
    participant U as Browser
    participant H as Handler
    participant D as disk
    participant G as PostgreSQL

    Note over U,G: A) Home dashboard — static, no DB, no models
    U->>H: GET /ui/data.json
    H-->>U: the file on disk (super().do_GET())
    Note over U,G: B) Open one project — the ONLY route that can touch Postgres
    U->>H: GET /api/projects/test-site2
    H->>G: pg_sync.load_payload_fresh()
    alt DB reachable AND payload not stale
        G-->>H: projects / captures / project_files
        H-->>U: served from PostgreSQL
    else DB down or file newer than the DB row
        H->>D: read projects/test-site2/data.json
        D-->>H: payload
        H->>G: sync file → DB (one-way), then serve
        H-->>U: served from disk
    end
    Note over U,G: C) Ask a question — never touches data.json or Postgres
    U->>H: POST /api/projects/test-site2/query {"query": "barrel"}
    H->>D: subprocess pipeline.py --query → queries/barrel/query.json
    H-->>U: job status
```

**Consequence worth knowing:** `data.json` (disk) is always the source of truth; PostgreSQL is a
one-way mirror that only accelerates path **B**. Stop Postgres and the site keeps working —
every other route reads JSON straight off disk.

---

## 6. Storage model — what is written where

### 6.1 On disk (the source of truth)

```
projects/
  index.json                     ← the project list the UI shows (list_projects)
  test-site2/                    ← one folder per site = one "workspace"
    project.json                 id, name, description, created/updated
    captures.json                the capture ledger: stem, date, label, storey, source
    plan.json                    OPTIONAL expected totals → true % complete
    data.json                    ★ the dashboard payload (progress_counts writes it;
                                   the server reads it when PG is unavailable)
    progress_counts.csv          the same numbers, for Excel
    uploads/                     original photos as uploaded (BIG; never rewritten)
    outputs/
      <stem>_instances.json      ★ detections: class, score, prompt, verify verdict,
                                   iou, box, area, centroid, mask path
      <stem>_annotated.png       masks + boxes + labels + legend
      <stem>_boxes.png           boxes only
      <stem>_masks.png           flat index-coloured mask map
      <stem>/masks/<i>__<class>.png
      <stem>.storey.json         floor anchor (+ the VLM attempt log)
      <stem>.summary.json        cached progress narrative
      <stem>/elements/notes.json ★ manual notes + AI read-out + web lookups per element
      _analysis_manifest.json    the batch handed to pipeline.py
    queries/
      <slug>/query.json          one free-text search: phrase, per-capture hits
      <slug>/<stem>_annotated.png + *_instances.json

config/                          shared, not per project
  classes.json                   the taxonomy: prompts, thresholds, geometry, colours, profiles
  class_labels.json              class → headline group (Columns / Walls / Floors …) + colours
  captures.json                  legacy/global capture ledger (root layout)
  plan.json  settings.json       expected totals · UI capability switches + VLM provider
  prompt_candidates.json  query_prompts.json

outputs/  uploads/  queries/     the legacy root layout (no project selected)
ui/data.json                     the dashboard payload for the legacy root layout
models/hub/                      HuggingFace cache: GDINO, MM-GDINO, SAM2.1, SigLIP2, moondream2
eval/  notebooks/  docs/         ground truth + sheets, the Kaggle notebook, taxonomy & this file
```

Everything the UI renders is in a `★` file. There is no database of record: copy the folder and
you have copied the project.

### 6.2 PostgreSQL — the optional read model

Not a second source of truth: `payload` is the *whole* JSON file as `jsonb` (lossless, so a
restore is possible), and the scalar columns are just SQL-friendly extracts of the numbers you
would otherwise grep out of `data.json`. Schema `site`, three tables:

```mermaid
erDiagram
    site_projects ||--o{ site_captures : project_id
    site_projects ||--o{ site_project_files : project_id

    site_projects {
        text project_id PK
        text name
        text source_path
        double source_mtime
        text mode
        int n_captures
        jsonb payload
        timestamptz migrated_at
        timestamptz updated_at
    }
    site_captures {
        text project_id PK
        int seq PK
        text stem
        text date
        text label
        text image
        text storey
        int active_floor
        text floor_anchor_source
        bool floor_transition
        int n_detections
        int n_confirmed
        int n_unconfirmed
        double mean_score
        jsonb payload
    }
    site_project_files {
        text project_id PK
        text rel_path PK
        double source_mtime
        jsonb payload
        timestamptz updated_at
    }
```

```
flow one-way (there is no reverse path):

  projects/<id>/data.json ──sync_project()──▶ site.projects.payload (jsonb)
  captures.json           ──sync_project()──▶ site.captures (1 row per capture, seq order)
  project.json/plan.json  ──discover_sidecars + sync_project()──▶ site.project_files

read-back: GET /api/projects/<id> ──load_payload_fresh()──▶ site.projects.payload
           (served only if source_mtime is not older than the file on disk)

credentials: %LOCALAPPDATA%\pgserver\conn.json  ← deliberately OUTSIDE the project root,
             because the app server exposes that whole root over HTTP.
driver:      pg8000 (pure Python, no libpq, no psycopg, no C build step).
```

Indexes exist for reporting, not for the app: `(project_id, active_floor)`,
`(floor_anchor_source)`, `(date)`, and a GIN index on `site.projects.payload`.

---

## 7. Entry points — how to run each part

```powershell
# ── the app (the only thing that needs to be running) ────────────────────────────────
.\.venv\Scripts\python.exe tools\app_server.py              # → http://localhost:8000/ui/
.\.venv\Scripts\python.exe tools\app_server.py --port 8123  # --host / --port / bare port
.\.venv\Scripts\python.exe tools\serve_ui.py                # static UI only, no /api/* (quick look)

# ── the domain, standalone from a terminal ──────────────────────────────────────────
.\.venv\Scripts\python.exe scripts\pipeline.py --images sample_images --out outputs
.\.venv\Scripts\python.exe scripts\pipeline.py --images sample_images --verify
.\.venv\Scripts\python.exe scripts\pipeline.py --images sample_images --fast
.\.venv\Scripts\python.exe scripts\pipeline.py --profile structure --groups columns,walls,slabs `
        --pass-mode groups --tile 1024 --tile-overlap 0.2 --limit 5 --no-masks
.\.venv\Scripts\python.exe scripts\storey_identify.py --out outputs --provider auto   # hf | ollama
.\.venv\Scripts\python.exe scripts\progress_counts.py --out outputs                   # rebuild data.json
.\.venv\Scripts\python.exe scripts\element_analysis.py …
.\.venv\Scripts\python.exe scripts\describe_element.py …

# ── the optional PostgreSQL mirror ──────────────────────────────────────────────────
.\tools\pg_server.ps1 init      # portable server + generated password → %LOCALAPPDATA%\pgserver
.\tools\pg_server.ps1 start     # 127.0.0.1:5432
.\tools\pg_server.ps1 status
.\.venv\Scripts\python.exe tools\pg_sync.py --verify          # → VERIFY_OK (projects/captures/sidecars)
.\.venv\Scripts\python.exe tools\pg_sync.py                   # sync everything now
.\tools\pg_server.ps1 stop

# ── tuning, eval, checks ────────────────────────────────────────────────────────────
.\.venv\Scripts\python.exe tools\probe_prompts.py --images sample_images --chunk 1 --threshold 0.12 --text-threshold 0.10
.\.venv\Scripts\python.exe tools\bench.py --models tiny,base,mm-tiny
.\.venv\Scripts\python.exe tools\eval_detect.py …
.\.venv\Scripts\python.exe tools\check_env.py                 # SAC / torch / device
.\.venv\Scripts\python.exe tools\smoke_api.py --no-search      # end-to-end API test
.\scripts\setup.ps1                                           # first-time setup
```

### "I want to change X → open Y"

| Want to change | Edit |
|---|---|
| which objects are detected, thresholds, colours, profiles | `config/classes.json` |
| the vocabulary the detector is asked for | `config/classes.json` (`prompts`) — pick phrases with `tools/probe_prompts.py` first |
| how classes roll up into Columns / Walls / Floors | `config/class_labels.json` |
| expected totals → true % complete | `config/plan.json` (empty = relative-only) |
| floor numbering / cumulative counts | `scripts/progress_counts.py` (+ `captures.json` `storey` always wins) |
| the narrative wording | `scripts/progress_summary.py` (deterministic core, LLM optional) |
| which VLM is used / turn off the web-lookup buttons | `config/settings.json` |
| a new API route or UI behaviour | `tools/app_server.py` (`Handler._do_get` / `_do_post`) + `ui/app.js` |
| the dashboard payload shape | `scripts/progress_counts.py` then mirror the reader in `ui/app.js` |
| the DB mirror | `tools/pg_sync.py` (`DDL`, `sync_project`, `load_payload_fresh`) |

---

## 8. Follow-the-thread cheat sheet and operational notes

### 8.1 Where to start reading (anchors as of this revision)

| What you see in the browser | First stop in the code |
|---|---|
| the dashboard's numbers | `ui/app.js` → `data.json` (static) → written by `scripts/progress_counts.py` `main()` |
| the project cards | `app_server.py:1155` → `projects_store.list_projects()` |
| a project's whole payload | `app_server.py:1157-1183` → `pg_sync.load_payload_fresh()`, else that project's `data.json` |
| the progress bar while analyzing | `app_server.py:1072` (`/api/job`) reading `_JOB`, filled by `_consume` from child stdout |
| pressing **Analyze** | `app_server.py:1945` (route) → `_run_pipeline()` (`app_server.py:890`) |
| asking a question | `app_server.py:1434` (route) → `_run_query()` (`app_server.py:919`) |
| the floor number of a photo | `app_server.py:871` (`_identify_storeys`) → `scripts/storey_identify.py` |
| an element crop in the Inspector | `app_server.py:1265-1288` → `build_element_crop()` |
| an element's AI read-out | `app_server.py:1506-1551` → `scripts/element_analysis.py` |
| an element's paragraph | `app_server.py:1609-1679` → `scripts/describe_element.py` → Ollama |
| a capture's narrative | `app_server.py:1800-1845` → `progress_summary.generate_summary()` |
| the red/green engine banner | `app_server.py:1070` (`/api/health`) → `probe_engine()` (`app_server.py:156`) |
| the detections themselves | `scripts/pipeline.py` `detect` / `detect_passes` / `process_image`; verify at `:290` and `:771` |
| the false-positive gate | `scripts/verify.py:36` `CropVerifier.verify` (+ `_ManualSiglipProcessor` fallback) |
| counts, deltas, floor bands | `scripts/progress_counts.py` `aggregate_capture`, `assign_floor_sequence`, `main` |
| the DB mirror | `tools/pg_sync.py` `sync_project` (≈`:230-260`), `load_payload_fresh` (≈`:280`), `verify` (≈`:354`) |

### 8.2 Operational notes that are true today

1. **Postgres has no autostart.** No scheduled task matches `postgres|pgserver`, and the Startup
   folder holds only `desktop.ini` and an Ollama shortcut → after a reboot run
   `.\tools\pg_server.ps1 status` and, if needed, `.\tools\pg_server.ps1 start`.
   Nothing except `GET /api/projects/<id>` is affected while it is down.
2. **`Start-PostgresDetached()` exists but is unused.** It launches `pg_ctl` through
   `DETACHED_PROCESS|CREATE_NEW_PROCESS_GROUP` (`pg_server.ps1:45-58`) precisely so a closed
   console cannot kill the database, yet `init` (`:78`), `start` (`:117`) and `restart` (`:135`)
   still call the plain `& $pgctl -D $Data -w start`. Wiring the detached helper into those
   branches is a one-line change per branch.
3. **`pg8000` is undeclared.** `tools/pg_sync.py` needs it, `requirements.txt` does not list it,
   so a fresh environment silently loses the DB mirror (the app still runs — the mirror is
   best-effort by design).
4. **The DB can never break a request.** `sync_after_refresh` / `delete_project_records` are
   documented "Never raises"; failures are logged and swallowed.
5. **One dead row:** there is no `projects/root/` folder, so `GET /api/projects/root` 404s while a
   `root` row can still exist in `site.projects`.
6. **No authentication.** The API is a localhost demo (that is also why `conn.json` deliberately
   lives in `%LOCALAPPDATA%\pgserver`, outside the HTTP-exposed project root). Do not bind it to
   a public interface as-is.

---

See also: [`docs/taxonomy.md`](taxonomy.md) for the class taxonomy rationale and the IFC
mapping. Diagrams here are hand-written to stay renderer-free apart from the Mermaid blocks.

