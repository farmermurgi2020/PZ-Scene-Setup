"""Project Zomboid texture packs (.pack): find any sprite by name and turn it into flat textures.

Index: every sprite name -> (pack file, PNG page offset/length, rect). Built by reading only the pack headers and
skipping the PNG pages chunk by chunk (Tiles2x.pack is ~280 MB), cached as JSON next to the library.
Images are numpy arrays H x W x 4 (uint8, row 0 = top). PNG pages are decoded by Blender (no PIL in Blender).
Flattening (floor / wall / box) is the proven pz_pack.py maths, vectorised.
"""
import json
import os
import struct
import tempfile

import numpy as np

PNG_SIG = b"\x89PNG\r\n\x1a\n"
GAME_PACKS = ("Overlays2x.pack", "Tiles2x.pack", "Tiles2x.floor.pack", "JumboTrees2x.pack", "JumboTreesBigs2x.pack")


def _png_length(f, start):
    """Bytes of the PNG starting at start (walks its chunks)."""
    f.seek(start + 8)
    n = 8
    while True:
        head = f.read(8)
        if len(head) < 8:
            raise ValueError("PNG cut short")
        ln, kind = struct.unpack(">I4s", head)
        f.seek(ln + 4, 1)
        n += 12 + ln
        if kind == b"IEND":
            return n


def read_pack_index(path):
    """[(sprite name, page offset, page length, rect[8])] without loading the pages."""
    out = []
    with open(path, "rb") as f:
        if f.read(4) != b"PZPK":
            return out
        def i32():
            return struct.unpack("<i", f.read(4))[0]
        def s():
            n = i32()
            return f.read(n).decode("utf-8", "replace")
        version, pages = i32(), i32()
        for _ in range(pages):
            _page, count, _alpha = s(), i32(), i32()
            entries = [(s(), [i32() for _ in range(8)]) for _ in range(count)]
            # the PNG follows (search a little for its signature, as pz_pack.py did)
            pos = f.tell()
            buf = f.read(64)
            k = buf.find(PNG_SIG)
            if k < 0:
                raise ValueError(f"no PNG after page header in {os.path.basename(path)}")
            start = pos + k
            length = _png_length(f, start)
            f.seek(start + length)
            if version == 1:
                tail = f.read(4)
                if tail != b"\xef\xbe\xad\xde":
                    f.seek(-len(tail), 1)
            for name, r in entries:
                out.append((name, start, length, r))
    return out


def pack_files(game_dir, mod_media_roots=()):
    """The game's tile packs, then mods' own packs (later ones win, like the game)."""
    files = []
    tp = os.path.join(game_dir, "media", "texturepacks") if game_dir else ""
    for name in GAME_PACKS:
        p = os.path.join(tp, name)
        if os.path.isfile(p):
            files.append(p)
    for root in mod_media_roots:
        d = os.path.join(root, "texturepacks")
        if os.path.isdir(d):
            files += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith(".pack")]
    return files


class SpriteIndex:
    def __init__(self, files, cache_path, log=print):
        self.files = files
        self.cache_path = cache_path
        self.sprites = {}       # name -> (file index, start, length, rect)
        self.origin = {}        # file index -> "game" or the mod folder name
        self._pages = {}        # (file, start) -> decoded page array
        self._load(log)

    def _load(self, log):
        cache = {}
        if os.path.isfile(self.cache_path):
            try:
                cache = json.load(open(self.cache_path, encoding="utf-8"))
            except ValueError:
                cache = {}
        changed = False
        for fi, path in enumerate(self.files):
            key = f"{path}|{os.path.getsize(path)}|{int(os.path.getmtime(path))}"
            if key not in cache:
                log(f"indexing {os.path.basename(path)} ({os.path.getsize(path) / 1e6:.0f} MB)")
                try:
                    cache[key] = read_pack_index(path)
                except (OSError, ValueError, struct.error) as err:
                    log(f"skipped {os.path.basename(path)}: {err}")
                    cache[key] = []
                changed = True
            for name, start, length, r in cache[key]:
                self.sprites[name] = (fi, start, length, r)
        if changed:
            os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
            live = {f"{p}|{os.path.getsize(p)}|{int(os.path.getmtime(p))}" for p in self.files}
            json.dump({k: v for k, v in cache.items() if k in live}, open(self.cache_path, "w", encoding="utf-8"))

    def names(self):
        return self.sprites.keys()

    def source(self, name):
        fi = self.sprites[name][0]
        return os.path.basename(self.files[fi])

    def _page(self, fi, start, length):
        key = (fi, start)
        if key not in self._pages:
            import bpy
            with open(self.files[fi], "rb") as f:
                f.seek(start)
                data = f.read(length)
            tmp = os.path.join(tempfile.gettempdir(), f"pzss_page_{os.getpid()}.png")
            open(tmp, "wb").write(data)
            img = bpy.data.images.load(tmp, check_existing=False)
            w, h = img.size
            px = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
            bpy.data.images.remove(img)
            os.remove(tmp)
            arr = (px.reshape(h, w, 4)[::-1] * 255 + 0.5).astype(np.uint8)
            if len(self._pages) > 8:                    # keep a few pages decoded
                self._pages.pop(next(iter(self._pages)))
            self._pages[key] = arr
        return self._pages[key]

    def image(self, name):
        """The sprite as drawn in game: its full tile canvas (tw x th), H x W x 4 uint8."""
        fi, start, length, r = self.sprites[name]
        x, y, w, h, ox, oy, tw, th = r
        page = self._page(fi, start, length)
        full = np.zeros((th, tw, 4), dtype=np.uint8)
        full[oy:oy + h, ox:ox + w] = page[y:y + h, x:x + w]
        return full


# ---------------------------------------------------------------- flattening (pz_pack.py maths, vectorised)

def _sample(full, sx, sy):
    H, W = full.shape[:2]
    xi = np.clip(sx.astype(int), 0, W - 1)
    yi = np.clip(sy.astype(int), 0, H - 1)
    return full[yi, xi]


def bbox(full):
    ys, xs = np.nonzero(full[:, :, 3])
    if not len(xs):
        return 0, 0, full.shape[1], full.shape[0]
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def floor(full, size=128):
    """Floor diamond -> square texture (u, v) -> diamond x = W/2 + (u - v) W/2, y = top + (u + v) * 32 * W/128."""
    H, W = full.shape[:2]
    rows = np.nonzero(full[:, :, 3].any(axis=1))[0]
    top = rows[0] if len(rows) else H - 64
    dw, dh = W / 2.0, 32.0 * (W / 128.0)
    e = 2.0 / 64                            # stay ~2 px inside the soft outline (no seams when tiled)
    g = (np.arange(size) + 0.5) / size
    u, v = np.meshgrid(e + (1 - 2 * e) * g, e + (1 - 2 * e) * g)
    out = _sample(full, dw + (u - v) * dw, top + (u + v) * dh).copy()
    out[:, :, 3] = np.where(out[:, :, 3] > 0, 255, 0)
    return out


WALL_H = 194        # wall height in px on a 2x tile (= 2.47 m at the game's 2:1 projection)
WALL_M = 2.47


def wall_side(full):
    x0, _, x1, _ = bbox(full)
    return "w" if (x0 + x1) / 2 < full.shape[1] / 2 else "n"


def wall(full, side=None, scale=2):
    """Wall-edge sprite (fence, wall, sign, tent wall) -> flat face, u along the wall, row 0 = top. 1 tile = 1 m wide."""
    side = side or wall_side(full)
    W = full.shape[1]
    half = W / 2.0
    ow, oh = int(72 * scale), int(WALL_H * scale)
    u, v = np.meshgrid((np.arange(ow) + 0.5) / ow, (np.arange(oh) + 0.5) / oh)
    if side in ("w", "e"):            # west edge: SW -> NW; east edge: SE -> NE (the west edge moved half a tile down-right)
        sx, sy = u * half, (half / 2) * (1 - u) + v * WALL_H
        if side == "e":
            sx, sy = sx + half, sy + half / 2
    else:                             # north edge: NW -> NE; south edge: SW -> SE (moved half a tile down-left)
        sx, sy = half + u * half, (half / 2) * u + v * WALL_H
        if side == "s":
            sx, sy = sx - half, sy + half / 2
    return _sample(full, sx, sy), side


def body_columns(img, min_fill=0.03):
    """(first, last) column of a flattened wall's body (middle 70% of the height), or None."""
    h = img.shape[0]
    part = img[int(h * 0.15):int(h * 0.85)]
    cols = np.nonzero((part[:, :, 3] > 127).sum(axis=0) > min_fill * part.shape[0])[0]
    if not len(cols) or cols[-1] - cols[0] + 1 < img.shape[1] * 0.5:
        return None             # a short piece (a gable's low triangle) has no full-height body: keep it whole
    return int(cols[0]), int(cols[-1])


def tile_span(img, side):
    """(first, last) column the tile's edge covers in a flattened n / w wall (the span every full wall's body has:
    n 0-134, w 4-143 of 144). For short pieces (gable triangles, fascia boards) that have no full-height body."""
    W = img.shape[1]
    k = W / 144.0
    if side == "n":
        return 0, min(W - 1, int(round(134 * k)))
    if side == "w":
        return int(round(4 * k)), W - 1
    return None


def post(full):
    """A thin upright post sprite (the WallSE corner pillar) -> (strip texture, width m, height m, base m)."""
    x0, y0, x1, y1 = bbox(full)
    H, W = full.shape[:2]
    k = W / 128.0
    strip = np.ascontiguousarray(full[y0:y1, x0:x1])
    return strip, max((x1 - x0) / (90.5 * k), 0.02), (y1 - y0) / (78.4 * k), ((H - W / 2) - y1) / (78.4 * k)


def roof(full, size=128):
    """A sloped roof tile -> (texture, heights) or None. The outline's four corner points give the height of each tile
    corner (screen x of a corner doesn't depend on its height): left = SW, right = NE, top of the middle column = NW,
    bottom = SE. heights in metres above the floor of the roof's level: {"nw","ne","sw","se"}. None when the piece
    doesn't cover the whole tile (trim, ridge caps): those stay cards."""
    H, W = full.shape[:2]
    a = full[:, :, 3] > 127
    cols = np.nonzero(a.any(axis=0))[0]
    if not len(cols) or cols[0] > W * 0.06 or cols[-1] < W * 0.94:
        return None
    half, k = W // 2, W / 128.0

    def rows(c0, c1):
        r = np.nonzero(a[:, c0:c1].any(axis=1))[0]
        return r
    left, right, mid = rows(cols[0], cols[0] + 3), rows(cols[-1] - 2, cols[-1] + 1), rows(half - 1, half + 1)
    if not (len(left) and len(right) and len(mid)):
        return None
    px = {"sw": (H - W / 4) - left.mean(), "ne": (H - W / 4) - right.mean(),
          "nw": (H - W / 2) - mid.min(), "se": H - mid.max()}
    m = {c: v / (78.4 * k) for c, v in px.items()}
    if min(m.values()) < -0.4 or max(m.values()) > 4.0:
        return None
    g = (np.arange(size) + 0.5) / size
    u, v = np.meshgrid(g, g)                       # u east, v south; row 0 = north
    z = px["nw"] * (1 - u) * (1 - v) + px["ne"] * u * (1 - v) + px["sw"] * (1 - u) * v + px["se"] * u * v
    sx = half + (u - v) * half
    sy = (H - W / 2) + (u + v) * (W / 4) - z
    out = _sample(full, sx, sy).copy()
    out[:, :, 3] = np.where(out[:, :, 3] > 0, 255, 0)
    return out, m


def surface(full, height, size=128, opaque=True):
    """The sprite's art laid onto a known surface over the tile: height(u, v) in metres (u east, v south, -0.5..0.5).
    Returns a square texture, row 0 = north. opaque: fill the soft see-through edge of the art from its neighbours
    (roof tiles: no slivers at the seams), else keep the art's own cut-out (eaves)."""
    H, W = full.shape[:2]
    half, k = W / 2.0, W / 128.0
    g = (np.arange(size) + 0.5) / size
    u, v = np.meshgrid(g, g)
    z = np.asarray(height(u - 0.5, v - 0.5), dtype=float) * (78.4 * k)
    sx = half + (u - v) * half
    sy = (H - W / 2) + (u + v) * (W / 4) - z
    out = _sample(full, sx, sy).copy()
    solid = out[:, :, 3] > 127
    if opaque and solid.any():
        for _ in range(12):                      # grow the art over the see-through fringe, a pixel a pass
            if solid.all():
                break
            grown = solid.copy()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                src = np.roll(np.roll(solid, dy, 0), dx, 1)
                fill = src & ~grown
                out[fill] = np.roll(np.roll(out, dy, 0), dx, 1)[fill]
                grown |= fill
            solid = grown
        if not solid.all():
            out[~solid, :3] = out[solid, :3].mean(axis=0)
        out[:, :, 3] = 255
    else:
        out[:, :, 3] = np.where(solid, 255, 0)
    return out


def crop_columns(img, min_fill=0.03, body=False):
    """Cut empty edge columns (under 3% of a column more than half opaque) so panels repeated every metre meet.
    body: judge only the middle 70% of the height, so a razor coil on top or a post's foot below that sticks out past
    the panel doesn't count."""
    h = img.shape[0]
    part = img[int(h * 0.15):int(h * 0.85)] if body else img
    cols = np.nonzero((part[:, :, 3] > 127).sum(axis=0) > min_fill * part.shape[0])[0]
    return img if not len(cols) else np.ascontiguousarray(img[:, cols[0]:cols[-1] + 1])


def panel(full, side=None, stretch=True, strip_pole=False):
    """A fence/wall panel texture for one tile, row 0 = top. Returns (image, overhang_left, overhang_right) with the
    overhangs as fractions of the tile.

    stretch: crop the panel to its body (ignoring a coil on top / feet below) so it fills the tile and neighbours meet;
    off: keep the sprite's true width (gaps where the art doesn't reach the tile edge). strip_pole: cut a thin built-in
    pole off either edge (the chain-link panels carry one; the fence gets the game's 3D pole instead). Coil overhang:
    columns beyond the body that hold only the top part (razor coil) are kept, so the coil runs on into the next tile."""
    flat, side = wall(full, side)
    if not stretch:
        return flat, 0.0, 0.0
    h, w = flat.shape[:2]
    a = flat[:, :, 3] > 127
    body = a[int(h * 0.15):int(h * 0.85)]
    cols = np.nonzero(body.sum(axis=0) > 0.03 * body.shape[0])[0]
    if not len(cols):
        return flat, 0.0, 0.0
    c0, c1 = int(cols[0]), int(cols[-1])
    if strip_pole:                                         # thin solid column(s) at an edge = a pole
        solid = body.mean(axis=0)
        for _ in range(12):
            if c1 - c0 > 10 and solid[c0] > 0.8:
                c0 += 1
            else:
                break
        for _ in range(12):
            if c1 - c0 > 10 and solid[c1] > 0.8:
                c1 -= 1
            else:
                break
        while c1 - c0 > 10 and body[:, c0].mean() < 0.01:
            c0 += 1
        while c1 - c0 > 10 and body[:, c1].mean() < 0.01:
            c1 -= 1
    top = a[:int(h * 0.2)]
    max_ext = int((c1 - c0) * 0.2)
    e0 = 0
    while e0 < max_ext and c0 - e0 - 1 >= 0 and top[:, c0 - e0 - 1].any():
        e0 += 1
    e1 = 0
    while e1 < max_ext and c1 + e1 + 1 < w and top[:, c1 + e1 + 1].any():
        e1 += 1
    if strip_pole and c1 - c0 > 20:                       # the pole's faint 1-2 px sliver at the very edge
        c0, c1 = c0 + 2, c1 - 2
    img = np.ascontiguousarray(flat[:, c0 - e0:c1 + e1 + 1]).copy()
    if strip_pole:                                         # the pole's cap sticks up above the panel: clear it
        rows = np.nonzero((img[:, :, 3] > 127).mean(axis=1) > 0.15)[0]
        if len(rows) and rows[0] > 2:
            img[:rows[0] - 1, :, 3] = 0
    if e0:
        img[int(h * 0.2):, :e0, 3] = 0                     # overhang: only the coil, never a neighbour's post or foot
    if e1:
        img[int(h * 0.2):, img.shape[1] - e1:, 3] = 0
    bw = float(c1 - c0 + 1)
    return img, e0 / bw, e1 / bw


def box(full, scale=2):
    """Box-shaped prop (crate, Hesco) -> top/left/right face textures + size in metres."""
    x0, y0, x1, y1 = bbox(full)
    c, a = (x0 + x1) / 2.0, (x1 - x0) / 2.0
    h = max(y1 - a - y0, 1.0)
    n = int(64 * scale)
    nh = max(int(h * scale), 1)
    g = (np.arange(n) + 0.5) / n
    u, v = np.meshgrid(g, g)
    faces = {"top": _sample(full, c + (u - v) * a, y0 + (u + v) * a / 2)}
    uu, vv = np.meshgrid(g, (np.arange(nh) + 0.5) / nh)
    lx, ly = c - a + uu * a, y1 - a / 2 + uu * a / 2
    faces["left"] = _sample(full, lx, ly - h + vv * h)
    rx, ry = c + uu * a, y1 - uu * a / 2
    faces["right"] = _sample(full, rx, ry - h + vv * h)
    size = {"side_m": round(a / 64.0, 3), "height_m": round(h / 78.4, 3)}
    return faces, size


def opaque_fraction(full):
    return float((full[:, :, 3] > 0).mean())
