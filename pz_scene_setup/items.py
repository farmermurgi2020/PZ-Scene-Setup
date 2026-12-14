"""Items lying in the world (ground items of an area export) as their 3D models.

The game's chain: item script (WorldStaticModel, else StaticModel; ClothingItem for clothes) -> model script (mesh,
texture, scale) -> media/models_X/<mesh>.fbx|.x and media/textures/<texture>.png. A model without a texture of its own
(bags, clothes on the ground) takes the clothing item's texture variant (textureChoices / m_BaseTextures).
Size: mesh units x the script's scale x ITEM_M (measured 2026-12-13: a pillow comes out 0.55 m, a school bag 0.40 m).
"""
import math
import os
import re
import xml.etree.ElementTree as ET

import bpy
from mathutils import Matrix

from . import builder, vehicles

ITEM_M = 0.0415
_cache = {}


def _scan(media_roots):
    """(items, models): item name -> {field: value}; model name -> ({field: value}, media root). Later roots win."""
    key = tuple(media_roots)
    if key in _cache:
        return _cache[key]
    items, models = {}, {}
    block = re.compile(r"^\s*(item|model)\s+([\w.\-]+)\s*\{(.*?)^\s*\}", re.S | re.M)
    field = re.compile(r"^\s*(\w+)\s*=\s*([^,\n]*)", re.M)
    for media in media_roots:
        for dp, _, files in os.walk(os.path.join(media, "scripts")):
            for f in files:
                if not f.endswith(".txt"):
                    continue
                try:
                    text = open(os.path.join(dp, f), encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
                for kind, name, body in block.findall(text):
                    fields = {k: v.strip() for k, v in field.findall(body)}
                    if kind == "item":
                        items[name] = fields
                    else:
                        models[name] = (fields, media)
    _cache[key] = (items, models)
    return items, models


def _clothing_texture(media_roots, clothing, choice):
    for media in list(media_roots)[::-1]:
        p = os.path.join(media, "clothing", "clothingItems", clothing + ".xml")
        if not os.path.isfile(p):
            continue
        try:
            root = ET.parse(p).getroot()
        except ET.ParseError:
            return None
        texs = [e.text.strip() for tag in ("textureChoices", "m_BaseTextures") for e in root.findall(tag)
                if e.text and e.text.strip()]
        if not texs:
            return None
        t = texs[choice] if 0 <= choice < len(texs) else texs[0]
        return vehicles.texture_path(media_roots, t.replace("\\", "/"))
    return None


def resolve(full_type, tex_choice, media_roots):
    """{mesh, texture, scale, model} for an item type like 'Base.Pillow', or a reason string when it can't be built."""
    items, models = _scan(media_roots)
    name = full_type.split(".")[-1]
    it = items.get(name)
    if it is None:
        return "item script not found"
    mname = it.get("WorldStaticModel") or it.get("StaticModel")
    if not mname:
        return "item has no 3D model"
    m = models.get(mname)
    if not m:
        return "model script not found"
    fields, own = m
    mesh = fields.get("mesh", "")
    path = vehicles._find_file(own, mesh, media_roots) if mesh else None
    if not path:
        return "mesh file not found"
    tex = fields.get("texture")
    texture = vehicles.texture_path(media_roots, tex) if tex else None
    if not texture and it.get("ClothingItem"):
        texture = _clothing_texture(media_roots, it["ClothingItem"], tex_choice)
    if not texture:
        texture = vehicles.texture_path(media_roots, mesh)
    return {"mesh": path, "texture": texture, "scale": vehicles._f(fields.get("scale") or 1.0, 1.0), "model": mname}


def mesh(info, material):
    """One mesh for the item, metres, resting on z = 0, front as the game's model (PZ frame mirrored to Blender)."""
    tmp = bpy.data.collections.new("pzss_item_tmp")
    try:
        ext = os.path.splitext(info["mesh"])[1].lower()
        if ext == ".fbx":
            obs = vehicles.load_fbx_ascii(info["mesh"], "PZI_" + info["model"], tmp)
        else:
            obs = [o for o in builder._import(info["mesh"]) if o.type == "MESH"]
            for o in obs:
                builder._bake_to_world(o, ext)
        obs = [o for o in obs if o.type == "MESH"]
        if not obs:
            raise RuntimeError("no mesh in the file")
        me = obs[0].data.copy()
        if len(obs) > 1:                                   # join extra parts into one mesh
            import bmesh
            bm = bmesh.new()
            for o in obs:
                bm.from_mesh(o.data)
            bm.to_mesh(me)
            bm.free()
        for o in list(tmp.objects) + [o for o in bpy.data.objects if not o.users_collection and o.name.startswith("PZI_")]:
            bpy.data.objects.remove(o, do_unlink=True)
    finally:
        bpy.data.collections.remove(tmp)
    k = info["scale"] * ITEM_M
    me.transform(Matrix.Scale(k, 4))
    if ext == ".fbx":
        me.transform(Matrix.Scale(-1.0, 4, (0.0, 1.0, 0.0)))
        me.flip_normals()
    zmin = min((v.co.z for v in me.vertices), default=0.0)
    me.transform(Matrix.Translation((0, 0, -zmin)))
    me.materials.clear()
    if info["texture"]:
        me.materials.append(material(info["texture"]))
    me.name = "PZI_" + info["model"]
    return me


def turn(rot_deg):
    """The game's world turn about the vertical (PZ y points south, so the sign flips in Blender)."""
    return Matrix.Rotation(-math.radians(rot_deg), 4, 'Z')
