"""Regenerates the Mt. St. Helens background map and its points of interest.

Usage: python tools/make_topo.py <tile-cache-dir>   (needs numpy and Pillow)

Writes assets/topo-st-helens.svg and _data/topo_points.json.
Elevation: AWS Terrain Tiles (Terrarium encoding); US data courtesy of USGS 3DEP.
"""

import json
import math
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

CENTER_LAT, CENTER_LON = 46.215, -122.188
SIDE_M = 24_000
ZOOM = 12
GRID = 800              # samples per side
VIEW = 1000             # SVG viewBox units per side
INTERVAL_M = 50
INDEX_EVERY_M = 250
POINT_COUNT = 26
MIN_SPACING = 0.075     # between points, as a fraction of the map side

ROOT = Path(__file__).resolve().parent.parent


def load_dem(cache):
    n = 2 ** ZOOM
    lat = math.radians(CENTER_LAT)
    cx = (CENTER_LON + 180) / 360 * n
    cy = (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * n
    half = SIDE_M / (40_075_016.7 * math.cos(lat) / n) / 2  # in tiles
    x0, x1 = int(cx - half), int(cx + half) + 1
    y0, y1 = int(cy - half), int(cy + half) + 1

    mosaic = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256))
    for tx in range(x0, x1 + 1):
        for ty in range(y0, y1 + 1):
            path = cache / f"{ZOOM}-{tx}-{ty}.png"
            if not path.exists():
                url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{ZOOM}/{tx}/{ty}.png"
                urllib.request.urlretrieve(url, path)
            rgb = np.asarray(Image.open(path).convert("RGB"), dtype=float)
            elev = rgb[..., 0] * 256 + rgb[..., 1] + rgb[..., 2] / 256 - 32768
            row, col = (ty - y0) * 256, (tx - x0) * 256
            mosaic[row:row + 256, col:col + 256] = elev

    # Bilinear resample of the square we want.
    xs = (np.linspace(cx - half, cx + half, GRID) - x0) * 256 - 0.5
    ys = (np.linspace(cy - half, cy + half, GRID) - y0) * 256 - 0.5
    xi, yi = xs.astype(int), ys.astype(int)
    fx, fy = xs - xi, (ys - yi)[:, None]
    top = mosaic[np.ix_(yi, xi)] * (1 - fx) + mosaic[np.ix_(yi, xi + 1)] * fx
    bot = mosaic[np.ix_(yi + 1, xi)] * (1 - fx) + mosaic[np.ix_(yi + 1, xi + 1)] * fx
    return top * (1 - fy) + bot * fy


def smooth(z, passes):
    for _ in range(passes):
        p = np.pad(z, 1, mode="edge")
        p = (p[:-2] + 2 * p[1:-1] + p[2:]) / 4
        z = (p[:, :-2] + 2 * p[:, 1:-1] + p[:, 2:]) / 4
    return z


def contour_lines(z, level):
    """Marching squares, with segments chained into polylines."""
    above = z > level
    case = (above[:-1, :-1] * 1 + above[:-1, 1:] * 2
            + above[1:, 1:] * 4 + above[1:, :-1] * 8)
    # Cell edges: 0 top, 1 right, 2 bottom, 3 left.
    table = {1: [(3, 0)], 2: [(0, 1)], 3: [(3, 1)], 4: [(1, 2)], 5: [(3, 0), (1, 2)],
             6: [(0, 2)], 7: [(3, 2)], 8: [(2, 3)], 9: [(2, 0)], 10: [(0, 1), (2, 3)],
             11: [(2, 1)], 12: [(1, 3)], 13: [(1, 0)], 14: [(0, 3)]}

    def key(r, c, edge):  # grid edge shared by neighbouring cells
        return [("h", r, c), ("v", r, c + 1), ("h", r + 1, c), ("v", r, c)][edge]

    links = defaultdict(list)
    for r, c in zip(*np.nonzero((case > 0) & (case < 15))):
        for a, b in table[int(case[r, c])]:
            ka, kb = key(int(r), int(c), a), key(int(r), int(c), b)
            links[ka].append(kb)
            links[kb].append(ka)

    def point(k):
        kind, r, c = k
        r2, c2 = (r, c + 1) if kind == "h" else (r + 1, c)
        t = (level - z[r, c]) / (z[r2, c2] - z[r, c])
        return (c + t * (c2 - c), r + t * (r2 - r))

    lines = []
    # Open lines first (they start on the map border), then closed loops.
    for start in sorted(links, key=lambda k: len(links[k])):
        while links[start]:
            chain = [start]
            while links[chain[-1]]:
                here = chain[-1]
                nxt = links[here].pop()
                links[nxt].remove(here)
                chain.append(nxt)
            lines.append([point(k) for k in chain])
    return lines


def simplify(pts, tol):
    """Douglas-Peucker."""
    pts = np.asarray(pts)
    keep = np.zeros(len(pts), bool)
    keep[[0, -1]] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg, rel = pts[b] - pts[a], pts[a + 1:b] - pts[a]
        length = np.hypot(*seg)
        if length:
            dist = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / length
        else:
            dist = np.hypot(rel[:, 0], rel[:, 1])
        i = int(dist.argmax())
        if dist[i] > tol:
            m = a + 1 + i
            keep[m] = True
            stack += [(a, m), (m, b)]
    return pts[keep]


def write_svg(z):
    scale = VIEW / (GRID - 1)
    minor, index = [], []
    first = int(z.min() // INTERVAL_M + 1) * INTERVAL_M
    for level in range(first, int(z.max()), INTERVAL_M):
        for line in contour_lines(z, level):
            pts = simplify(np.asarray(line) * scale, 0.7)
            span = pts.max(axis=0) - pts.min(axis=0)
            if span.max() < 6:  # drop specks
                continue
            d = "M" + " ".join(f"{x:.0f},{y:.0f}" for x, y in pts)
            (index if level % INDEX_EVERY_M == 0 else minor).append(d)

    def path(ds, opacity, width):
        return (f'<path d="{"".join(ds)}" stroke-opacity="{opacity}" '
                f'stroke-width="{width}" vector-effect="non-scaling-stroke"/>')

    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {VIEW} {VIEW}" '
           f'fill="none" stroke="#b5e853" stroke-linejoin="round">\n'
           f'{path(minor, 0.28, 1)}\n{path(index, 0.6, 1.4)}\n</svg>\n')
    out = ROOT / "assets" / "topo-st-helens.svg"
    out.write_text(svg, encoding="utf-8")
    print(f"{out.name}: {len(svg) / 1024:.0f} KB")


def high_points(z):
    """Highest well-spaced local summits, as [x, y] fractions of the map side."""
    r = 8  # a summit is the highest sample within about 240 m
    windows = np.lib.stride_tricks.sliding_window_view(np.pad(z, r, mode="edge"), 2 * r + 1, axis=0)
    rows = windows.max(axis=-1)
    peak = np.lib.stride_tricks.sliding_window_view(rows, 2 * r + 1, axis=1).max(axis=-1)

    found = []
    for row, col in zip(*np.nonzero(z >= peak)):
        x, y = col / (GRID - 1), row / (GRID - 1)
        dx, dy = abs(x - 0.5), abs(y - 0.5)
        if max(dx, dy) > 0.45:
            continue
        # Favour the middle cross, which stays on screen at wide and tall ratios.
        score = z[row, col] - 2500 * max(min(dx, dy) - 0.18, 0)
        found.append((score, x, y))

    chosen = []
    for _, x, y in sorted(found, reverse=True):
        if all(math.hypot(x - a, y - b) >= MIN_SPACING for a, b in chosen):
            chosen.append((x, y))
        if len(chosen) == POINT_COUNT:
            break
    return [[round(float(x), 4), round(float(y), 4)] for x, y in chosen]


def main():
    cache = Path(sys.argv[1])
    cache.mkdir(parents=True, exist_ok=True)
    dem = load_dem(cache)
    print(f"elevation {dem.min():.0f} to {dem.max():.0f} m")
    write_svg(smooth(dem, 3))
    points = high_points(smooth(dem, 1))
    (ROOT / "_data" / "topo_points.json").write_text(json.dumps(points) + "\n", encoding="utf-8")
    print(f"{len(points)} points")


if __name__ == "__main__":
    main()
