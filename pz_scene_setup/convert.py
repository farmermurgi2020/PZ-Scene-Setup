"""Turn a game sprite or vehicle into one Blender object (origin = tile centre on the ground, front = +Y, 1 tile = 1 m).

How (first that applies): the sprite has a Viewpoint 3D model -> that model; a floor sprite -> flat 1 m tile; a wall-edge
sprite (wall, fence, tent wall) -> flat panel with empty edge columns cropped; a box-shaped prop -> textured box; anything
else -> a standing card (crossed cards for plants). Vehicles: model + wheels + skin, joined into one object.
"""
import math
import os

import bmesh
import bpy
import numpy as np
from mathutils import Matrix

from . import sprites, vehicles, viewpoint

KINDS = {"model": "3D model", "floor": "floor tile", "wall": "flat panel", "box": "box", "card": "card"}
PX_PER_M_H, PX_PER_M_V = 90.5, 78.4      # 2x tiles: tile diagonal 1.414 m = 128 px; vertical x cos 30


class Context:
    """What the converter needs: sprite index, Viewpoint folder, game media + mod media roots, a texture cache."""
    def __init__(self, index, vs_dir, game_media, media_roots, tex_dir):
        self.index, self.vs_dir, self.game_media, self.media_roots, self.tex_dir = \
            index, vs_dir, game_media, media_roots, tex_dir
        os.makedirs(tex_dir, exist_ok=True)


# ---------------------------------------------------------------- images and materials

def save_png(arr, path):
    h, w = arr.shape[:2]
    im = bpy.data.images.new("pzss_tmp", w, h, alpha=True)
    im.pixels.foreach_set((arr[::-1].astype(np.float32) / 255.0).ravel())
    im.filepath_raw = path
    im.file_format = 'PNG'
    im.save()
    bpy.data.images.remove(im)
    return path


def image(path):
    name = "PZ_" + os.path.basename(path)
    for im in bpy.data.images:
        if im.name.startswith(name) and os.path.normcase(bpy.path.abspath(im.filepath)) == os.path.normcase(path):
            return im
    im = bpy.data.images.load(path, check_existing=False)
    im.name = name
    return im


def material(path, clip=True, tint=None, crisp=False):
    """Image material; alpha is a hard cut-out like the game."""
    key = "PZM_" + os.path.splitext(os.path.basename(path))[0] + (("_t%.2f_%.2f_%.2f" % tuple(tint)) if tint else "")
    m = bpy.data.materials.get(key)
    if m and m.node_tree:
        t = next((n for n in m.node_tree.nodes if n.type == 'TEX_IMAGE'), None)
        if t and t.image and os.path.normcase(bpy.path.abspath(t.image.filepath)) == os.path.normcase(path):
            return m
    m = bpy.data.materials.new(key)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.9
    t = nt.nodes.new("ShaderNodeTexImage")
    t.image = image(path)
    t.interpolation = "Closest" if crisp else "Linear"
    col = t.outputs["Color"]
    if tint:
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"; mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 1.0
        nt.links.new(col, mix.inputs["A"]); mix.inputs["B"].default_value = (*tint, 1)
        col = mix.outputs["Result"]
    nt.links.new(col, bsdf.inputs["Base Color"])
    if clip:
        nt.links.new(t.outputs["Alpha"], bsdf.inputs["Alpha"])
        m.surface_render_method = "DITHERED"
    m.use_backface_culling = False
    return m


def _mesh(name, verts, faces, uvs, mats, face_mat=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    uv = me.uv_layers.new(name="UVMap")
    li = 0
    for p in me.polygons:
        for k in p.loop_indices:
            uv.data[k].uv = uvs[li]
            li += 1
        if face_mat:
            p.material_index = face_mat[p.index]
    for m in mats:
        me.materials.append(m)
    return me


# ---------------------------------------------------------------- sprites

def method_for(ctx, name):
    if ctx.vs_dir and viewpoint.has(ctx.vs_dir, name):
        return "model"
    if name not in ctx.index.sprites:
        return None
    src = ctx.index.source(name).lower()
    if "floor" in src or name.startswith(("floors_", "blends_")):
        return "floor"
    full = ctx.index.image(name)
    H, W = full.shape[:2]
    x0, y0, x1, y1 = sprites.bbox(full)
    if name.startswith(("walls_", "fencing_")) or ((x1 - x0) <= 0.56 * W and (y1 - y0) > 0.45 * H
                                                     and (x1 <= W * 0.56 or x0 >= W * 0.44)):
        return "wall"
    if (x1 - x0) >= 0.7 * W and (y1 - y0) <= 1.5 * (x1 - x0) and not name.startswith(("vegetation_", "e_")):
        return "box"
    return "card"


def preview_png(ctx, name):
    path = os.path.join(ctx.tex_dir, "previews", name + ".png")
    if not os.path.isfile(path) and name in ctx.index.sprites:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        save_png(ctx.index.image(name), path)
    return path if os.path.isfile(path) else None


def _tex(ctx, name, arr, suffix=""):
    return save_png(arr, os.path.join(ctx.tex_dir, f"{name}{suffix}.png"))


def sprite_object(ctx, name, method=None):
    """One object for the sprite; returns (object, method)."""
    method = method or method_for(ctx, name)
    oname = "PZ_" + name
    if method == "model":
        key, turn, dx, dy, dz, sc = viewpoint.index(ctx.vs_dir)[0][name]
        src = viewpoint.mesh(ctx.vs_dir, key)
        me = src.copy()
        me.name = oname
        me.transform(Matrix.Translation((dx, -dy, dz)) @ Matrix.Rotation(math.radians(-turn), 4, 'Z') @ Matrix.Scale(sc, 4))
    elif method == "floor":
        m = material(_tex(ctx, name, sprites.floor(ctx.index.image(name))), clip=False)
        me = _mesh(oname, [(-.5, -.5, .002), (.5, -.5, .002), (.5, .5, .002), (-.5, .5, .002)], [(0, 1, 2, 3)],
                   [(0, 0), (1, 0), (1, 1), (0, 1)], [m])
    elif method == "wall":
        flat, side = sprites.wall(ctx.index.image(name))
        m = material(_tex(ctx, name, sprites.crop_columns(flat), "_wall"))
        h = sprites.WALL_M
        me = _mesh(oname, [(-.5, 0, 0), (.5, 0, 0), (.5, 0, h), (-.5, 0, h)], [(0, 1, 2, 3)],
                   [(0, 0), (1, 0), (1, 1), (0, 1)], [m])
    elif method == "box":
        faces, size = sprites.box(ctx.index.image(name))
        mats = [material(_tex(ctx, name, faces[k], "_" + k)) for k in ("top", "left", "right")]
        s, h = float(size["side_m"]) / 2, float(size["height_m"])
        v = [(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0), (-s, -s, h), (s, -s, h), (s, s, h), (-s, s, h)]
        f = [(4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        q = [(0, 0), (1, 0), (1, 1), (0, 1)]
        me = _mesh(oname, v, f, q * 5, mats, face_mat=[0, 1, 2, 1, 2])
    else:
        full = ctx.index.image(name)
        H, W = full.shape[:2]
        m = material(_tex(ctx, name, full, "_card"))
        w, h = W / PX_PER_M_H, H / PX_PER_M_V
        z0 = -(32.0 * W / 128.0) / PX_PER_M_V          # the tile centre sits half a diamond above the canvas bottom
        verts, faces, uvs = [], [], []
        turns = (45, -45) if name.startswith(("vegetation_", "e_")) else (0,)
        for i, a in enumerate(turns):
            c, s_ = math.cos(math.radians(a)), math.sin(math.radians(a))
            base = len(verts)
            for x, z in ((-w / 2, z0), (w / 2, z0), (w / 2, z0 + h), (-w / 2, z0 + h)):
                verts.append((x * c, x * s_, z))
            faces.append((base, base + 1, base + 2, base + 3))
            uvs += [(0, 0), (1, 0), (1, 1), (0, 1)]
        me = _mesh(oname, verts, faces, uvs, [m])
    ob = bpy.data.objects.new(oname, me)
    ob["pz_sprite"] = name
    return ob, method


# ---------------------------------------------------------------- vehicles

def vehicle_object(ctx, info, skin):
    """One joined object for a vehicle (body + wheels), origin on the ground at its centre."""
    tmp = bpy.data.collections.new("pzss_tmp")
    bpy.context.scene.collection.children.link(tmp)
    try:
        root = vehicles.build(info, skin, ctx.game_media, ctx.media_roots, tmp,
                              lambda p, clip=True: material(p, clip=clip))
        bpy.context.view_layer.update()
        meshes = [o for o in tmp.objects if o.type == 'MESH']
        bm = bmesh.new()
        mats, me = [], bpy.data.meshes.new(f"PZV_{info['name']}")
        for o in meshes:
            tmp_me = o.data.copy()
            tmp_me.transform(o.matrix_world)
            # one UV layer for all parts (body: its first = the skin's; wheels: their own) or the join mixes them up
            act = tmp_me.uv_layers.active_index if tmp_me.uv_layers else -1
            for i in reversed(range(len(tmp_me.uv_layers))):
                if i != act:
                    tmp_me.uv_layers.remove(tmp_me.uv_layers[i])
            if tmp_me.uv_layers:
                tmp_me.uv_layers[0].name = "UVMap"
            remap = []
            for m in tmp_me.materials:
                if m not in mats:
                    mats.append(m)
                remap.append(mats.index(m))
            for p in tmp_me.polygons:
                if remap:
                    p.material_index = remap[p.material_index]
            bm.from_mesh(tmp_me)
            bpy.data.meshes.remove(tmp_me)
        bm.to_mesh(me)
        bm.free()
        for m in mats:
            me.materials.append(m)
        ob = bpy.data.objects.new(f"PZV_{info['name']}" + (f"_{vehicles.skin_label(skin)}" if skin else ""), me)
        ob["pz_vehicle"] = info["name"]
        ob["pz_skin"] = skin or ""
    finally:
        for o in list(tmp.objects):
            data = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if data is not None and data.users == 0:
                bpy.data.meshes.remove(data)
        bpy.data.collections.remove(tmp)
    return ob
