# Construction Site Progress Monitoring (local, CPU, Windows-on-ARM64)


Detects and segments **three structural elements** — columns, walls (concrete
+ masonry), slabs (floors + roofs) — the things that mark construction
progress, using **Grounding DINO** (open-vocabulary text-prompt detection) +
**SAM2** (box-prompted segmentation), rendered with distinct colors per
element. Runs fully local on a Snapdragon X laptop (no CUDA) using native
ARM64 PyTorch CPU wheels.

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

or manually:

```powershell
winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements
& "$env:LOCALAPPDATA\Programs\Python\Python312-arm64\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip setuptools wheel
# torch has NO win_arm64 wheels on PyPI -> install from the PyTorch index:
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.14.0+cpu
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\check_env.py
.\.venv\Scripts\python.exe tools\download_models.py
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
`--limit`, `--device`.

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

## Progress UI (counts vs previous capture)

Counts element groups per capture, diffs each capture against the previous
one, and serves an OpenSpace-styled static dashboard (dark, single panel):
headline count cards with delta badges, annotated image viewer with layer
toggles + mask opacity slider, per-capture charts, delta table, timeline.

```powershell
# rebuilds ui/data.json + outputs/progress_counts.csv, then serves http://localhost:8000/ui/
.\.venv\Scripts\python.exe tools\serve_ui.py
```

* `scripts/progress_counts.py` — stdlib only (works even with SAC blocking
  torch/Pillow): counts per class/group, distinct level bands from `centroid.y`
  ("floors"), frame coverage from `area_px`, deltas vs previous capture,
  `pct_relative` (count ÷ best-observed) and `pct_plan` (count ÷ expected).
* `config/captures.json` — per-image `{date, label, zone, storey}`; empty
  fields fall back to file mtime, so ordering always works.
* `config/plan.json` — **optional** expected totals, e.g.
  `{"Columns": 40, "Walls": 60, "Floors": 8}`. Empty `{}` = relative-only mode
  (the default); any value present switches that group to a true % complete.
* `config/class_labels.json` — maps detection class names (old 19-class or new
  3-class taxonomy) to headline groups + colors; the UI reads whatever the
  newest `*_instances.json` contains, so no UI changes when detection changes.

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

