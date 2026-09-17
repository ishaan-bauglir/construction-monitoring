# Structural element taxonomy

Three structural elements — `column`, `wall`, `slab` (floors + roofs merged).
This was reduced from 24 classes on purpose: Grounding DINO returns only the
highest-scoring span per box, so long prompt lists *cannibalize* each other —
the probe showed `a concrete column`/`a concrete pillar` scoring 0 hits in a
12-phrase chunk while `a reinforced concrete column` fired 23-36 boxes on the
same photos. Fewer classes, lower per-class thresholds, tiling and a
containment dedupe recovered what the old 0.22+ cutoffs were discarding.

Concrete-vs-masonry (wall) and floor-vs-roof (slab) distinctions live in the
returned prompt text, stored per detection as `prompt` in `instances.json` —
not in extra classes.

Classes live in `config/classes.json`; prompt variants must be validated with
`tools/probe_prompts.py --chunk 1` (one phrase per forward pass), not guessed.

## Classes

| class | group | metric | IFC | prompts (probe-informed) | thresholds | geometry |
|---|---|---|---|---|---|---|
| column | columns | count | IfcColumn | a reinforced concrete column · a concrete column · a concrete pillar · a column under construction | box 0.12 / text 0.10 | min_ratio 1.10, min_area 0.01%, max_area 35% |
| wall | walls | area | IfcWall | a vertical concrete wall · a concrete wall · a concrete block wall · a red brick wall · a brick masonry wall | box 0.14 / text 0.10 | min_area 0.2%, max_area 80% |
| slab | slabs | area | IfcSlab | a concrete ceiling · a concrete floor plate · a suspended concrete slab · a concrete roof slab | box 0.15 / text 0.10 | min_area 1%, max_area 90% |

Floors and roofs are one class: a floor soffit and a roof slab are visually
identical mid-construction, and a separate roof class duplicated slab
detections on whole-frame shots. Concrete and masonry walls are one class for
the same reason; the sub-type is readable from `prompt`.

## Why the thresholds are low (probe evidence)

`outputs/_probe/` (threshold 0.12, text 0.10, max_side 1024): a reinforced
concrete column fires 23-36 boxes per image but its best box scores only
~0.22-0.28; walls reach 0.32-0.40, slabs 0.30-0.50. With the old 0.22-0.24
cutoffs, ~90% of column proposals were discarded before geometry filters ever
ran — the 3-4 detected columns were the tip of a long score tail. So per-class
box thresholds now sit at the bottom of each class's observed score range, and
false positives are handled downstream:

* `containment_dedupe: 0.85` — drop a box that sits >=85% inside a
  higher-scoring same-class box (one wall used to come out as 13 strips).
* `max_per_class: 200` — a ~50-column frame hit the old cap of 30.
* `tile: enabled, 1024, overlap 0.25` — a 2000x900 photo was detected at
  1024x461 (0.5 linear scale); tiling runs ~1024x900 crops at native
  resolution. ~3x detection cost, still ~1 min/image on CPU in a single pass.
* `pass_mode: single` — one GDINO pass for all three classes (short prompt,
  minimal cross-class confusion). `--groups columns,walls,slabs` and
  `--pass-mode groups` still work.
* `--verify` (SigLIP2) — crop verification with distractors (sky, ground,
  road, scaffolding, person); run in `flag` mode first, review, then switch
  `verification.action` to `drop`.

## Probe protocol

1. Edit `config/prompt_candidates.json` (one line per candidate phrase).
2. `.\.venv\Scripts\python.exe tools\probe_prompts.py --images sample_images --chunk 1 --threshold 0.12 --text-threshold 0.10`
   -> `outputs/_probe/<stem>_probe.json` + `<stem>_sheet.png` (crops per phrase).
3. Keep phrases that fire on the *right* element with the highest max_score;
   drop near-duplicates that only cannibalize. Mirror survivors into the
   `prompts` arrays in `config/classes.json`.
4. Before changing `detection.model_id`, A/B checkpoints with
   `tools/bench.py --models tiny,base,mm-tiny --sheet`.

Phrases pruned by earlier probes (fired on the wrong things): `a pile cap`/
`a raft foundation` (people, mixer), `ventilation ducting`/`an electrical
conduit`/`a pipe sleeve` (formwork, sky, crane), `a curtain wall`/`glazed
facade panels`/`a cladding panel` (brick walls), `ceramic floor tiles`/
`a floor screed` (block stacks, sand), `a waterproofing membrane` (people),
`a tie beam`/`a plinth beam`/`a lintel above a window`/`a beam soffit`
(columns, openings, sky), `a precast concrete column` (duplicated column).

## Reading progress from detections

`metric: count` (column) gives storey-level counts; `metric: area` (wall,
slab) gives relative coverage shares. The raw->finished stage transition shows
up in prompts (`a column under construction` vs `a reinforced concrete
column`). Oblique photos have no reliable absolute m2, so treat areas as
*relative* indicators until a fixed camera position or BIM reference is added.

## Known limits (zero-shot)

* Column scores top out around 0.25-0.35 on small/raw elements — count
  exactness is not guaranteed. The planned upgrade is fine-tuning
  MM-Grounding-DINO on ~200-300 own labelled photos; the 3-class scheme makes
  that labelling ~8x cheaper than the old 24-class one.
* Slab-vs-ground and wall-vs-frame confusion still occurs: run with `--verify`
  and review `*_sheet.png` / `*_annotated.png`.

Indicative IFC mapping: column->IfcColumn, wall->IfcWall, slab->IfcSlab.
