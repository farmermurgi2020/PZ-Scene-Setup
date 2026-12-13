"""Assembly rules: game placement rules applied for you (fence runs with poles, tile snapping).

Fence: drawn with the Draw fence tool (ui_assets) as runs along the tile grid lines, like the game's fences on tile
edges. build_fence makes one object from the runs: flat panels along each run (none on gates) and the family's pole at
every end, corner and gate side plus every N tiles from each run's start, as in-game (chain-link: every 2). Fences whose
panels carry their own posts (the military razor-wire fence) get no extra poles.
"""
import json
import math
import os

import bpy
from mathutils import Matrix, Vector

from . import convert, service, sprites

# A fence type: label, the panel pattern along X (east-west runs) and along Y (north-south runs) as "sprite:side" tokens
# (side n or w = which edge of the sprite's tile is flattened; leave it out to guess), repeated tile by tile by world
# position, and an optional pole sprite every N tiles (plus ends, corners and gate sides).
FENCES = {
    "CHAIN": {"label": "Chain-link", "x": ["fencing_01_56:n"], "y": ["fencing_01_56:n"],
              "pole": "fencing_01_61", "every": 2},
    "RAZOR": {"label": "Military razor wire", "x": ["fencing_01_88:n", "fencing_01_89:n"],
              "y": ["fencing_01_90:w", "fencing_01_91:w"], "pole": None, "every": 0},   # posts are in the panels
}
CUSTOM_FILE = "fence_types.json"


def _custom_path():
    return os.path.join(service.lib().root, CUSTOM_FILE)


def custom_types():
    try:
        return json.load(open(_custom_path(), encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def fence_types():
    out = dict(FENCES)
    out.update(custom_types())
    return out


def save_custom(key, data):
    d = custom_types()
    d[key] = data
    with open(_custom_path() + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(_custom_path() + ".tmp", _custom_path())


def remove_custom(key):
    d = custom_types()
    if d.pop(key, None) is not None:
        with open(_custom_path(), "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)


def describe(t):
    pole = f"pole every {t['every']} tiles" if t.get("pole") and t.get("every") else (
        "poles at ends and corners" if t.get("pole") else "no extra poles")
    return f"{len(t['x'])}-tile pattern, {pole}"


def _panel_material(C, token):
    sprite, _, side = token.partition(":")
    flat, side = sprites.wall(C.index.image(sprite), side or None)
    path = convert.save_png(sprites.crop_columns(flat, body=True), f"{C.tex_dir}/{sprite}_{side}_panel.png")
    return convert.material(path)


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


def build_fence(segments, kind, coll, name=None):
    """segments: [(a, b, gate)] with a, b world points on the ground. Returns (object, panels, poles)."""
    t = fence_types()[kind]
    label, pole_sprite, every = t["label"], t.get("pole"), int(t.get("every") or 0)
    C = service.ctx()
    tokens = list(dict.fromkeys(t["x"] + t["y"]))
    mats = [_panel_material(C, k) for k in tokens]
    origin = Vector(segments[0][0])
    verts, faces, uvs, face_mat, poles = [], [], [], [], {}
    h = sprites.WALL_M
    for a, b, gate in segments:
        a, b = Vector(a) - origin, Vector(b) - origin
        b.z = a.z = 0.0
        length = (b - a).length
        if length < 1e-3:
            continue
        for p in (a, b):                                   # ends, corners and gate sides
            poles[(round(p.x, 3), round(p.y, 3))] = p
        if every:
            for i in range(every, int(math.floor(length + 1e-6)), every):
                q = a.lerp(b, i / length)
                poles[(round(q.x, 3), round(q.y, 3))] = q
        if gate:
            continue
        along_x = abs(b.x - a.x) >= abs(b.y - a.y)
        pattern = t["x"] if along_x else t["y"]
        lo, hi = (a, b) if (a.x, a.y) <= (b.x, b.y) else (b, a)     # panels always read west->east / south->north
        n_tiles = max(1, int(round(length)))
        for i in range(n_tiles):                                     # one panel per tile, pattern by world position
            p0, p1 = lo.lerp(hi, i / n_tiles), lo.lerp(hi, (i + 1) / n_tiles)
            world = (origin.x + p0.x) if along_x else (origin.y + p0.y)
            tok = pattern[int(math.floor(world + 0.5)) % len(pattern)]
            k = len(verts)
            verts += [(p0.x, p0.y, 0), (p1.x, p1.y, 0), (p1.x, p1.y, h), (p0.x, p0.y, h)]
            faces.append((k, k + 1, k + 2, k + 3))
            uvs += [(0, 0), (1, 0), (1, 1), (0, 1)]
            face_mat.append(tokens.index(tok))
    me = convert._mesh(name or f"Fence_{label.replace(' ', '')}", verts, faces, uvs, mats, face_mat=face_mat)
    ob = bpy.data.objects.new(me.name, me)
    coll.objects.link(ob)
    ob.location = origin
    ob["pz_fence"] = kind
    npoles = len(poles) if pole_sprite else 0
    if pole_sprite and poles:
        src = service.piece(pole_sprite, coll)             # the game's own pole (library / Viewpoint 3D model)
        c = sum((Vector(co[:2]) for co in src.bound_box), Vector((0, 0))) / 8   # the model sits off the tile centre
        pm = src.data.copy()
        pm.transform(Matrix.Translation((-c.x, -c.y, 0)))
        src_me = src.data
        bpy.data.objects.remove(src, do_unlink=True)
        if src_me.users == 0:
            bpy.data.meshes.remove(src_me)
        base = len(me.materials)
        for m in pm.materials:
            me.materials.append(m)
        import bmesh
        bm = bmesh.new()
        bm.from_mesh(me)
        uv = bm.loops.layers.uv.active or bm.loops.layers.uv.new("UVMap")
        pb = bmesh.new()
        pb.from_mesh(pm)
        puv = pb.loops.layers.uv.active
        for p in poles.values():                           # pole geometry merged in: one object, deleted as one
            vmap = {v: bm.verts.new(v.co + p) for v in pb.verts}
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
        bm.to_mesh(me)
        bm.free()
        bpy.data.meshes.remove(pm)
    me.update()
    return ob, len(faces), npoles


def set_tile_snap(scene, on):
    ts = scene.tool_settings
    ts.use_snap = on
    if on:
        ts.snap_elements = {'INCREMENT'}
        ts.use_snap_grid_absolute = True
        ts.use_snap_rotate = True
        ts.snap_angle_increment_3d = math.radians(90)
