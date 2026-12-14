"""Shared state for the asset tools: the library, the sprite index and the converter context (built on first use).

piece(key) is the one way pieces reach a scene: from the library if it has them, otherwise converted and added to the
library first (the library grows by itself).
"""
import json
import os
import re

import bpy
from mathutils import Matrix

from . import convert, library, paths, resolve, shapes, sprites, vehicles, viewpoint

_S = {}


def _prefs():
    return bpy.context.preferences.addons[__package__].preferences


def game_dir():
    return bpy.path.abspath(_prefs().game_dir) or paths.detect_game_dir()


def workshop_dir():
    return bpy.path.abspath(_prefs().workshop_dir) or paths.detect_workshop_dir()


def library_dir():
    return bpy.path.abspath(_prefs().library_dir) or os.path.join(library.documents_dir(), "PZ Scene Setup", "library")


def mod_media_roots():
    """Every subscribed Workshop mod's media folders (for mod tile packs and vehicles)."""
    roots = []
    wd = workshop_dir()
    for item in sorted(os.listdir(wd)) if wd and os.path.isdir(wd) else []:
        mods = os.path.join(wd, item, "mods")
        for m in sorted(os.listdir(mods)) if os.path.isdir(mods) else []:
            roots += resolve.mod_media_roots(os.path.join(mods, m))
    return roots


def reset():
    _S.clear()


def lib():
    if "lib" not in _S:
        _S["lib"] = library.Library(library_dir())
        _S["lib"].register()
    return _S["lib"]


def ctx(log=print):
    if "ctx" not in _S:
        gd = game_dir()
        roots = mod_media_roots()
        idx = sprites.SpriteIndex(sprites.pack_files(gd, roots), os.path.join(lib().root, "cache", "sprite_index.json"), log)
        _S["ctx"] = convert.Context(idx, viewpoint.find_dir(workshop_dir()), os.path.join(gd, "media"),
                                    [os.path.join(gd, "media")] + roots, os.path.join(lib().root, "cache", "textures"))
    return _S["ctx"]


def vehicle_list():
    if "veh" not in _S:
        _S["veh"] = vehicles.scan(ctx().media_roots)
    return _S["veh"]


def vehicle_key(name, skin):
    return f"vehicle:{name}:{skin or ''}"


def _shape_cache():
    if "shapes" not in _S:
        p = os.path.join(lib().root, "cache", "shapes.json")
        try:
            _S["shapes"] = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            _S["shapes"] = {}
    return _S["shapes"]


def save_shape_cache():
    if "shapes" in _S:
        p = os.path.join(lib().root, "cache", "shapes.json")
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(_S["shapes"], f)
        os.replace(p + ".tmp", p)


def shape_of(sprite):
    """shapes.info for a sprite with a Viewpoint 3D model, else None."""
    C = ctx()
    if not C.vs_dir or not viewpoint.has(C.vs_dir, sprite):
        return None
    try:
        return shapes.info(C.vs_dir, sprite, _shape_cache())
    except (OSError, ValueError, KeyError):
        return None


def same_piece(sprite):
    """The saved library key that is the same piece as sprite (other than sprite itself), or None."""
    me = shape_of(sprite)
    if not me:
        return None
    L = lib()
    for k in L.saved():
        if k != sprite and not k.startswith("vehicle:"):
            other = shape_of(k)
            if other and shapes.same(other, me) and L.has(k):
                return k
    return None


def _num(name):
    m = re.search(r"(\d+)$", name)
    return int(m.group(1)) if m else 0


def add_to_library(key, catalog=None):
    """Convert one sprite or vehicle key and save it in the library, unless it (or the same piece, then it becomes an
    alias) is there already. Returns True if a new piece was saved."""
    L, C = lib(), ctx()
    if L.has(key):
        return False
    twin = None if key.startswith("vehicle:") else same_piece(key)
    if twin:
        turn, move = shapes.relative(shape_of(twin), shape_of(key))
        L.add_alias(key, twin, turn, move)
        save_shape_cache()
        return False
    tmp = bpy.data.collections.new("pzss_convert")
    try:
        if key.startswith("vehicle:"):
            _, name, skin = key.split(":", 2)
            ob = convert.vehicle_object(C, vehicle_list()[name], skin or None)
            kind, cat, prev = "vehicle", catalog or "Vehicles", None
        else:
            ob, method = convert.sprite_object(C, key)
            kind, cat, prev = convert.KINDS[method], catalog or library.catalog_for(key), convert.preview_png(C, key)
        tmp.objects.link(ob)
        L.save(key, ob, cat, kind, prev, shape=shape_of(key) and shape_of(key)[0])
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data.users == 0:
            bpy.data.meshes.remove(data)
    finally:
        bpy.data.collections.remove(tmp)
    save_shape_cache()
    return True


def piece(key, coll, exact=False):
    """A new object for key in coll: from the library, converting and adding it first if needed. exact: turned and
    moved as the game places this sprite on its tile (for aliases of a shared piece)."""
    add_to_library(key)
    L = lib()
    ob = L.load(key, coll)
    if ob.type == 'MESH' and not key.startswith("vehicle:"):
        for m in ob.data.materials:
            viewpoint.cutout(m)
    if exact:
        _, turn, move = L.resolve(key)
        ob.matrix_world = Matrix.Translation(move) @ Matrix.Rotation(turn, 4, 'Z')
    ob["pz_sprite"] = key
    return ob


def merge_duplicates(log=print):
    """Turn library pieces that are the same piece (shape and colour) into aliases of one, keeping the lowest one (on
    the ground) of each group, and delete the merged files. Returns (groups, merged)."""
    L = lib()
    keys = [k for k in L.saved() if not k.startswith("vehicle:") and shape_of(k)]
    groups = []
    for k in sorted(keys, key=lambda k: (round(shape_of(k)[4], 2), _num(k), k)):
        for g in groups:
            if shapes.same(shape_of(g[0]), shape_of(k)):
                g.append(k)
                break
        else:
            groups.append([k])
    merged = 0
    for g in groups:
        keep = g[0]
        for k in g[1:]:
            turn, move = shapes.relative(shape_of(keep), shape_of(k))
            L.remove_file(k)
            L.add_alias(k, keep, turn, move)
            merged += 1
        if len(g) > 1:
            log(f"{keep}: merged {', '.join(g[1:])}")
    save_shape_cache()
    return sum(1 for g in groups if len(g) > 1), merged
