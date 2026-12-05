#!/usr/bin/env python3
"""Cutest Cat Photo Contest — original ginger-kitten illustration, stdlib only.

Every pixel is produced by the rasterizer below: scanline fills, circles,
polygons and thick arcs on a 2x supersampled canvas, box-downsampled to
1024x1024, and a hand-written PNG encoder (zlib/struct only). No PIL, no
third-party imports, no network, no RNG. Deterministic: fixed palette and
fixed geometry, so two runs write byte-identical files.

Scene: a ginger kitten sits big in frame in a warm sunbeam, looking up at
the viewer with big green eyes, one paw lifted toward a small yarn ball,
a tiny daisy at its side.
"""
import math
import os
import struct
import zlib

SS = 2
S = 1024 * SS  # render canvas: 2048x2048, downsampled 2x2 to 1024

# ---- palette (warm, soft) ----
CREAM_BG = (255, 236, 205)
PEACH_BG = (255, 214, 170)
SUNBEAM = (255, 241, 203)  # pale solid band; the alpha-blend original, flattened
FUR = (242, 168, 92)       # ginger
FUR_DARK = (214, 128, 58)
FUR_LIGHT = (255, 205, 140)
CREAM_FUR = (255, 232, 196)
PINK = (244, 150, 150)
EYE_GREEN = (86, 148, 96)
EYE_DARK = (38, 66, 44)
NOSE = (224, 96, 96)
OUTLINE = (122, 74, 38)
WHISKER = (120, 84, 56)
YARN_RED = (226, 84, 84)
YARN_DARK = (178, 52, 52)
SHADOW = (244, 210, 168)   # soft floor shadow over cream
STEM = (90, 140, 80)
WHITE = (255, 255, 255)
DAISY_C = (255, 200, 60)

rows = None  # list of bytearray scanlines, S rows of S*3 bytes
_pat = {}    # colour -> bytes(colour) * S, for fast slice fills


def _pat_of(col):
    pat = _pat.get(col)
    if pat is None:
        pat = bytes(col) * S
        _pat[col] = pat
    return pat


def _run(y, x0, x1, col):
    """Fill the run [x0, x1) on scanline y with col (clipped)."""
    if y < 0 or y >= S or x1 <= x0:
        return
    x0 = max(0, x0)
    x1 = min(S, x1)
    if x1 <= x0:
        return
    r = rows[y]
    r[x0 * 3:x1 * 3] = _pat_of(col)[x0 * 3:x1 * 3]


def ellipse(cx, cy, rx, ry, col):
    """Filled ellipse, scanline by scanline."""
    if rx <= 0 or ry <= 0:
        return
    y0 = max(0, int(cy - ry))
    y1 = min(S, int(cy + ry) + 1)
    for y in range(y0, y1):
        t = (y + 0.5 - cy) / ry
        q = 1.0 - t * t
        if q <= 0.0:
            continue
        dx = rx * math.sqrt(q)
        _run(y, int(math.ceil(cx - dx)), int(math.floor(cx + dx)) + 1, col)


def circle(cx, cy, r, col):
    ellipse(cx, cy, r, r, col)


def polygon(pts, col):
    """Filled polygon, scanline edge-intersection fill."""
    ys = [p[1] for p in pts]
    y0 = max(0, int(min(ys)))
    y1 = min(S, int(max(ys)) + 1)
    n = len(pts)
    for y in range(y0, y1):
        yc = y + 0.5
        xs = []
        for i in range(n):
            x0, ya = pts[i]
            x1, yb = pts[(i + 1) % n]
            if (ya <= yc < yb) or (yb <= yc < ya):
                xs.append(x0 + (yc - ya) * (x1 - x0) / (yb - ya))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            _run(y, int(math.ceil(xs[k])), int(math.floor(xs[k + 1])) + 1, col)


def thick_line(x0, y0, x1, y1, w, col):
    """Line of width w with round caps (quad + end discs)."""
    dx = x1 - x0
    dy = y1 - y0
    length = math.hypot(dx, dy)
    if length == 0:
        circle(x0, y0, w / 2.0, col)
        return
    nx = -dy / length * w / 2.0
    ny = dx / length * w / 2.0
    polygon([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
             (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], col)
    circle(x0, y0, w / 2.0, col)
    circle(x1, y1, w / 2.0, col)


def arc(cx, cy, rx, ry, a0, a1, w, col):
    """Thick elliptical arc, degrees, 0 = 3 o'clock, increasing clockwise.

    Drawn as short thick segments between close sample points, so the
    stroke keeps a smooth outline (stamping discs alone leaves a beaded,
    scalloped edge on wide strokes like the tail). a1 may be below a0
    (wrap handled by adding 360).
    """
    while a1 < a0:
        a1 += 360.0
    span = a1 - a0
    r = max(rx, ry, 1.0)
    step = max(0.5, math.degrees(w * 0.25 / r))
    n = max(2, int(span / step) + 1)
    px = py = None
    for i in range(n + 1):
        a = math.radians(a0 + span * i / n)
        x = cx + rx * math.cos(a)
        y = cy + ry * math.sin(a)
        if px is None:
            circle(x, y, w / 2.0, col)
        else:
            thick_line(px, py, x, y, w, col)
        px, py = x, y
    circle(px, py, w / 2.0, col)


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t + 0.5) for i in range(3))


def glow():
    """Soft radial peach glow: nested ellipses, cream at the edge to peach
    at the core, approximating a heavily blurred radial mask."""
    cx, cy = S * 0.5, S * 0.5
    rx, ry = S * 0.75, S * 0.80
    steps = 36
    for k in range(steps):
        t = k / (steps - 1)  # 0 outer -> 1 inner
        sc = 1.0 - 0.55 * t  # shrink to 45%
        ellipse(cx, cy, rx * sc, ry * sc, _lerp(CREAM_BG, PEACH_BG, t))


def draw():
    global rows
    rows = [bytearray(bytes(CREAM_BG) * S) for _ in range(S)]

    # ---- warm background: radial glow + sunbeam + floor shadow ----
    glow()
    polygon([(S * 0.05, S), (S * 0.45, 0), (S * 0.85, 0), (S * 0.45, S)],
            SUNBEAM)
    ellipse(S * 0.50, S * 0.90, S * 0.28, S * 0.04, SHADOW)

    cx = S // 2  # cat centre x

    # ---- tail curled around the right side ----
    arc(S * 0.76, S * 0.77, S * 0.16, S * 0.15, 300, 90, SS * 46, FUR)
    arc(S * 0.76, S * 0.77, S * 0.16, S * 0.15, 300, 330, SS * 46, FUR_DARK)
    ellipse(S * 0.85, S * 0.635, S * 0.035, S * 0.035, FUR)  # tail tip
    ellipse(S * 0.85, S * 0.635, S * 0.02, S * 0.02, FUR_LIGHT)

    # ---- body: sitting cat, wide at base ----
    ellipse(cx, S * 0.71, S * 0.235, S * 0.19, FUR)
    for y in (0.56, 0.62, 0.68):  # back stripes, sides only
        arc(cx, S * (y + 0.08), S * 0.235, S * 0.08, 200, 340, SS * 10,
            FUR_DARK)
    ellipse(cx, S * 0.75, S * 0.13, S * 0.15, CREAM_FUR)  # cream belly

    # ---- front legs / paws ----
    ellipse(cx - S * 0.0875, S * 0.82, S * 0.0675, S * 0.08, FUR)
    ellipse(cx + S * 0.0875, S * 0.82, S * 0.0675, S * 0.08, FUR)
    for px in (cx - S * 0.0875, cx + S * 0.0875):  # toe lines
        thick_line(px, S * 0.845, px, S * 0.885, SS * 4, FUR_DARK)
    # raised arm reaching toward the yarn (left side)
    thick_line(cx - S * 0.16, S * 0.78, cx - S * 0.27, S * 0.66, SS * 52, FUR)

    # ---- head ----
    hx, hy = cx, int(S * 0.36)
    hr = int(S * 0.205)
    polygon([(hx - hr * 0.95, hy - hr * 0.55), (hx - hr * 0.55, hy - hr * 1.35),
             (hx - hr * 0.05, hy - hr * 0.75)], FUR)  # left ear
    polygon([(hx + hr * 0.05, hy - hr * 0.75), (hx + hr * 0.55, hy - hr * 1.35),
             (hx + hr * 0.95, hy - hr * 0.55)], FUR)  # right ear
    polygon([(hx - hr * 0.78, hy - hr * 0.60), (hx - hr * 0.55, hy - hr * 1.12),
             (hx - hr * 0.22, hy - hr * 0.72)], PINK)  # left inner ear
    polygon([(hx + hr * 0.22, hy - hr * 0.72), (hx + hr * 0.55, hy - hr * 1.12),
             (hx + hr * 0.78, hy - hr * 0.60)], PINK)  # right inner ear
    ellipse(hx, hy, hr, hr, FUR)  # head
    ellipse(hx - hr * 0.32, hy + hr * 0.55, hr * 0.30, hr * 0.27, CREAM_FUR)
    ellipse(hx + hr * 0.32, hy + hr * 0.55, hr * 0.30, hr * 0.27, CREAM_FUR)
    for dx in (-0.42, 0.0, 0.42):  # forehead stripes
        thick_line(hx + hr * dx, hy - hr * 0.95, hx + hr * dx, hy - hr * 0.62,
                   SS * 9, FUR_DARK)

    # ---- eyes: big, green, looking slightly up ----
    for ex in (hx - hr * 0.42, hx + hr * 0.42):
        ey = hy - hr * 0.08
        circle(ex, ey, hr * 0.30, WHITE)
        circle(ex, ey, hr * 0.20, EYE_GREEN)
        ellipse(ex, ey, hr * 0.085, hr * 0.20, EYE_DARK)  # vertical pupil
        circle(ex - hr * 0.10, ey - hr * 0.11, hr * 0.06, WHITE)  # highlight
        circle(ex + hr * 0.13, ey + hr * 0.13, hr * 0.03, WHITE)

    # ---- nose, mouth, whiskers ----
    nx, ny = hx, hy + hr * 0.42
    polygon([(nx - hr * 0.13, ny), (nx + hr * 0.13, ny),
             (nx, ny + hr * 0.16)], NOSE)
    arc(nx - hr * 0.11, ny + hr * 0.27, hr * 0.11, hr * 0.15, 0, 180, SS * 6,
        OUTLINE)
    arc(nx + hr * 0.11, ny + hr * 0.27, hr * 0.11, hr * 0.15, 0, 180, SS * 6,
        OUTLINE)
    for s in (-1, 1):
        for i, wy in enumerate((0.30, 0.44, 0.58)):
            thick_line(hx + s * hr * 0.55, hy + hr * wy,
                       hx + s * hr * 1.18, hy + hr * (wy - 0.14 + i * 0.10),
                       SS * 4, WHISKER)

    # ---- yarn ball (left, at the raised paw) ----
    yx, yy, yr = int(S * 0.13), int(S * 0.72), int(S * 0.07)
    circle(yx, yy, yr, YARN_RED)
    for a in (20, 70, 120, 170):
        arc(yx, yy, yr, yr, a, a + 55, SS * 7, YARN_DARK)
    ellipse(cx - S * 0.275, S * 0.665, S * 0.04, S * 0.035, FUR)  # paw on yarn
    thick_line(cx - S * 0.275, S * 0.65, cx - S * 0.275, S * 0.68, SS * 4,
               FUR_DARK)
    arc((yx + yr * 0.4 + cx - S * 0.22) / 2, (yy - yr * 0.2 + S * 0.72) / 2,
        (cx - S * 0.22 - (yx + yr * 0.4)) / 2,
        (S * 0.72 - (yy - yr * 0.2)) / 2, 250, 80, SS * 5, YARN_DARK)

    # ---- tiny daisy (right, small charming detail) ----
    fx, fy = int(S * 0.845), int(S * 0.83)
    thick_line(fx, fy, fx, fy + SS * 34, SS * 6, STEM)
    for k in range(6):
        ang = k * math.pi / 3
        px = fx + int(math.cos(ang) * SS * 16)
        py = fy + int(math.sin(ang) * SS * 16)
        circle(px, py, SS * 9, WHITE)
    circle(fx, fy, SS * 9, DAISY_C)


def downsample():
    """Box-average the 2048 canvas to 1024x1024 RGB scanlines (filter 0)."""
    out = bytearray()
    for oy in range(1024):
        ra = rows[2 * oy]
        rb = rows[2 * oy + 1]
        out += b"\x00"
        out += bytes(
            v
            for i in range(0, S * 3, 6)
            for v in (
                (ra[i] + ra[i + 3] + rb[i] + rb[i + 3] + 2) // 4,
                (ra[i + 1] + ra[i + 4] + rb[i + 1] + rb[i + 4] + 2) // 4,
                (ra[i + 2] + ra[i + 5] + rb[i + 2] + rb[i + 5] + 2) // 4,
            )
        )
    return bytes(out)


def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def png_bytes(scanlines):
    ihdr = struct.pack(">IIBBBBB", 1024, 1024, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(scanlines, 6))
            + _chunk(b"IEND", b""))


def main():
    draw()
    png = png_bytes(downsample())
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "entry.png"), "wb") as f:
        f.write(png)


if __name__ == "__main__":
    main()
