"""The shared PZ asset library: a folder registered in Blender as the asset library "PZ Assets".

Each piece is one mesh object saved as an asset in its own small .blend (textures packed inside), in a catalog.
index.json lists what's in it (key -> file, catalog, how it was built), so nothing is converted twice and the
library grows by itself: anything placed in a scene that isn't in it yet is added. A sprite that is the same piece as
one already saved (same shape and colour, only turned or raised) is stored as an alias: {"alias": key, "turn", "move"}.
"""
import json
import os
import uuid

import bpy

LIB_NAME = "PZ Assets"
FORMAT = 2              # 2: vehicles from binary FBX files at the right scale (older vehicle entries are rebuilt)
_NS = uuid.UUID("6d1f3c2e-5b8a-4c7e-9f00-5a5a5a5a0001")
CATALOGS = ["Fences & walls", "Military", "Street", "Furniture", "Vegetation", "Floors", "Vehicles", "Signs",
            "Buildings", "Industry", "Other", "My conversions"]
PREFIX_CATALOG = [("fencing_", "Fences & walls"), ("walls_", "Fences & walls"), ("location_military", "Military"),
                  ("street_", "Street"), ("trash_", "Street"), ("furniture_", "Furniture"), ("appliances_", "Furniture"),
                  ("vegetation_", "Vegetation"), ("e_", "Vegetation"), ("floors_", "Floors"), ("blends_", "Floors"),
                  ("signs_", "Signs"), ("fixtures_", "Buildings"), ("roofs_", "Buildings"), ("industry_", "Industry")]


def documents_dir():
    """The user's real Documents folder (may live under OneDrive)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def catalog_for(name):
    for prefix, cat in PREFIX_CATALOG:
        if name.startswith(prefix):
            return cat
    return "Other"


def catalog_id(cat):
    return str(uuid.uuid5(_NS, cat))


class Library:
    def __init__(self, root):
        self.root = root
        self.index_path = os.path.join(root, "index.json")
        os.makedirs(os.path.join(root, "assets"), exist_ok=True)
        os.makedirs(os.path.join(root, "cache"), exist_ok=True)
        self.index = json.load(open(self.index_path, encoding="utf-8")) if os.path.isfile(self.index_path) else {}
        self._write_catalogs()

    def _write_catalogs(self):
        path = os.path.join(self.root, "blender_assets.cats.txt")
        lines = ["# Asset catalogs for the PZ Assets library (written by PZ Scene Setup).", "VERSION 1", ""]
        lines += [f"{catalog_id(c)}:{c}:{c}" for c in CATALOGS]
        text = "\n".join(lines) + "\n"
        if not os.path.isfile(path) or open(path, encoding="utf-8").read() != text:
            open(path, "w", encoding="utf-8").write(text)

    def register(self):
        """Make the folder a Blender asset library named PZ Assets (once); drag-and-drop appends (editable pieces)."""
        libs = bpy.context.preferences.filepaths.asset_libraries
        norm = os.path.normcase(os.path.normpath(self.root))
        lib = next((l for l in libs if os.path.normcase(os.path.normpath(bpy.path.abspath(l.path))) == norm), None)
        if lib is None:
            lib = next((l for l in libs if l.name == LIB_NAME), None)
            if lib is None:
                bpy.ops.preferences.asset_library_add(directory=self.root)
                lib = libs[-1]
            lib.path = self.root
        lib.name = LIB_NAME
        for method in ('APPEND_REUSE', 'APPEND'):      # per-library choices in 5.2: LINK, APPEND, PACK
            try:
                lib.import_method = method
                break
            except (TypeError, ValueError):
                continue
        bpy.ops.wm.save_userpref()
        return lib

    def resolve(self, key):
        """(saved key, turn, move) for a key or an alias."""
        e = self.index.get(key) or {}
        if "alias" in e:
            return e["alias"], e.get("turn", 0.0), e.get("move", [0.0, 0.0, 0.0])
        return key, 0.0, [0.0, 0.0, 0.0]

    def has(self, key):
        e = self.index.get(self.resolve(key)[0])
        if not e or "file" not in e or not os.path.isfile(os.path.join(self.root, e["file"])):
            return False
        return not (e.get("kind") == "vehicle" and e.get("v", 1) < FORMAT)

    def file_of(self, key):
        return os.path.join(self.root, self.index[self.resolve(key)[0]]["file"])

    def saved(self):
        """Keys of the pieces saved as files (not aliases)."""
        return [k for k, e in self.index.items() if "file" in e]

    def add_alias(self, key, target, turn, move):
        self.index[key] = {"alias": target, "turn": turn, "move": move}
        self.write_index()

    def remove_file(self, key):
        e = self.index.get(key) or {}
        if "file" in e:
            p = os.path.join(self.root, e["file"])
            if os.path.isfile(p):
                os.remove(p)
            if os.path.isfile(p + "1"):
                os.remove(p + "1")

    def write_index(self):
        tmp = self.index_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.index, f, indent=1)
        os.replace(tmp, self.index_path)

    def save(self, key, obj, catalog, kind, preview_png=None, tags=(), shape=None):
        """Write obj (with its mesh, materials and packed images) as an asset .blend; obj stays in this file."""
        safe = "".join(ch if ch.isalnum() or ch in "_-." else "_" for ch in key)
        rel = os.path.join("assets", catalog.replace(" & ", "_").replace(" ", "_"), safe + ".blend")
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        obj.asset_mark()
        obj.asset_data.catalog_id = catalog_id(catalog)
        obj.asset_data.description = f"Project Zomboid: {key} ({kind})"
        for t in ("PZ", kind, *tags):
            if t and t not in obj.asset_data.tags:
                obj.asset_data.tags.new(t)
        if preview_png and os.path.isfile(preview_png):
            try:
                with bpy.context.temp_override(id=obj):
                    bpy.ops.ed.lib_id_load_custom_preview(filepath=preview_png)
            except Exception:
                pass
        images = {n.image for m in obj.data.materials if m and m.node_tree for n in m.node_tree.nodes
                  if n.type == 'TEX_IMAGE' and n.image}
        packed_here = []
        for im in images:
            if not im.packed_file:
                im.pack()
                packed_here.append(im)
        bpy.data.libraries.write(path, {obj}, fake_user=True, compress=True)
        for im in packed_here:                # keep this file light: point back at the original files
            try:
                im.unpack(method='USE_ORIGINAL')
            except Exception:
                pass
        obj.asset_clear()
        self.index[key] = {"file": rel, "catalog": catalog, "kind": kind, "v": FORMAT}
        if shape:
            self.index[key]["shape"] = shape
        self.write_index()
        return path

    def load(self, key, coll):
        """Append a library piece into the scene (reusing already-appended data); returns the new object."""
        path = self.file_of(key)
        with bpy.data.libraries.load(path, link=False, assets_only=True) as (src, dst):
            dst.objects = list(src.objects)
        ob = dst.objects[0]
        if ob.asset_data:
            ob.asset_clear()
        coll.objects.link(ob)
        return ob
