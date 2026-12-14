"""Roof tiles by Viewpoint's roof table (no bpy).

Viewpoint (Workshop 3809306528) ships viewpoint/roof-pieces.txt in its jar: every roof sprite with its kind, facing(s),
steps per storey and step, fitted from the game's own art. Its RoofPiece.height(u, v) gives the height over the tile
(u east, v south, both -0.5..0.5) in storeys; read from the jar's code 2026-12-13:
  slope   plane(f)                       plane(f) = H/n * (step - 0.5 - DX[f]*u - DZ[f]*v)
  hip     min(plane(f), plane(g))        valley  max(plane(f), plane(g))
  top     H/n * step                     peak    H/n * (step - 0.5 - max(|u|, |v|))
  plane   middle - rise * (DX[f]*u + DZ[f]*v)   (trailer roofs; middle / rise in storeys of 2.449 units)
  eave, flat: no shape of their own (eaves continue the slope next to them; flat lies on the floor)
facings S E N W: DX = 0 1 0 -1, DZ = 1 0 -1 0. H = one storey (here sprites.WALL_M).
"""
import glob
import os
import zipfile

import numpy as np

FACING = {"S": 0, "E": 1, "N": 2, "W": 3}
DX = (0, 1, 0, -1)
DZ = (1, 0, -1, 0)
VP_STOREY = 2.4494896
_table = {}


def find_jar(workshop_dir):
    if not workshop_dir or not os.path.isdir(workshop_dir):
        return None
    hits = glob.glob(os.path.join(workshop_dir, "*", "mods", "*", "*", "media", "java", "*", "Viewpoint.jar"))
    return hits[0] if hits else None


def table(workshop_dir):
    """sprite -> piece dict, or {} when Viewpoint isn't installed."""
    if workshop_dir in _table:
        return _table[workshop_dir]
    out = {}
    jar = find_jar(workshop_dir)
    if jar:
        try:
            with zipfile.ZipFile(jar) as z:
                text = z.read("viewpoint/roof-pieces.txt").decode("utf-8", "replace")
        except (OSError, KeyError, zipfile.BadZipFile):
            text = ""
        for line in text.splitlines():
            p = line.split()
            if len(p) < 2 or line.startswith("#"):
                continue
            try:
                out[p[0]] = parse(p)
            except (ValueError, IndexError, KeyError):
                continue
    _table[workshop_dir] = out
    return out


def parse(p):
    kind = p[1]
    d = {"kind": kind}
    if kind in ("eave", "flat"):
        return d
    if kind == "end":
        d["facing"] = FACING[p[2][0]]
        return d
    if kind == "plane":
        d.update(facing=FACING[p[2][0]], rise=float(p[3]), middle=float(p[4]))
        return d
    if kind in ("top", "peak"):
        d.update(n=int(p[2]), step=int(p[3]))
        return d
    d.update(facing=FACING[p[2][0]], other=FACING[p[2][1]] if len(p[2]) > 1 else None, n=int(p[3]), step=int(p[4]))
    return d


def height_fn(piece, storey):
    """(u, v) -> height in metres (u east, v south, -0.5..0.5; numpy arrays or floats), or None (eave / end)."""
    k = piece["kind"]
    if k == "flat":
        return lambda u, v: 0.0 * u
    if k in ("eave", "end"):
        return None
    if k == "plane":
        f, r, m = piece["facing"], piece["rise"], piece["middle"]
        s = storey / VP_STOREY
        return lambda u, v: s * (m - r * (DX[f] * u + DZ[f] * v))
    hn, step = storey / piece["n"], piece["step"]
    if k == "top":
        return lambda u, v: hn * step + 0.0 * u
    if k == "peak":
        return lambda u, v: hn * (step - 0.5 - np.maximum(np.abs(u), np.abs(v)))

    def plane(f):
        return lambda u, v: hn * (step - 0.5 - DX[f] * u - DZ[f] * v)
    a = plane(piece["facing"])
    if k == "slope" or piece.get("other") is None:
        return a
    b = plane(piece["other"])
    if k == "hip":
        return lambda u, v: np.minimum(a(u, v), b(u, v))
    return lambda u, v: np.maximum(a(u, v), b(u, v))


def rate(piece, storey):
    """Metres the roof drops per tile (for eaves continuing it)."""
    if piece and piece.get("n"):
        return storey / piece["n"]
    return storey / 3.0
