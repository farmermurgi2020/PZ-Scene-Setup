"""Assembly rules: game placement rules applied for you (fences and walls drawn on the tile grid, tile snapping).

A fence is drawn (ui_assets Draw fence) as runs along the tile grid lines, as the game's fences stand on tile edges.
Each tile gets one panel from the type's pattern (the pattern restarts at every run's start, so a run always begins with
its first panel); a gate is the game's 4-tile double gate. The type's pole goes at run ends, corners and gate sides and
every N tiles. A fence is ONE object that remembers its tiles (custom properties), so Separate and Delete can cut it.
"""
import json
import math
import os

import bpy
from mathutils import Matrix, Vector

from . import convert, service, sprites

WIRE_GATE_X = ["fixtures_doors_fences_01_66:n", "fixtures_doors_fences_01_67:n",
               "fixtures_doors_fences_01_74:n", "fixtures_doors_fences_01_75:n"]      # game DoubleDoor 1-4, west->east
WIRE_GATE_Y = ["fixtures_doors_fences_01_72:w", "fixtures_doors_fences_01_73:w",
               "fixtures_doors_fences_01_64:w", "fixtures_doors_fences_01_65:w"]      # south->north
GATE_TILES = 4

# A fence type: label; panel pattern along X (east-west runs) and along Y (north-south runs) as "sprite:side" tokens
# (side n or w = which edge of the sprite's tile is flattened; leave it out to guess), the first panel starting every
# run; an optional pole sprite every N tiles; gate_x / gate_y = the 4 gate tiles in world order; stretch = fill the
# tile (else true width); strip_pole = cut a thin pole out of the panel art (the 3D pole replaces it); models = a panel
# sprite that has a Viewpoint 3D model is placed as that model, not as a flat picture (default on).
FENCES = {
    "CHAIN": {"label": "Chain-link", "x": ["fencing_01_56:n"], "y": ["fencing_01_58:w"],
              "pole": "fencing_01_61", "every": 2, "stretch": True, "strip_pole": True,
              "gate_x": WIRE_GATE_X, "gate_y": WIRE_GATE_Y},
    "RAZOR": {"label": "Military razor wire", "x": ["fencing_01_89:n", "fencing_01_88:n"],
              "y": ["fencing_01_90:w", "fencing_01_91:w"], "pole": None, "every": 0,    # posts are in the panels
              "stretch": True, "strip_pole": False, "gate_x": WIRE_GATE_X, "gate_y": WIRE_GATE_Y},
}
CUSTOM_FILE = "fence_types.json"


def _custom_path():
    return os.path.join(service.lib().root, CUSTOM_FILE)


def _load():
    try:
        return json.load(open(_custom_path(), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def custom_types():
    return {k: v for k, v in _load().items() if not k.startswith("_")}


def fence_types():
    out = {k: dict(v) for k, v in FENCES.items()}
    out.update(custom_types())
    for sw in ("stretch", "models"):                         # the panel's switches, per type
        for k, v in _load().get("_" + sw, {}).items():
            if k in out:
                out[k][sw] = bool(v)
    return out


def set_stretch(kind, on):
    set_switch(kind, "stretch", on)


def set_switch(kind, switch, on):
    d = _load()
    d.setdefault("_" + switch, {})[kind] = bool(on)
    with open(_custom_path() + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(_custom_path() + ".tmp", _custom_path())


def save_custom(key, data):
    d = _load()
    d[key] = data
    with open(_custom_path() + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(_custom_path() + ".tmp", _custom_path())


def remove_custom(key):
    d = _load()
    if d.pop(key, None) is not None:
        with open(_custom_path(), "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)


def describe(t):
    pole = f"pole every {t['every']} tiles" if t.get("pole") and t.get("every") else (
        "poles at ends and corners" if t.get("pole") else "no extra poles")
    gate = ", 4-tile gate" if t.get("gate_x") else ""
    return f"{len(t['x'])}-tile pattern, {pole}{gate}"


def _panel(C, token, t, gate):
    """(material, overhang left, overhang right) for one panel token."""
    sprite, _, side = token.partition(":")
    stretch, strip = bool(t.get("stretch", True)), bool(t.get("strip_pole")) and not gate
    img, el, er = sprites.panel(C.index.image(sprite), side or None, stretch=stretch, strip_pole=strip)
    tag = ("s" if stretch else "t") + ("p" if strip else "")
    path = convert.save_png(img, f"{C.tex_dir}/{sprite}_{side or 'a'}_{tag}.png")
    return convert.material(path), el, er


def safe_collection(context):
    """Where new pieces go: the active collection, unless it belongs to a character (or holds one) or is a built fence's
    own collection; then a "PZ Set" collection in the scene."""
    c = context.collection
    if c is None or c.name.startswith(("CH_", "FENCE_")) or any(o.type == 'ARMATURE' for o in c.all_objects):
        c = bpy.data.collections.get("PZ Set")
        if c is None:
            c = bpy.data.collections.new("PZ Set")
        if c not in context.scene.collection.children_recursive:
            context.scene.collection.children.link(c)
    return c


def plan(segments, t):
    """segments [(a, b, gate)] in world space -> (tiles, poles). tile = [x0, y0, x1, y1, token, gate] read west->east or
    south->north; poles = [[x, y]] at run ends, corners, gate sides and every N tiles from each run's start."""
    every = int(t.get("every") or 0) if t.get("pole") else 0
    tiles, poles = [], {}
    for a, b, gate in segments:
        a, b = Vector((a[0], a[1])), Vector((b[0], b[1]))
        n = int(round((b - a).length))
        if n < 1:
            continue
        along_x = abs(b.x - a.x) >= abs(b.y - a.y)
        d = (b - a) / n
        forward = (d.x > 0) if along_x else (d.y > 0)
        pattern = (t.get("gate_x") if along_x else t.get("gate_y")) if gate else (t["x"] if along_x else t["y"])
        pattern = pattern or (t["x"] if along_x else t["y"])
        for i in range(n):
            p0, p1 = a + d * i, a + d * (i + 1)
            if gate:            # the gate's pieces are in world order
                tok = pattern[(i if forward else n - 1 - i) % len(pattern)]
            else:               # the pattern starts at the run's start
                tok = pattern[i % len(pattern)]
            lo, hi = (p0, p1) if forward else (p1, p0)
            tiles.append([round(lo.x, 4), round(lo.y, 4), round(hi.x, 4), round(hi.y, 4), tok, bool(gate)])
        for p in (a, b):
            poles[(round(p.x, 3), round(p.y, 3))] = 1
        if every and not gate:
            for i in range(every, n, every):
                q = a + d * i
                poles[(round(q.x, 3), round(q.y, 3))] = 1
    return tiles, [list(k) for k in poles]


def _touching(poles, tiles):
    ends = {(round(x, 3), round(y, 3)) for t in tiles for x, y in ((t[0], t[1]), (t[2], t[3]))}
    return [p for p in poles if (round(p[0], 3), round(p[1], 3)) in ends]


def _has_model(C, token):
    return bool(C.vs_dir) and convert.method_for(C, token.partition(":")[0]) == "model"


def _take_mesh(sprite, coll, exact=False):
    """The library piece's mesh (a copy, placed as the game places the sprite on its tile, tile centre = origin); the
    temporary object is removed."""
    src = service.piece(sprite, coll, exact=exact)
    me = src.data.copy()
    me.transform(src.matrix_world)
    src_me = src.data
    bpy.data.objects.remove(src, do_unlink=True)
    if src_me.users == 0:
        bpy.data.meshes.remove(src_me)
    return me


def _merge(bm, me, pm, matrices):
    """Copy mesh pm into bmesh bm once per matrix, with its materials appended to me; pm is removed."""
    import bmesh
    base = len(me.materials)
    for m in pm.materials:
        me.materials.append(m)
    uv = bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")
    pb = bmesh.new()
    pb.from_mesh(pm)
    puv = pb.loops.layers.uv.active
    for mat in matrices:
        vmap = {v: bm.verts.new(mat @ v.co) for v in pb.verts}
        for f in pb.faces:
            try:
                nf = bm.faces.new([vmap[v] for v in f.verts])
            except ValueError:
                continue
            nf.material_index = base + f.material_index
            nf.smooth = f.smooth
            if puv is not None:
                for l_new, l_old in zip(nf.loops, f.loops):
                    l_new[uv].uv = l_old[puv].uv
    pb.free()
    bpy.data.meshes.remove(pm)


def _extent(me):
    xs = [v.co.x for v in me.vertices] or [0.0]
    ys = [v.co.y for v in me.vertices] or [0.0]
    return min(xs), max(xs), min(ys), max(ys)


def _model_matrix(pm, side, x0, y0, x1, y1):
    """Where a tile's 3D model goes: its tile is the one whose north (n) or west (w) edge is the fence line; a model
    made for the other edge is turned a quarter so it stands on the line."""
    along_x = abs(x1 - x0) >= abs(y1 - y0)
    if side not in ("n", "w"):                       # guess from the model: long in X = a north-edge piece
        ax, bx, ay, by = _extent(pm)
        side = "n" if (bx - ax) >= (by - ay) else "w"
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ax, bx, ay, by = _extent(pm)
    if along_x:
        turn = 0.0 if side == "n" else -math.pi / 2  # west edge (x=-0.5) -> north edge (y=+0.5)
        mid = (ay + by) / 2 if side == "n" else -(ax + bx) / 2
        centre = (cx, cy if abs(mid) < 0.2 else cy - 0.5, 0)     # a mid-tile panel stands on the line itself
    else:
        turn = 0.0 if side == "w" else math.pi / 2   # north edge (y=+0.5) -> west edge (x=-0.5)
        mid = (ax + bx) / 2 if side == "w" else -(ay + by) / 2
        centre = (cx if abs(mid) < 0.2 else cx + 0.5, cy, 0)
    return Matrix.Translation(centre) @ Matrix.Rotation(turn, 4, 'Z')


def _fill_mesh(me, tiles, poles, t, coll):
    """Panels (one quad per tile, or the sprite's own 3D model) and the pole geometry, in the object's own space."""
    import bmesh
    C = service.ctx()
    h = sprites.WALL_M
    tokens = list(dict.fromkeys(tl[4] for tl in tiles))
    gate_of = {tl[4]: tl[5] for tl in tiles}
    use_models = bool(t.get("models", True))
    model_toks = [k for k in tokens if use_models and _has_model(C, k)]
    flat_toks = [k for k in tokens if k not in model_toks]
    panels = {k: _panel(C, k, t, gate_of[k]) for k in flat_toks}
    me.clear_geometry()
    me.materials.clear()
    for k in flat_toks:
        me.materials.append(panels[k][0])
    verts, faces, uvs, fm = [], [], [], []
    for n, (x0, y0, x1, y1, tok, gate) in enumerate(tiles):
        if tok in model_toks:
            continue
        _, el, er = panels[tok]
        a, b = Vector((x0, y0, 0)), Vector((x1, y1, 0))
        d = (b - a).normalized()
        off = Vector((-d.y, d.x, 0)) * (0.0006 if n % 2 else -0.0006)   # overlapping coil overhangs: no flicker
        a, b = a - d * el + off, b + d * er + off
        k = len(verts)
        verts += [tuple(a), tuple(b), (b.x, b.y, h), (a.x, a.y, h)]
        faces.append((k, k + 1, k + 2, k + 3))
        uvs += [(0, 0), (1, 0), (1, 1), (0, 1)]
        fm.append(flat_toks.index(tok))
    tmp = convert._mesh("pzss_tmp", verts, faces, uvs, [panels[k][0] for k in flat_toks], face_mat=fm)
    bm = bmesh.new()
    bm.from_mesh(tmp)
    bpy.data.meshes.remove(tmp)
    for tok in model_toks:                                   # the game's own 3D model, one per tile
        sprite, _, side = tok.partition(":")
        pm = _take_mesh(sprite, coll, exact=True)
        mats = [_model_matrix(pm, side, x0, y0, x1, y1) for x0, y0, x1, y1, tk, _g in tiles if tk == tok]
        _merge(bm, me, pm, mats)
    pole_sprite = t.get("pole")
    if pole_sprite and poles:
        pm = _take_mesh(pole_sprite, coll)                   # the game's own pole (library / Viewpoint 3D model)
        ax, bx, ay, by = _extent(pm)                         # the model sits off the tile centre
        cx, cy = (ax + bx) / 2, (ay + by) / 2
        _merge(bm, me, pm, [Matrix.Translation((x - cx, y - cy, 0)) for x, y in poles])   # one object, deleted as one
    bm.to_mesh(me)
    bm.free()
    me.update()


def _store(ob, kind, tiles, poles):
    ob["pz_fence"] = kind
    ob["pz_tiles"] = json.dumps(tiles)
    ob["pz_poles"] = json.dumps(poles)


def _new_object(name, kind, tiles, poles, t, coll, matrix=None):
    me = bpy.data.meshes.new(name)
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    if matrix is not None:
        ob.matrix_world = matrix
    _fill_mesh(me, tiles, poles, t, coll)
    _store(ob, kind, tiles, poles)
    return ob


def build_fence(segments, kind, coll, name=None):
    """segments: [(a, b, gate)] world points on the ground (z = the first point's). Returns (object, panels, poles)."""
    t = fence_types()[kind]
    z = segments[0][0][2] if len(segments[0][0]) > 2 else 0.0
    origin = Vector((segments[0][0][0], segments[0][0][1], z))
    local = [((a[0] - origin.x, a[1] - origin.y), (b[0] - origin.x, b[1] - origin.y), g) for a, b, g in segments]
    tiles, poles = plan(local, t)
    if not t.get("pole"):
        poles = []
    ob = _new_object(name or f"Fence_{t['label'].replace(' ', '')}", kind, tiles, poles, t, coll,
                     Matrix.Translation(origin))
    return ob, len(tiles), len(poles)


def fences(scene):
    return [o for o in scene.objects if o.get("pz_tiles") and o.get("pz_fence") in fence_types()]


def cut(scene, a, b, mode):
    """Separate (mode SEPARATE) or delete (DELETE) the fence tiles lying on the grid line from a to b (world points).
    Returns how many tiles were cut."""
    done = 0
    for ob in fences(scene):
        inv = ob.matrix_world.inverted()
        la, lb = inv @ Vector((a[0], a[1], ob.matrix_world.translation.z)), inv @ Vector((b[0], b[1], ob.matrix_world.translation.z))
        la.z = lb.z = 0.0
        seg = lb - la
        L = seg.length
        if L < 1e-6:
            continue
        u = seg / L

        def on(x, y):
            v = Vector((x, y, 0)) - la
            along = v.dot(u)
            return abs((v - u * along).length) < 0.05 and -0.05 <= along <= L + 0.05
        tiles = json.loads(ob["pz_tiles"])
        poles = json.loads(ob.get("pz_poles", "[]"))
        inside = [tl for tl in tiles if on(tl[0], tl[1]) and on(tl[2], tl[3])]
        if not inside:
            continue
        rest = [tl for tl in tiles if tl not in inside]
        t = fence_types()[ob["pz_fence"]]
        kind = ob["pz_fence"]
        if mode == "SEPARATE":
            colls = list(ob.users_collection)
            new = _new_object(ob.name + "_part", kind, inside, _touching(poles, inside), t, colls[0], ob.matrix_world.copy())
            for c in colls[1:]:
                c.objects.link(new)
        done += len(inside)
        if rest:
            keep = _touching(poles, rest)
            _fill_mesh(ob.data, rest, keep, t, ob.users_collection[0])
            _store(ob, kind, rest, keep)
        else:
            me = ob.data
            bpy.data.objects.remove(ob, do_unlink=True)
            if me.users == 0:
                bpy.data.meshes.remove(me)
    return done


def set_tile_snap(scene, on):
    ts = scene.tool_settings
    ts.use_snap = on
    if on:
        ts.snap_elements = {'INCREMENT'}
        ts.use_snap_grid_absolute = True
        ts.use_snap_rotate = True
        ts.snap_angle_increment_3d = math.radians(90)
