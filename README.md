# Construction Site Progress Monitoring (local, CPU, Windows-on-ARM64)

# Verification

End-to-end API smoke test (starts its own server on port 8137, exercises every
route the UI uses, runs one real free-text search through Grounding DINO + SAM2,
cleans up after itself; skips the slow model leg with `--no-search`):

    .venv\Scripts\python.exe tools\smoke_api.py

All checks must pass (exit code 0) before any deploy.


Detects and segments **three structural elements** — columns, walls (concrete
+ masonry), slabs (floors + roofs) — the things that mark construction
progress, using **Grounding DINO** (open-vocabulary text-prompt detection) +
**SAM2** (box-prompted segmentation), rendered with distinct colors per
element. Everything except the optional Yandex lookup buttons runs fully local on
a Snapdragon X laptop (no CUDA) using native ARM64 PyTorch CPU wheels.

**Per-element inspection** — click any box in the viewer and every element can
carry your own working data. All of it travels into the CSV export:

* **Your note** — free text stored beside the element (`notes.json`). Records are
  matched by class + box overlap rather than by index, so a note survives a
  re-analysis that renumbers every detection and nudges the boxes.
* **Run AI analysis** — pixel profile + SigLIP2 zero-shot labels + class check in
  one pass, plus a plain-language summary assembled from those numbers (no
  language model, so the wording is reproducible and every claim is traceable).
  The result is stored with the element and shown again on later clicks.
* **🔎 Search Yandex for this** — opens Yandex Images for the best text evidence
  available: SigLIP2's top label, else detector class + prompt. Text-based only —
  your browser sends the phrase when the tab opens, the server never makes an
  outbound request and records just the query/URL for the CSV, so no API key is
  needed. Uploading the crop itself (image-based reverse search) is not enabled;
  the earlier Google Lens attempt was removed because Google 403s the results
  page for any session it does not treat as a real browser.
* **Isolate object** — when a SAM mask exists, the element is composited on
  neutral grey (mask bbox, tightly framed) instead of the padded box crop. Search
  hits have no per-instance masks, so the toggle is disabled there.
* **Crop tightness slider (0–20 %)** — narrows the inspected crop; cached per pad
  value.
* `GET /api/settings` (`config/settings.json`, per-project override) can switch
  the lookup buttons off for a strict offline install.
* **Export elements CSV** — one row per element with class, score, IoU, box, area,
  centroid, prompt, your note, the AI read-out and the recorded lookup. Written
  with the stdlib csv module on the server, so a note containing commas, quotes
  or newlines stays intact (the older browser-side exporter strips commas from
  every cell, which would mangle exactly that text).

The taxonomy was deliberately collapsed from 24 classes to 3: GDINO returns
only the highest-scoring span per box, so long prompt lists cannibalize each
other's scores (probe evidence in `docs/taxonomy.md`). Fewer classes + lower
per-class thresholds + tiling recovered the detections a 0.22+ cutoff was
discarding. Sub-types (concrete vs masonry wall, floor vs roof) are kept in
the per-detection `prompt` field of `instances.json`.

```
sample_images/                 input photos
config/classes.json            3 classes: prompt variants, thresholds,
                               geometry filters, colors, profiles
config/prompt_candidates.json  candidate phrases for the probe tool
scripts/pipeline.py            main pipeline (tiled detect -> segment ->
                               verify -> render -> json)
scripts/verify.py              SigLIP2 zero-shot crop verification
scripts/render.py              Pillow-only drawing helpers (no OpenCV on ARM64)
tools/probe_prompts.py         prompt tuning: per-phrase hit counts + crop sheet
tools/bench.py                 A/B detector checkpoints (tiny/base/mm-*)
tools/download_models.py       fetch checkpoints into .\models
tools/check_env.py             environment verification
docs/taxonomy.md               taxonomy rationale + IFC mapping + tuning notes
outputs/                       annotated images, masks, instances.json
```

## Setup (first time only)

```powershell
.\scripts\setup.ps1
```

```powershell
winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements
& "$env:LOCALAPPDATA\Programs\Python\Python312-arm64\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip setuptools wheel
# torch has NO win_arm64 wheels on PyPI -> install from the PyTorch index:
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.14.0+cpu
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\check_env.py
.\.venv\Scripts\python.exe tools\download_models.py --vlm
```

## Linux GPU Server Deployment (Automated Setup & Model Download)

On a Red Hat / AlmaLinux / Ubuntu NVIDIA GPU server (e.g. H200 / CUDA):

```bash
git pull origin main
sudo ./deploy/install.sh
```

`deploy/install.sh` automatically:
1. Provisions Python virtual environment with CUDA-accelerated PyTorch (`requirements/linux-cuda.txt`).
2. Downloads detector and segmentation model checkpoints (`tools/download_models.py`).
3. Automatically triggers download of the local hardware-tier VLM: pulls **`qwen2.5-vl:72b`** (or **`qwen2.5-vl:7b`**) on GPU servers, and **`moondream`** on CPU.
4. Executes `tools/preflight.py` to verify driver, GPU hardware, kernel compatibility, and installed models.
5. Configures and launches the systemd service.

To manually pull or verify models at any time:
```bash
.venv/bin/python tools/download_models.py --vlm
.venv/bin/python tools/preflight.py
```

## Run

```powershell
# default: 3 classes, one GDINO pass, tiled detection on high-res photos
.\.venv\Scripts\python.exe scripts\pipeline.py --images sample_images --out outputs

# quick iteration (single pass, no tiling, no verification) - smoke tests only
.\.venv\Scripts\python.exe scripts\pipeline.py --images sample_images --fast

# add SigLIP2 crop verification for false-positive control (flag mode: verdicts recorded, nothing dropped)
.\.venv\Scripts\python.exe scripts\pipeline.py --images sample_images --verify
```

CLI: `--profile structure|all`, `--groups columns,walls,slabs`,
`--pass-mode single|groups`, `--tile N --tile-overlap F` (0 = off), `--verify`,
`--fast`, `--max-side`, `--gdino`, `--sam2`, `--box-threshold`,
`--text-threshold` (the last two also override per-class values), `--no-masks`,
`--limit`, `--device`, `--no-storey` (skip the VLM floor anchor after analysis).

After each analysis batch the pipeline calls
`scripts/storey_identify.py` once per capture, which writes
`outputs/<stem>.storey.json`; `scripts/progress_counts.py` reads that record
(and any manual `captures.json` `storey`, which always wins) to number the
floors, so per-floor cumulative counts stay anchored when the camera moves up
to the rising floor.  Re-run it on its own with:

```powershell
.\.venv\Scripts\python.exe scripts\storey_identify.py --out outputs --provider auto
```

## Prompt tuning workflow (the important part)

1. Probe candidate phrases at a low threshold:
   `.\.venv\Scripts\python.exe tools\probe_prompts.py --images sample_images --chunk 1 --threshold 0.12 --text-threshold 0.10`
   -> `outputs/_probe/<image>_probe.json` + `<image>_sheet.png` (per-phrase hit
   counts, top scores, sample crops).
2. Keep the phrases that fire on the right things; put them into the class
   `prompts` arrays in `config/classes.json`.
3. Re-run the pipeline; pick the detector with:
   `.\.venv\Scripts\python.exe tools\bench.py --models tiny,base,mm-tiny`
   (`tiny`/`base` = IDEA-Research Grounding DINO, `mm-*` = OpenMMLab
   MM-Grounding-DINO — stronger on dense/thin objects).

## Outputs (per image `<stem>`)

| File | Content |
|---|---|
| `<stem>_annotated.png` | masks + colored boxes + labels + legend |
| `<stem>_boxes.png` | boxes + labels + legend only |
| `<stem>_masks.png` | flat index-colored mask map |
| `<stem>\masks\<i>__<class>.png` | individual binary masks |
| `<stem>_instances.json` | class, score, matched prompt, SigLIP2 verify verdict, iou, box, area, centroid, mask path; plus taxonomy metadata |

## Progress UI (photo-to-photo summaries)

Each analyzed photo is compared with the immediately previous photo in capture
order. The dashboard reports both the **net visible change** and the
**positive additions** by group. A lower visible count is treated as reduced
visibility, not as confirmed physical removal. The same per-photo comparisons
are compiled into a `final_summary` for the whole project.

```powershell
# rebuilds ui/data.json + outputs/progress_counts.csv, then serves http://localhost:8000/ui/
.\.venv\Scripts\python.exe tools\serve_ui.py
```

* `scripts/photo_progress_summary.py` — stdlib-only photo comparison layer.
  It creates `summary` and `progress_vs_previous` for every capture and
  `final_summary` for the full sequence. It does not use floor identity or the
  older cumulative-floor ledger for these summaries.
* `scripts/progress_counts.py` — reads each `outputs/*_instances.json`, counts
  confirmed detections by group, compares each capture with the previous
  capture, and writes the dashboard payload plus CSV. The older floor fields
  remain in the raw payload for compatibility, but they are not the headline
  progress metric.  Within the floor ledger a floor counts as **complete only
  when its deck was actually seen** (slab evidence): a storey anchor labels the
  active floor but never completes floors by number, and `floors_seen` counts
  the floor levels the sequence has observations for.
* `scripts/storey_identify.py` — optional floor evidence generator; it is not
  required for photo-to-photo summaries.  Auto (VLM) readings are marked
  "unverified" where the summaries cite them; a manual `captures.json`
  `storey` always overrides them.
* `config/captures.json` — per-image `{date, label, zone, storey}` metadata;
  empty dates fall back to file mtime so capture order remains deterministic.
* `config/plan.json` — optional expected totals, e.g.
  `{"Columns": 40, "Walls": 60, "Floors": 8}`. Empty `{}` means relative
  progress only.
* `config/class_labels.json` — maps detection class names to headline groups
  and colors; the UI reads the newest instances JSON dynamically.

## Tuning (`config/classes.json`)

* per class: `prompts` (variants — more variants = better recall but longer
  prompts; keep the ones the probe confirms), `ifc`, `metric`,
  `box_threshold`/`text_threshold` (per-class; each GDINO pass uses the
  minimum across classes in the pass), `min_ratio`/`max_ratio` (elongation
  filter — columns tall, slabs wide), `min_area_frac`/`max_area_frac`
  (rejects full-frame junk), `verify` (captions for the crop verifier).
* global: `detection.tile` (sliding window for thin/small elements on
  high-res photos), `detection.iou_dedupe`, `verification`
  (`action: flag|drop`, `min_class_score`).

## Roadmap

1. **Progress metrics** — per-image `progress.json`: counts by class/storey,
   mask-area shares, CSV timeline + deltas between capture dates.
2. **VLM phase** — per-image/per-element descriptions & risk notes. CPU-viable:
   `SmolVLM-256M/500M-Instruct`; upgrade: Qwen2.5-VL-3B or a hosted VLM API.
3. **Website phase** — Flask + static gallery over `outputs/` with per-class
   filters and mask-opacity slider; `instances.json` carries everything needed.
4. **Fine-tuning (if zero-shot recall stalls)** — label ~200-300 of your own
   site photos, fine-tune MM-Grounding-DINO on a rented/Colab GPU, drop the
   checkpoint into `models/` and point `detection.model_id` at it.
5. **NPU phase (optional)** — export to ONNX and run via `onnxruntime-qnn`
   (Hexagon HTP); ships win_arm64 wheels.

