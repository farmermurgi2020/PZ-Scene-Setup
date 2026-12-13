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
GAME_PACKS = ("Tiles2x.pack", "Tiles2x.floor.pack", "JumboTrees2x.pack", "JumboTreesBigs2x.pack")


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
    if side == "w":
        sx, sy = u * half, (half / 2) * (1 - u) + v * WALL_H
    else:
        sx, sy = half + u * half, (half / 2) * u + v * WALL_H
    return _sample(full, sx, sy), side


def crop_columns(img, min_fill=0.03, body=False):
    """Cut empty edge columns (under 3% of a column more than half opaque) so panels repeated every metre meet.
    body: judge only the middle 70% of the height, so a razor coil on top or a post's foot below that sticks out past
    the panel doesn't count."""
    h = img.shape[0]
    part = img[int(h * 0.15):int(h * 0.85)] if body else img
    cols = np.nonzero((part[:, :, 3] > 127).sum(axis=0) > min_fill * part.shape[0])[0]
    return img if not len(cols) else np.ascontiguousarray(img[:, cols[0]:cols[-1] + 1])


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
