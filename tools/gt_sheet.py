"""Ground-truth counting sheet — the fastest way to fill eval/ground_truth.json.

Renders a local HTML page showing each photo in the ground-truth file (plus,
if present, the annotated output of a previous run next to it, so you can
also count obviously-wrong boxes), with number inputs for the true count of
each class. Clicking "Build JSON" produces the completed ground_truth.json
text, ready to copy or download.

Usage:
  python tools/gt_sheet.py                    # -> eval/gt_sheet.html
  python tools/gt_sheet.py --gt eval/ground_truth.json --out eval/gt_sheet.html

stdlib + Pillow only (Pillow is already a project dependency).
"""

from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "eval" / "runs"


def embed(path: Path, max_side: int = 1500, quality: int = 82) -> str | None:
    if not path.exists():
        return None
    try:
        im = Image.open(path)
        im.load()
        im = im.convert("RGB")
    except Exception as exc:  # unreadable / corrupt image
        print(f"  [skip] {path.name}: {exc}")
        return None
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def class_hint(cls: dict) -> str:
    prompts = cls.get("prompts") or []
    return f"{cls['name']} — {'; '.join(prompts[:3])}"


def _cards(photos: list[dict], classes: list[dict], tags: list[str]) -> str:
    cards = []
    for ph in photos:
        stem = ph["stem"]
        panes = []
        src_b64 = embed(ROOT / ph["file"])
        if src_b64:
            panes.append(
                '<figure><figcaption>photo (count these)</figcaption>'
                f'<img src="data:image/jpeg;base64,{src_b64}" alt="{stem}"></figure>'
            )
        for tag in tags:
            ann_b64 = embed(RUNS / tag / f"{stem}_annotated.png")
            if ann_b64:
                panes.append(
                    f'<figure><figcaption>{tag} output '
                    f'(count obviously-wrong boxes)</figcaption>'
                    f'<img src="data:image/jpeg;base64,{ann_b64}" '
                    f'alt="{stem} {tag}"></figure>'
                )

        counts = ph.get("true_counts") or {}
        count_inputs = "".join(
            '<label class="cnt"><span>{}</span>'
            '<input type="number" min="0" step="1" data-stem="{}" '
            'data-kind="true" data-key="{}" value="{}"></label>'.format(
                c["name"], stem, c["name"],
                "" if counts.get(c["name"]) is None else counts[c["name"]])
            for c in classes
        )
        wrong = ph.get("wrong_boxes") or {}
        wrong_inputs = "".join(
            '<label class="cnt"><span>{} wrong boxes</span>'
            '<input type="number" min="0" step="1" data-stem="{}" '
            'data-kind="wrong" data-key="{}" value="{}"></label>'.format(
                t, stem, t, "" if wrong.get(t) is None else wrong[t])
            for t in tags
        )

        cards.append(
            f'<section class="card"><h2>{stem} <code>{ph["file"]}</code></h2>'
            f'<div class="panes">{"".join(panes)}</div>'
            f'<div class="inputs">{count_inputs}{wrong_inputs}</div>'
            f'</section>'
        )
    return "".join(cards)


# Plain (non-f) strings with %%TOKEN%% placeholders so CSS/JS braces stay literal.
_PAGE = (
    """<!doctype html>
<meta charset="utf-8">
<title>Ground-truth counting sheet</title>
<style>
 :root { color-scheme: dark; }
 body { margin:0; padding:24px; background:#111418; color:#e8eaed;
        font:14px/1.5 "Segoe UI",system-ui,sans-serif; }
 h1 { font-size:19px; margin:0 0 6px; }
 .note { color:#9aa0a6; max-width:1100px; margin-bottom:10px; }
 ul.hints { color:#9aa0a6; font-size:13px; margin:0 0 16px; }
 .card { background:#171b21; border:1px solid #262c34; border-radius:10px;
         padding:14px; margin:0 0 18px; }
 .card h2 { font-size:15px; margin:0 0 10px; }
 code { color:#8ab4f8; font-size:12px; }
 .panes { display:flex; gap:14px; flex-wrap:wrap; }
 figure { margin:0; flex:1 1 420px; }
 figcaption { color:#9aa0a6; font-size:12px; margin-bottom:6px; }
 img { width:100%; border-radius:8px; border:1px solid #262c34; }
 .inputs { display:flex; gap:12px; flex-wrap:wrap; margin-top:12px; }
 .cnt { background:#1d232b; border:1px solid #2b323c; border-radius:8px;
        padding:8px 10px; display:flex; gap:8px; align-items:center; }
 .cnt span { color:#c7ccd3; font-size:13px; }
 .cnt input { width:78px; background:#0f1216; border:1px solid #333c47;
              color:#e8eaed; border-radius:6px; padding:5px 7px; }
 button { background:#0A84FF; color:#fff; border:0; border-radius:8px;
          padding:9px 15px; font-size:14px; cursor:pointer; }
 button.alt { background:#2b323c; }
 #out { width:100%; height:260px; margin-top:12px; background:#0f1216;
        color:#c7ccd3; border:1px solid #333c47; border-radius:8px;
        padding:10px; font:12px/1.5 Consolas,monospace; }
 .bar { position:sticky; bottom:0; background:#111418;
        padding:12px 0 0; border-top:1px solid #262c34; }
</style>
<h1>Ground-truth counting sheet</h1>
<p class="note">Count what you can actually see in each photo, then press
<b>Build JSON</b> and save the result over <code>eval/ground_truth.json</code>.
Leave a field empty if you are unsure — the eval reports "not hand-counted"
for that class instead of inventing a number. Class meaning:</p>
<ul class="hints">%%HINTS%%</ul>
%%CARDS%%
<div class="bar">
  <button onclick="build()">Build JSON</button>
  <button class="alt" onclick="dl()">Download ground_truth.json</button>
  <button class="alt" onclick="cp()">Copy</button>
</div>
<textarea id="out" spellcheck="false" placeholder="JSON appears here"></textarea>
"""
    """<script>
const GT = %%GT%%;
function build() {
  const g = JSON.parse(JSON.stringify(GT));
  document.querySelectorAll("input[data-kind]").forEach(function (el) {
    const ph = g.photos.find(function (p) { return p.stem === el.dataset.stem; });
    if (!ph) return;
    const v = el.value.trim();
    const n = v === "" ? null : Number(v);
    if (el.dataset.kind === "true") {
      ph.true_counts = ph.true_counts || {};
      ph.true_counts[el.dataset.key] = (n === null || isNaN(n)) ? null : n;
    } else {
      ph.wrong_boxes = ph.wrong_boxes || {};
      ph.wrong_boxes[el.dataset.key] = (n === null || isNaN(n)) ? null : n;
    }
  });
  const txt = JSON.stringify(g, null, 2);
  document.getElementById("out").value = txt;
  return txt;
}
function dl() {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([build()], { type: "application/json" }));
  a.download = "ground_truth.json";
  a.click();
}
function cp() {
  navigator.clipboard.writeText(build()).then(
    function () { alert("Copied ground_truth.json to clipboard"); },
    function () { alert("Copy failed - select the JSON text and copy manually"); });
}
</script>
"""
)


def build_html(gt: dict, classes: list[dict]) -> str:
    photos = gt.get("photos", [])
    tags: list[str] = []
    for ph in photos:
        for t in (ph.get("wrong_boxes") or {}):
            if t not in tags:
                tags.append(t)
    hints = "".join(f"<li>{class_hint(c)}</li>" for c in classes)
    return (_PAGE
            .replace("%%HINTS%%", hints)
            .replace("%%CARDS%%", _cards(photos, classes, tags))
            .replace("%%GT%%", json.dumps(gt, ensure_ascii=False)))


def main() -> int:
    ap = argparse.ArgumentParser(description="ground-truth counting sheet")
    ap.add_argument("--gt", default=str(ROOT / "eval" / "ground_truth.json"))
    ap.add_argument("--out", default=str(ROOT / "eval" / "gt_sheet.html"))
    args = ap.parse_args()

    gt_path = Path(args.gt)
    if not gt_path.exists():
        print(f"ground truth not found: {gt_path}")
        return 2
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    classes = json.loads(
        (ROOT / "config" / "classes.json").read_text(encoding="utf-8")
    )["classes"]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(build_html(gt, classes), encoding="utf-8")
    n = len(gt.get("photos", []))
    run_tags = sorted(p.name for p in RUNS.iterdir()) if RUNS.exists() else []
    print(f"wrote {out_path} ({n} photo(s), {out_path.stat().st_size // 1024} KB)")
    print(f"run tags available as evidence: {run_tags or 'none'}")
    print("open it in a browser, count, then Build JSON -> save over "
          "eval/ground_truth.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


