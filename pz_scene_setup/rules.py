"""Assembly rules: game placement rules applied for you (fence poles, Hesco stacking, tile snapping).

Fence run: a "fence line" is a mesh of edges you draw (extrude with E, snap to the 1 m grid). Build fence turns it
into panels along every edge, a pole every N tiles from each run's start as in-game (chain-link: every 2), plus poles at
every corner and end. Edges marked as gates get no panel (poles on both sides).
"""
import math

import bpy
from mathutils import Vector

from . import convert, service, sprites

FENCES = {   # key: label, flat panel sprite, pole sprite, pole every N tiles
    "CHAIN": ("Chain-link", "fencing_01_56", "fencing_01_61", 2),
    "RAZOR": ("Razor wire", "fencing_01_89", "fencing_01_61", 2),
}
HESCO = {"fencing_01_96": "fencing_01_97", "fencing_01_98": "fencing_01_99",
         "fencing_01_100": "fencing_01_101", "fencing_01_102": "fencing_01_103"}
GATE_ATTR = "pz_gate"


def new_line(context, kind):
    me = bpy.data.meshes.new("FenceLine")
    me.from_pydata([(0, 0, 0), (2, 0, 0)], [(0, 1)], [])
    me.attributes.new(GATE_ATTR, 'BOOLEAN', 'EDGE')
    ob = bpy.data.objects.new(f"FenceLine_{FENCES[kind][0].replace(' ', '')}", me)
    ob["pz_fence"] = kind
    ob.location = context.scene.cursor.location
    ob.display_type = 'WIRE'
    ob.hide_render = True
    context.collection.objects.link(ob)
    return ob


def _out_collection(line):
    name = "FENCE_" + line.name
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        parent = line.users_collection[0] if line.users_collection else bpy.context.scene.collection
        parent.children.link(c)
    for o in list(c.objects):
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and getattr(data, "users", 1) == 0 and isinstance(data, bpy.types.Mesh):
            bpy.data.meshes.remove(data)
    return c


def build_fence(line):
    kind = line.get("pz_fence", "CHAIN")
    label, panel_sprite, pole_sprite, every = FENCES[kind]
    C = service.ctx()
    coll = _out_collection(line)
    me, mw = line.data, line.matrix_world
    gate = me.attributes.get(GATE_ATTR)
    pts = [mw @ v.co for v in me.vertices]
    # panel texture: the flattened, cropped fence sprite (1 m wide, repeated along each edge)
    flat, _ = sprites.wall(C.index.image(panel_sprite))
    mat = convert.material(convert.save_png(sprites.crop_columns(flat), f"{C.tex_dir}/{panel_sprite}_wall.png"))
    verts, faces, uvs, poles = [], [], [], {}
    h = sprites.WALL_M
    for e in me.edges:
        a, b = pts[e.vertices[0]], pts[e.vertices[1]]
        length = (Vector((b.x, b.y)) - Vector((a.x, a.y))).length
        if length < 1e-3:
            continue
        for p in (a, b):                                   # ends, corners and gate sides
            poles[(round(p.x, 3), round(p.y, 3))] = p.z
        n = int(math.floor(length + 1e-6))
        for i in range(every, n, every):                   # a pole every N tiles from the run's start
            t = i / length
            q = a.lerp(b, t)
            poles[(round(q.x, 3), round(q.y, 3))] = q.z
        if gate is not None and gate.data[e.index].value:
            continue
        k = len(verts)
        verts += [(a.x, a.y, a.z), (b.x, b.y, b.z), (b.x, b.y, b.z + h), (a.x, a.y, a.z + h)]
        faces.append((k, k + 1, k + 2, k + 3))
        uvs += [(0, 0), (length, 0), (length, 1), (0, 1)]
    if faces:
        pm = convert._mesh(f"FencePanels_{line.name}", verts, faces, uvs, [mat])
        coll.objects.link(bpy.data.objects.new(pm.name, pm))
    if poles:
        src = service.piece(pole_sprite, coll)            # the game's own pole (library / Viewpoint 3D model)
        bpy.context.view_layer.update()
        c = sum((Vector(co[:2]) for co in src.bound_box), Vector((0, 0))) / 8   # the model sits off the tile
        for i, ((x, y), z) in enumerate(sorted(poles.items())):
            ob = src if i == 0 else bpy.data.objects.new(src.name, src.data)
            if i:
                ob["pz_sprite"] = pole_sprite
                coll.objects.link(ob)
            ob.location = (x - c.x, y - c.y, z)
    line.hide_set(True)
    return coll, len(faces), len(poles)


def stack_hesco(objs, coll):
    """Put the game's stacked Hesco block on each selected ground block (same spot and turn)."""
    done = 0
    for o in objs:
        top = HESCO.get(o.get("pz_sprite", ""))
        if not top:
            continue
        new = service.piece(top, coll)
        new.matrix_world = o.matrix_world.copy()
        done += 1
    return done


def set_tile_snap(scene, on):
    ts = scene.tool_settings
    ts.use_snap = on
    if on:
        ts.snap_elements = {'INCREMENT'}
        ts.use_snap_grid_absolute = True
        ts.use_snap_rotate = True
        ts.snap_angle_increment_3d = math.radians(90)
