"""Assembly rules: game placement rules applied for you (fence runs with poles, tile snapping).

Fence: drawn with the Draw fence tool (ui_assets) as runs along the tile grid lines, like the game's fences on tile
edges. build_fence makes one object from the runs: flat panels along each run (none on gates) and the family's pole at
every end, corner and gate side plus every N tiles from each run's start, as in-game (chain-link: every 2). Fences whose
panels carry their own posts (the military razor-wire fence) get no extra poles.
"""
import math

import bpy
from mathutils import Matrix, Vector

from . import convert, service, sprites

FENCES = {   # key: label, flat panel sprite, pole sprite (None: posts are part of the panel), pole every N tiles
    "CHAIN": ("Chain-link", "fencing_01_56", "fencing_01_61", 2),
    "RAZOR": ("Military razor wire", "fencing_01_89", None, 0),
}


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
    label, panel_sprite, pole_sprite, every = FENCES[kind]
    C = service.ctx()
    flat, _ = sprites.wall(C.index.image(panel_sprite))
    mat = convert.material(convert.save_png(sprites.crop_columns(flat), f"{C.tex_dir}/{panel_sprite}_wall.png"))
    origin = Vector(segments[0][0])
    verts, faces, uvs, poles = [], [], [], {}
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
        n = len(verts)
        verts += [(a.x, a.y, 0), (b.x, b.y, 0), (b.x, b.y, h), (a.x, a.y, h)]
        faces.append((n, n + 1, n + 2, n + 3))
        uvs += [(0, 0), (length, 0), (length, 1), (0, 1)]
    me = convert._mesh(name or f"Fence_{label.replace(' ', '')}", verts, faces, uvs, [mat])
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
