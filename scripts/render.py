"""Pillow-only visualization helpers (no OpenCV: opencv has no ARM64 Windows wheels).

Draws, per detected element:
  * a semi-transparent, class-colored segmentation mask + crisp boundary,
  * a colored bounding box,
  * a label chip (class name + score),
  * an optional legend with per-class counts.
"""

from __future__ import annotations

try:
    import numpy as np
except ImportError:
    np = None
from PIL import Image, ImageDraw, ImageFont

_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\segoeuib.ttf",  # Segoe UI Bold
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\arial.ttf",
]


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def load_font(size: int = 16):
    for path in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _mask_boundary(mask) -> any:
    """1-pixel boundary of a boolean mask without scipy (pure numpy)."""
    if np is None or mask is None:
        return mask
    m = mask.astype(bool)
    inner = (
        np.roll(m, 1, axis=0)
        & np.roll(m, -1, axis=0)
        & np.roll(m, 1, axis=1)
        & np.roll(m, -1, axis=1)
    )
    return m & ~inner


def _paste_mask(overlay: Image.Image, mask, color, alpha: float,
                boundary_alpha: float = 0.9) -> None:
    """Composite one class-colored mask (with boundary) onto overlay (in place)."""
    if np is None or mask is None:
        return
    h, w = mask.shape[:2]
    layer = Image.new("RGBA", (w, h), color + (0,))

    alpha_arr = (mask.astype(np.float32) * 255.0 * alpha).astype(np.uint8)
    layer.putalpha(Image.fromarray(alpha_arr, mode="L"))
    overlay.alpha_composite(layer)

    boundary = _mask_boundary(mask)
    if hasattr(boundary, "any") and boundary.any():
        b_layer = Image.new("RGBA", (w, h), color + (0,))
        b_arr = (boundary.astype(np.float32) * 255.0 * boundary_alpha).astype(np.uint8)
        b_layer.putalpha(Image.fromarray(b_arr, mode="L"))
        overlay.alpha_composite(b_layer)


def _text_size(draw: ImageDraw.ImageDraw, text: str, font) -> tuple[int, int]:
    try:
        l, t, r, b = draw.textbbox((0, 0), text, font=font)
        return r - l, b - t
    except AttributeError:  # very old Pillow
        return draw.textsize(text, font=font)


def draw_label_chip(draw: ImageDraw.ImageDraw, xy, text: str,
                    color, font) -> None:
    x, y = xy
    tw, th = _text_size(draw, text, font)
    pad_x, pad_y = 4, 2
    draw.rectangle([x, y, x + tw + 2 * pad_x, y + th + 2 * pad_y], fill=color + (230,))
    txt_color = (0, 0, 0) if luminance(color) > 140 else (255, 255, 255)
    draw.text((x + pad_x, y + pad_y), text, fill=txt_color, font=font)


def _dashed_rectangle(draw: ImageDraw.ImageDraw, xy, color, width: int = 2,
                      dash: int = 8, gap: int = 6) -> None:
    """Dashed rectangle outline (for unconfirmed / review-tier boxes)."""
    import math

    x1, y1, x2, y2 = xy

    def seg_line(ax, ay, bx, by):
        length = math.hypot(bx - ax, by - ay)
        if length <= 0:
            return
        dx, dy = (bx - ax) / length, (by - ay) / length
        t = 0.0
        while t < length:
            t2 = min(t + dash, length)
            draw.line([ax + dx * t, ay + dy * t, ax + dx * t2, ay + dy * t2],
                      fill=color, width=width)
            t = t2 + gap

    seg_line(x1, y1, x2, y1)
    seg_line(x2, y1, x2, y2)
    seg_line(x2, y2, x1, y2)
    seg_line(x1, y2, x1, y1)


def draw_boxes(draw: ImageDraw.ImageDraw, detections: list[dict], font,
               color_map: dict, line_width: int = 3) -> None:
    for det in detections:
        x1, y1, x2, y2 = (int(round(v)) for v in det["box_xyxy"])
        color = color_map.get(det["class"], color_map.get(det.get("prompt"), (255, 255, 255)))
        unconfirmed = det.get("tier") == "unconfirmed"
        display_label = str(det.get("prompt") or det["class"]).split(".")[0].strip()
        if unconfirmed:
            # review tier: dashed outline, no solid claim
            _dashed_rectangle(draw, [x1, y1, x2, y2], color + (200,), width=2)
            label = f"? {display_label} {det['score']:.2f}"
        else:
            draw.rectangle([x1, y1, x2, y2], outline=color + (255,), width=line_width)
            label = f"{display_label} {det['score']:.2f}"
        chip_y = y1 - 22 if y1 - 22 >= 0 else y2 + 2
        draw_label_chip(draw, (x1, chip_y), label, color, font)


def draw_legend(draw: ImageDraw.ImageDraw, counts: dict, color_map: dict, font,
                origin: tuple = (10, 10), extra: str | None = None) -> None:
    if not counts and not extra:
        return
    items = sorted(counts.items(), key=lambda kv: -kv[1])
    row_h = max(18, (font.size + 6) if hasattr(font, "size") else 18)
    pad = 8
    width = 0
    for name, count in items:
        w, _ = _text_size(draw, f"{name} x{count}", font)
        width = max(width, w)
    if extra:
        w, _ = _text_size(draw, extra, font)
        width = max(width, w)
    n_rows = len(items) + (1 if extra else 0)
    panel_w = width + 3 * pad + 14
    panel_h = row_h * n_rows + 2 * pad
    x0, y0 = origin
    draw.rectangle([x0, y0, x0 + panel_w, y0 + panel_h],
                   fill=(0, 0, 0, 150), outline=(255, 255, 255, 90), width=1)
    y = y0 + pad
    for name, count in items:
        color = color_map[name]
        draw.rectangle([x0 + pad, y + 2, x0 + pad + 12, y + 14], fill=color + (255,))
        draw.text((x0 + pad + 20, y), f"{name} x{count}",
                  fill=(255, 255, 255, 255), font=font)
        y += row_h
    if extra:
        draw.text((x0 + pad + 20, y), extra, fill=(255, 214, 10, 255), font=font)


def render_annotated(base: Image.Image, detections: list[dict], color_map: dict,
                     mask_alpha: float = 0.45, draw_legend_on: bool = True,
                     font_size: int = 16) -> Image.Image:
    """Masks + boxes + labels + legend on a copy of `base` (RGB in, RGB out)."""
    canvas = base.convert("RGBA")
    if detections:
        first_mask = next((d.get("mask") for d in detections if d.get("mask") is not None), None)
        if np is not None and first_mask is not None and first_mask.shape[:2] != (canvas.height, canvas.width):
            # Fast path: composite all masks at compact resolution in milliseconds, upscale ONCE
            mh, mw = first_mask.shape[:2]
            overlay_small = Image.new("RGBA", (mw, mh), (0, 0, 0, 0))
            for det in detections:
                if det.get("mask") is None:
                    continue
                unconf = (det.get("tier") == "unconfirmed") or bool(det.get("flags"))
                cur_alpha = 0.15 if unconf else mask_alpha
                _paste_mask(overlay_small, det["mask"], color_map[det["class"]], cur_alpha)
            overlay = overlay_small.resize(canvas.size, Image.BILINEAR)
            canvas = Image.alpha_composite(canvas, overlay)
        elif np is not None and first_mask is not None:
            overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            for det in detections:
                if det.get("mask") is None:
                    continue
                unconf = (det.get("tier") == "unconfirmed") or bool(det.get("flags"))
                cur_alpha = 0.15 if unconf else mask_alpha
                _paste_mask(overlay, det["mask"], color_map[det["class"]], cur_alpha)
            canvas = Image.alpha_composite(canvas, overlay)
        elif mask_alpha > 0:
            # Fallback when raster masks are not on disk: draw subtle translucent box fills
            overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            draw_over = ImageDraw.Draw(overlay)
            for det in detections:
                b = det.get("box_xyxy")
                if b:
                    unconf = (det.get("tier") == "unconfirmed") or bool(det.get("flags"))
                    cur_alpha = 0.10 if unconf else min(0.30, mask_alpha)
                    col = color_map.get(det.get("class"), (245, 158, 11))
                    draw_over.rectangle(b, fill=(*col, int(255 * cur_alpha)))
            canvas = Image.alpha_composite(canvas, overlay)

    draw = ImageDraw.Draw(canvas)
    font = load_font(font_size)
    draw_boxes(draw, detections, font, color_map)
    if draw_legend_on:
        counts: dict = {}
        n_unconf = 0
        for det in detections:
            if det.get("tier") == "unconfirmed":
                n_unconf += 1
            else:
                counts[det["class"]] = counts.get(det["class"], 0) + 1
        extra_note = f"+{n_unconf} unconfirmed" if n_unconf else None
        draw_legend(draw, counts, color_map, font, extra=extra_note)
    return canvas.convert("RGB")


def render_mask_index(base_size: tuple, detections: list[dict], color_map: dict) -> Image.Image:
    """Flat color-index mask image (one flat color per instance, no alpha blend)."""
    first_mask = next((d.get("mask") for d in detections if d.get("mask") is not None), None)
    if np is not None and first_mask is not None and first_mask.shape[:2] != (base_size[1], base_size[0]):
        mh, mw = first_mask.shape[:2]
        canvas_small = Image.new("RGB", (mw, mh), (0, 0, 0))
        for det in detections:
            if det.get("mask") is None:
                continue
            layer = Image.new("RGB", (mw, mh), color_map[det["class"]])
            alpha = Image.fromarray(
                (det["mask"].astype(np.float32) * 255.0).astype(np.uint8), mode="L"
            )
            canvas_small.paste(layer, (0, 0), alpha)
        return canvas_small.resize(base_size, Image.NEAREST)

    canvas = Image.new("RGB", base_size, (0, 0, 0))
    if np is not None and first_mask is not None:
        for det in detections:
            if det.get("mask") is None:
                continue
            layer = Image.new("RGB", base_size, color_map[det["class"]])
            alpha = Image.fromarray(
                (det["mask"].astype(np.float32) * 255.0).astype(np.uint8), mode="L"
            )
            canvas.paste(layer, (0, 0), alpha)
    else:
        # Fallback when raster masks are not on disk: draw filled boxes with class colors
        draw = ImageDraw.Draw(canvas)
        for det in detections:
            b = det.get("box_xyxy")
            if b:
                col = color_map.get(det.get("class"), (245, 158, 11))
                draw.rectangle(b, fill=col)
    return canvas


def save_binary_masks(detections: list[dict], out_dir, stem: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    # Avoid disk write stalls when thousands of elements are detected:
    # prioritize confirmed detections and top-scoring instances up to 150 files.
    to_save = detections if len(detections) <= 150 else [
        d for d in detections if d.get("tier") == "confirmed"
    ]
    if not to_save:
        to_save = detections[:150]
    for i, det in enumerate(to_save):
        if det.get("mask") is None:
            continue
        name = f"{stem}_mask_{i:02d}_{det['class'].replace(' ', '_')}.png"
        Image.fromarray(det["mask"].astype(np.uint8) * 255, mode="L").save(out_dir / name)
        det["mask_file"] = f"masks/{name}"

