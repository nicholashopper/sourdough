#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "numpy>=2.0",
#   "pillow>=11.0",
# ]
# ///
"""Convert pure-white studio Midjourney plates into crisp transparent RGBA PNGs.

Uses border-seeded flood-fill segmentation, enclosed-hole detection, exterior
cast-shadow alpha conversion, and edge color decontamination so internal
alabaster/white highlights stay 100% opaque while the exterior white backdrop
and cast shadows render cleanly on light, alabaster, and dark backgrounds.
"""

from __future__ import annotations

import argparse
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


def _border_flood_fill(candidate: np.ndarray) -> np.ndarray:
    """Return boolean mask of candidate pixels connected to any image border."""
    h, w = candidate.shape
    visited = np.zeros((h, w), dtype=bool)
    queue: deque[tuple[int, int]] = deque()

    def seed(y: int, x: int) -> None:
        if candidate[y, x] and not visited[y, x]:
            visited[y, x] = True
            queue.append((y, x))

    for x in range(w):
        seed(0, x)
        seed(h - 1, x)
    for y in range(h):
        seed(y, 0)
        seed(y, w - 1)

    while queue:
        y, x = queue.popleft()
        if y > 0 and candidate[y - 1, x] and not visited[y - 1, x]:
            visited[y - 1, x] = True
            queue.append((y - 1, x))
        if y + 1 < h and candidate[y + 1, x] and not visited[y + 1, x]:
            visited[y + 1, x] = True
            queue.append((y + 1, x))
        if x > 0 and candidate[y, x - 1] and not visited[y, x - 1]:
            visited[y, x - 1] = True
            queue.append((y, x - 1))
        if x + 1 < w and candidate[y, x + 1] and not visited[y, x + 1]:
            visited[y, x + 1] = True
            queue.append((y, x + 1))

    return visited


def _dilate_1px(mask: np.ndarray) -> np.ndarray:
    """8-connected 1-pixel binary dilation."""
    out = mask.copy()
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    out[1:, 1:] |= mask[:-1, :-1]
    out[1:, :-1] |= mask[:-1, 1:]
    out[:-1, 1:] |= mask[1:, :-1]
    out[:-1, :-1] |= mask[1:, 1:]
    return out


def _dark_ring_holes(
    rgb: np.ndarray,
    bg_mask: np.ndarray,
    *,
    hole_white_floor: int = 236,
    hole_max_chroma: int = 12,
    max_neighbor_lum: float = 185.0,
) -> np.ndarray:
    """Detect enclosed pure-white cutouts (handle loops, shadow loops) surrounded by darker pixels.

    Leaves bright interior highlights on alabaster ceramic untouched because their
    border neighbors are bright (> max_neighbor_lum).
    """
    h, w, _ = rgb.shape
    min_c = rgb.min(axis=2)
    max_c = rgb.max(axis=2)
    pure_white = (~bg_mask) & (min_c >= hole_white_floor) & ((max_c - min_c) <= hole_max_chroma)
    lum = rgb.mean(axis=2)

    visited = np.zeros((h, w), dtype=bool)
    holes = np.zeros((h, w), dtype=bool)

    ys, xs = np.nonzero(pure_white)
    for sy, sx in zip(ys.tolist(), xs.tolist(), strict=False):
        if visited[sy, sx]:
            continue
        comp: list[tuple[int, int]] = []
        neighbor_lums: list[float] = []
        q: deque[tuple[int, int]] = deque([(sy, sx)])
        visited[sy, sx] = True
        while q:
            y, x = q.popleft()
            comp.append((y, x))
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if not (0 <= ny < h and 0 <= nx < w):
                    continue
                if pure_white[ny, nx]:
                    if not visited[ny, nx]:
                        visited[ny, nx] = True
                        q.append((ny, nx))
                elif not bg_mask[ny, nx]:
                    neighbor_lums.append(float(lum[ny, nx]))
        if len(comp) >= 8 and neighbor_lums and float(np.mean(neighbor_lums)) <= max_neighbor_lum:
            for cy, cx in comp:
                holes[cy, cx] = True
    return holes


def _convert_exterior_shadows(
    rgb: np.ndarray,
    bg_mask: np.ndarray,
    *,
    shadow_chroma_max: int = 14,
    shadow_lum_min: int = 105,
    shadow_lum_max: int = 250,
    shadow_alpha_scale: float = 0.65,
    floor_fraction: float = 0.45,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Identify flat neutral-gray exterior cast shadows touching the background.

    Converts both the shadow interior AND its 2-3px anti-aliased transition fringe
    to translucent dark ink alpha so there is zero white/gray halo on dark mode.
    Also detects enclosed pure-white loops surrounded by shadow and returns them
    as extra background holes.
    """
    h, w, _ = rgb.shape
    min_c = rgb.min(axis=2)
    max_c = rgb.max(axis=2)
    chroma = max_c - min_c
    lum_f = rgb.mean(axis=2).astype(np.float32)

    fg_ys = np.nonzero(~bg_mask)[0]
    if fg_ys.size == 0:
        empty = np.zeros((h, w), dtype=bool)
        return empty, rgb, np.zeros((h, w), dtype=np.float32), empty
    y_top, y_bot = int(fg_ys.min()), int(fg_ys.max())
    floor_start = y_top + int(floor_fraction * (y_bot - y_top))

    # Core shadow: flat neutral gray on the studio floor (lum 115..250, low chroma)
    gx = np.abs(np.diff(lum_f, axis=1, prepend=lum_f[:, :1]))
    gy = np.abs(np.diff(lum_f, axis=0, prepend=lum_f[:1, :]))
    grad = np.maximum(gx, gy)

    near_bg = _dilate_1px(_dilate_1px(bg_mask))
    shadow_cand = (
        (~bg_mask)
        & (chroma <= shadow_chroma_max)
        & (lum_f >= shadow_lum_min)
        & ((lum_f <= 200.0) | (near_bg & (lum_f <= shadow_lum_max)))
        & ((grad <= 28.0) | near_bg)
    )

    # Seed from pixels touching bg_mask in the lower half of the object silhouette
    seed_mask = _dilate_1px(bg_mask) & shadow_cand
    seed_mask[:floor_start, :] = False

    visited = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()
    sy_arr, sx_arr = np.nonzero(seed_mask)
    for y, x in zip(sy_arr.tolist(), sx_arr.tolist(), strict=False):
        visited[y, x] = True
        q.append((y, x))

    while q:
        y, x = q.popleft()
        cur_lum = lum_f[y, x]
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if ny < floor_start or ny >= h or nx < 0 or nx >= w:
                continue
            if visited[ny, nx] or not shadow_cand[ny, nx]:
                continue
            # Allow stepping across the smooth anti-aliased edge near bg_mask,
            # while still blocking jumps into dark metallic/ceramic objects.
            max_step = 48.0 if near_bg[ny, nx] else 20.0
            if abs(lum_f[ny, nx] - cur_lum) <= max_step:
                visited[ny, nx] = True
                q.append((ny, nx))

    # Also absorb darker double-overlap cast shadow lobes (two studio softboxes overlapping on the
    # floor: flat neutral gray lum 78..148, chroma <= 12) whose connected component touches BOTH
    # the primary cast shadow AND is within 6px of the white exterior backdrop.
    near_bg_wide = bg_mask
    for _ in range(6):
        near_bg_wide = _dilate_1px(near_bg_wide)
    double_cand = (
        (~bg_mask)
        & (~visited)
        & (chroma <= shadow_chroma_max + 2)
        & (lum_f >= max(45.0, float(shadow_lum_min) - 35.0))
        & (lum_f <= 165.0)
        & ((grad <= 24.0) | near_bg_wide)
    )
    double_cand[:floor_start, :] = False
    if np.any(double_cand):
        seen_d = np.zeros((h, w), dtype=bool)
        near_visited = _dilate_1px(_dilate_1px(_dilate_1px(visited)))
        dys, dxs = np.nonzero(double_cand)
        for sy, sx in zip(dys.tolist(), dxs.tolist(), strict=False):
            if seen_d[sy, sx]:
                continue
            comp: list[tuple[int, int]] = []
            hits_shadow = False
            hits_bg = False
            dq: deque[tuple[int, int]] = deque([(sy, sx)])
            seen_d[sy, sx] = True
            while dq:
                y, x = dq.popleft()
                comp.append((y, x))
                if near_visited[y, x]:
                    hits_shadow = True
                if near_bg_wide[y, x]:
                    hits_bg = True
                cur_lum = lum_f[y, x]
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if ny < floor_start or ny >= h or nx < 0 or nx >= w:
                        continue
                    if seen_d[ny, nx] or not double_cand[ny, nx]:
                        continue
                    if abs(lum_f[ny, nx] - cur_lum) <= 22.0:
                        seen_d[ny, nx] = True
                        dq.append((ny, nx))
            if hits_shadow and hits_bg and len(comp) >= 15:
                for cy, cx in comp:
                    visited[cy, cx] = True

    # Close 1-2px transition seam between single & double shadow (pixels touching visited on >=2 sides)
    for _ in range(2):
        up = np.pad(visited[:-1, :], ((1, 0), (0, 0)), constant_values=False)
        dn = np.pad(visited[1:, :], ((0, 1), (0, 0)), constant_values=False)
        lt = np.pad(visited[:, :-1], ((0, 0), (1, 0)), constant_values=False)
        rt = np.pad(visited[:, 1:], ((0, 0), (0, 1)), constant_values=False)
        seam = (
            (~visited)
            & (~bg_mask)
            & ((up & dn) | (lt & rt))
            & (chroma <= 14)
            & (lum_f >= 75.0)
        )
        seam[:floor_start, :] = False
        if not np.any(seam):
            break
        visited |= seam

    # Expand 2px into any remaining anti-aliased gray/white shadow rim touching bg_mask
    for _ in range(3):
        rim_expand = (
            _dilate_1px(visited)
            & (~visited)
            & (~bg_mask)
            & _dilate_1px(_dilate_1px(bg_mask))
            & (chroma <= shadow_chroma_max + 6)
            & (lum_f >= max(40.0, float(shadow_lum_min) - 35.0))
        )
        rim_expand[:floor_start, :] = False
        if not np.any(rim_expand):
            break
        visited |= rim_expand

    # Any enclosed light pixels completely bounded by shadow_mask (or bg_mask) are background holes
    extra_holes = np.zeros((h, w), dtype=bool)
    non_bg_non_shadow = (~bg_mask) & (~visited)
    bright_enclosed = non_bg_non_shadow & (min_c >= 210) & (chroma <= 14)
    if np.any(bright_enclosed):
        seen_e = np.zeros((h, w), dtype=bool)
        eys, exs = np.nonzero(bright_enclosed)
        for sy, sx in zip(eys.tolist(), exs.tolist(), strict=False):
            if seen_e[sy, sx]:
                continue
            comp: list[tuple[int, int]] = []
            touches_solid_fg = False
            qe: deque[tuple[int, int]] = deque([(sy, sx)])
            seen_e[sy, sx] = True
            while qe:
                y, x = qe.popleft()
                comp.append((y, x))
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if not (0 <= ny < h and 0 <= nx < w):
                        continue
                    if bright_enclosed[ny, nx]:
                        if not seen_e[ny, nx]:
                            seen_e[ny, nx] = True
                            qe.append((ny, nx))
                    elif non_bg_non_shadow[ny, nx]:
                        touches_solid_fg = True
            if not touches_solid_fg:
                for cy, cx in comp:
                    extra_holes[cy, cx] = True

    shadow_alpha = np.clip((252.0 - lum_f) / 252.0 * shadow_alpha_scale, 0.0, 0.42)
    shadow_rgb = np.zeros_like(rgb)
    shadow_rgb[:, :, 0] = 20
    shadow_rgb[:, :, 1] = 20
    shadow_rgb[:, :, 2] = 19
    return visited, shadow_rgb, shadow_alpha, extra_holes


def cutout_image(
    im: Image.Image,
    *,
    white_floor: int = 236,
    max_chroma: int = 14,
    feather_radius: float = 0.8,
    punch_holes: bool = True,
    convert_shadows: bool = True,
    drop_shadows: bool = False,
    shadow_chroma: int = 14,
    shadow_lum_min: int = 105,
    shadow_floor: float = 0.45,
    pad_ratio: float = 0.05,
    square: bool = False,
    max_size: int | None = None,
) -> Image.Image:
    """Segment white studio background into crisp transparent RGBA."""
    rgb_im = im.convert("RGB")
    rgb = np.array(rgb_im, dtype=np.int16)
    h, w, _ = rgb.shape

    min_c = rgb.min(axis=2)
    max_c = rgb.max(axis=2)
    chroma = max_c - min_c

    # 1. Border-seeded flood fill of near-white studio backdrop
    bg_cand = (min_c >= white_floor) & (chroma <= max_chroma)
    bg_mask = _border_flood_fill(bg_cand)

    # 2. Optional punch-out of enclosed pure-white studio holes inside dark handles/loops
    if punch_holes:
        holes = _dark_ring_holes(rgb, bg_mask)
        bg_mask = bg_mask | holes

    # 3. Optional conversion of flat neutral-gray exterior cast shadows to translucent ink alpha
    shadow_mask = np.zeros((h, w), dtype=bool)
    shadow_rgb = np.zeros_like(rgb)
    shadow_alpha = np.zeros((h, w), dtype=np.float32)
    if convert_shadows:
        shadow_mask, shadow_rgb, shadow_alpha, extra_holes = _convert_exterior_shadows(
            rgb,
            bg_mask,
            shadow_chroma_max=shadow_chroma,
            shadow_lum_min=shadow_lum_min,
            floor_fraction=shadow_floor,
        )
        bg_mask = bg_mask | extra_holes
        shadow_mask = shadow_mask & (~bg_mask)

    solid_fg = (~bg_mask) & (~shadow_mask)

    # 4. Build initial float alpha: solid object = 1.0, shadow = translucent or dropped, bg = 0.0
    alpha = np.zeros((h, w), dtype=np.float32)
    alpha[solid_fg] = 1.0
    if convert_shadows and not drop_shadows:
        alpha[shadow_mask] = shadow_alpha[shadow_mask]
    if drop_shadows:
        bg_mask = bg_mask | shadow_mask
        shadow_mask = np.zeros((h, w), dtype=bool)

    # 5. Anti-alias exterior boundary transitions (1-2px rim around solid object)
    fg_rim = solid_fg & _dilate_1px(bg_mask)
    rgb_f = rgb.astype(np.float32)
    lum_f = rgb_f.mean(axis=2)
    rim_est = np.clip((254.0 - lum_f) / 36.0, 0.0, 1.0)
    soft_rim = fg_rim & (min_c >= white_floor - 20) & (chroma <= max_chroma + 6)
    alpha[soft_rim] = np.minimum(alpha[soft_rim], rim_est[soft_rim])

    # Subtle Gaussian feather strictly on the boundary band (never dimming solid interior!)
    if feather_radius > 0:
        alpha_u8 = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)
        blurred = np.array(
            Image.fromarray(alpha_u8, mode="L").filter(ImageFilter.GaussianBlur(feather_radius)),
            dtype=np.float32,
        ) / 255.0
        boundary_band = _dilate_1px(bg_mask) & _dilate_1px(~bg_mask)
        alpha[boundary_band] = np.minimum(alpha[boundary_band], blurred[boundary_band])
        interior_fg = solid_fg & (~_dilate_1px(bg_mask))
        alpha[interior_fg] = 1.0

    # 6. White-fringe color decontamination on semi-transparent boundary pixels
    out_rgb = rgb_f.copy()
    if convert_shadows:
        out_rgb[shadow_mask] = shadow_rgb[shadow_mask].astype(np.float32)

    decontam = (alpha > 0.02) & (alpha < 0.98) & (~shadow_mask)
    if np.any(decontam):
        a = alpha[decontam, None]
        unmixed = (out_rgb[decontam] - (1.0 - a) * 255.0) / np.maximum(a, 0.15)
        out_rgb[decontam] = np.clip(unmixed, 0.0, 255.0)

    out_rgb[alpha <= 0.01] = 0.0
    alpha[alpha <= 0.01] = 0.0

    rgba = np.dstack([
        np.clip(out_rgb, 0, 255).astype(np.uint8),
        np.clip(alpha * 255.0, 0, 255).astype(np.uint8),
    ])
    out = Image.fromarray(rgba, mode="RGBA")

    # 7. Tight bounding box crop with balanced padding
    bbox = out.getbbox()
    if bbox is None:
        return out
    cropped = out.crop(bbox)
    cw, ch = cropped.size

    if square:
        side = max(cw, ch)
        pad = max(4, round(side * pad_ratio))
        canvas_size = side + 2 * pad
        canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
        canvas.paste(cropped, ((canvas_size - cw) // 2, (canvas_size - ch) // 2))
        result = canvas
    else:
        pad = max(4, round(max(cw, ch) * pad_ratio))
        canvas = Image.new("RGBA", (cw + 2 * pad, ch + 2 * pad), (0, 0, 0, 0))
        canvas.paste(cropped, (pad, pad))
        result = canvas

    if max_size and max(result.size) > max_size:
        result.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

    return result


def make_check_sheet(cutout: Image.Image, dest: Path) -> None:
    """Render cutout over checkerboard, alabaster #F8F7F4, and dark #0D1117 for visual QA."""
    w, h = cutout.size
    tile = 16
    ys, xs = np.indices((h, w))
    checker = np.where(((xs // tile) + (ys // tile)) % 2 == 0, 224, 196).astype(np.uint8)
    bg_check = Image.fromarray(np.dstack([checker, checker, checker]), mode="RGB").convert("RGBA")
    bg_alabaster = Image.new("RGBA", (w, h), (248, 247, 244, 255))
    bg_dark = Image.new("RGBA", (w, h), (13, 17, 23, 255))

    panels = [
        Image.alpha_composite(bg, cutout).convert("RGB")
        for bg in (bg_check, bg_alabaster, bg_dark)
    ]
    sheet = Image.new("RGB", (w * 3, h))
    for idx, panel in enumerate(panels):
        sheet.paste(panel, (idx * w, 0))
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, optimize=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cut out pure-white studio plates to RGBA PNG.")
    parser.add_argument("input", type=Path, help="Input PNG path")
    parser.add_argument("output", type=Path, help="Output transparent PNG path")
    parser.add_argument("--white-floor", type=int, default=236)
    parser.add_argument("--max-chroma", type=int, default=14)
    parser.add_argument("--feather", type=float, default=0.8)
    parser.add_argument("--no-holes", action="store_true")
    parser.add_argument("--keep-opaque-shadows", action="store_true")
    parser.add_argument("--drop-shadows", action="store_true")
    parser.add_argument("--shadow-chroma", type=int, default=14)
    parser.add_argument("--shadow-lum-min", type=int, default=105)
    parser.add_argument("--shadow-floor", type=float, default=0.45)
    parser.add_argument("--pad", type=float, default=0.05)
    parser.add_argument("--square", action="store_true")
    parser.add_argument("--max-size", type=int, default=None)
    parser.add_argument("--qa-sheet", type=Path, default=None)
    args = parser.parse_args(argv)

    im = Image.open(args.input)
    result = cutout_image(
        im,
        white_floor=args.white_floor,
        max_chroma=args.max_chroma,
        feather_radius=args.feather,
        punch_holes=not args.no_holes,
        convert_shadows=not args.keep_opaque_shadows,
        drop_shadows=args.drop_shadows,
        shadow_chroma=args.shadow_chroma,
        shadow_lum_min=args.shadow_lum_min,
        shadow_floor=args.shadow_floor,
        pad_ratio=args.pad,
        square=args.square,
        max_size=args.max_size,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.save(args.output, format="PNG", optimize=True)
    if args.qa_sheet is not None:
        make_check_sheet(result, args.qa_sheet)
    print(f"Saved {args.output} ({result.size[0]}x{result.size[1]}, RGBA)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
