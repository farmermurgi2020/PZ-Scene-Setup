"""Which Viewpoint sprites are really the same piece.

The models mod ships one file per sprite, so one crate comes as a dozen files: turned 90 degrees, raised (stacked) or
shifted on the tile. Two sprites are the same piece when their placed shapes match after moving and turning by quarter
turns, and their textures have the same colour (a green and a tan crate stay two pieces).

info(sprite) = [shape hash, quarter turns, min corner (3), mean colour (3), lowest z]; relative(a, b) gives the turn
and move that put piece a where sprite b sits in the game.
"""
import glob
import hashlib
import math
import os

import bpy
import numpy as np

from . import viewpoint

COLOUR_TOL = 0.08      # mean texture colour (0-1); facing/height copies differ by ~0.06 at most, colour variants by ~0.2
GRID = 0.01            # shapes are compared on a 1 cm grid


def _rotq(v, q):
    """Turn points by q quarter turns counter-clockwise about Z."""
    for _ in range(q % 4):
        v = np.stack([-v[:, 1], v[:, 0], v[:, 2]], axis=1)
    return v


def _placed(vs_dir, sprite):
    """The sprite's model vertices in Blender's frame, placed on the tile as the game does (same as convert does)."""
    binds, models = viewpoint.index(vs_dir)
    key, turn, dx, dy, dz, sc = binds[sprite]
    path = os.path.join(vs_dir, models[key].replace("/", os.sep))
    v = np.array([[float(t) for t in ln.split()[1:4]] for ln in open(path, encoding="utf-8", errors="replace")
                  if ln.startswith("v ")], dtype=np.float64)
    v[:, 1] *= -1.0
    a = math.radians(-turn)
    c, s = math.cos(a), math.sin(a)
    v = v * sc
    v = np.stack([c * v[:, 0] - s * v[:, 1], s * v[:, 0] + c * v[:, 1], v[:, 2]], axis=1) + (dx, -dy, dz)
    return v, os.path.dirname(path)


def _colour(folder):
    pngs = sorted(glob.glob(os.path.join(folder, "*.png")))
    if not pngs:
        return [0.0, 0.0, 0.0]
    im = bpy.data.images.load(pngs[0], check_existing=False)
    try:
        a = np.empty(im.size[0] * im.size[1] * 4, dtype=np.float32)
        im.pixels.foreach_get(a)
        a = a.reshape(-1, 4)
        op = a[a[:, 3] > 0.5]
        return [round(float(x), 4) for x in (op if len(op) else a)[:, :3].mean(0)]
    finally:
        bpy.data.images.remove(im)


def info(vs_dir, sprite, cache):
    if sprite in cache:
        return cache[sprite]
    v, folder = _placed(vs_dir, sprite)
    best = None
    for q in range(4):
        w = _rotq(v, q)
        m = w.min(0)
        g = np.round((w - m) / GRID).astype(np.int64)
        g = g[np.lexsort(g.T[::-1])]
        h = hashlib.md5(g.tobytes()).hexdigest()[:16]
        if best is None or h < best[0]:
            best = (h, q, [float(x) for x in m])
    cache[sprite] = [best[0], best[1], best[2], _colour(folder), float(v[:, 2].min())]
    return cache[sprite]


def same(a, b):
    return a[0] == b[0] and max(abs(x - y) for x, y in zip(a[3], b[3])) < COLOUR_TOL


def relative(a, b):
    """(turn in radians, move) that place piece a (as saved) where sprite b sits: b = Rz(turn) a + move."""
    qa, ma, qb, mb = a[1], np.array(a[2]), b[1], np.array(b[2])
    move = _rotq((mb - ma)[None, :], -qb % 4)[0]
    return (qa - qb) * math.pi / 2, [round(float(x), 4) for x in move]
