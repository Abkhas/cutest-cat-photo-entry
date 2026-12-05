# Cutest Cat Photo Contest — entry

Original illustration of a ginger kitten, drawn entirely in code: a
hand-written stdlib-only rasterizer (scanline fills, circles, polygons,
thick arcs) on a 2x supersampled canvas, box-downsampled to 1024x1024,
with a hand-written PNG encoder (zlib/struct only). No PIL, no assets,
no network, no RNG. Run `python3 main.py`; it writes
`$MAKEFUN_OUTPUT_DIR/entry.png` (or `/output/entry.png`).
