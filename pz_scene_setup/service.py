"""Shared state for the asset tools: the library, the sprite index and the converter context (built on first use).

piece(key) is the one way pieces reach a scene: from the library if it has them, otherwise converted and added to the
library first (the library grows by itself).
"""
import os

import bpy

from . import convert, library, paths, resolve, sprites, vehicles, viewpoint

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


def add_to_library(key, catalog=None):
    """Convert one sprite or vehicle key and save it in the library (if it isn't there yet). Returns True if added."""
    L, C = lib(), ctx()
    if L.has(key):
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
        L.save(key, ob, cat, kind, prev)
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data.users == 0:
            bpy.data.meshes.remove(data)
    finally:
        bpy.data.collections.remove(tmp)
    return True


def piece(key, coll):
    """A new object for key in coll: from the library, converting and adding it first if needed."""
    add_to_library(key)
    return lib().load(key, coll)
