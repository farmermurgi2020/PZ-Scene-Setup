"""3D trees from the Workshop mod "Project Viewpoint: TREE in 3D" (3813172420), placed by the same rules the mod uses
in game (read from its Species class, mod 0.3.17):

- the trunk sprite gives species and growth stage: <prefix><size>_1_<n>, sizes "" (stages 0-3), JUMBO (4-5),
  JUMBOXL (6), JUMBOXXL (7); n < columns (4, 2, 1, 1)
- the foliage sprite the game attaches to the tree gives the season: same prefix, index i with i % columns = the
  stage's column; i // columns = 2 spring, 3 summer, 4 lateSummer, 5 autumn. No foliage: summer for evergreens, else bare
- the model is <family><variant>_<season>, variant = 0-2 and turn from a hash of the tile's x, y
Models are 1 unit tall (Z up); they are scaled to the height of the tree sprite, as the mod sizes them to its card.
"""
import math
import os

import bpy

WORKSHOP_ID = "3813172420"
CATALOG = [("e_redmaple", "maple", False), ("e_virginiapine", "pine", True), ("e_americanholly", "holly", True),
           ("e_canadianhemlock", "hemlock", True), ("e_riverbirch", "birch", False),
           ("e_cockspurhawthorn", "hawthorn", False), ("e_dogwood", "dogwood", False),
           ("e_carolinasilverbell", "silverbell", False), ("e_yellowwood", "yellowwood", False),
           ("e_easternredbud", "redbud", False), ("e_americanlinden", "linden", False)]
SIZES = [("_1_", 4, 0), ("JUMBO_1_", 2, 4), ("JUMBOXL_1_", 1, 6), ("JUMBOXXL_1_", 1, 7)]
SEASONS = {2: "spring", 3: "summer", 4: "lateSummer", 5: "autumn"}
_TREES = {}
_DIR = {}


def _table():
    if not _TREES:
        for base, family, ever in CATALOG:
            for size, columns, first in SIZES:
                prefix = base + size
                for i in range(columns):
                    _TREES[prefix + str(i)] = {"family": family, "prefix": prefix, "columns": columns,
                                               "stage": first + i, "evergreen": ever}
    return _TREES


def find_dir(workshop_dir):
    if workshop_dir not in _DIR:
        found = ""
        for dp, _, files in os.walk(os.path.join(workshop_dir or "", WORKSHOP_ID)):
            if "tree-models.properties" in files:
                found = dp
                break
        _DIR[workshop_dir] = found
    return _DIR[workshop_dir]


def identify(sprite):
    return _table().get(sprite)


def _column(t):
    s = t["stage"]
    return s if s < 4 else (s - 4 if s < 6 else 0)


def season(t, extras):
    """Season from the foliage overlay among extras (and the foliage sprites used), as the mod does."""
    for e in extras:
        if e.startswith(t["prefix"]):
            try:
                i = int(e[len(t["prefix"]):])
            except ValueError:
                continue
            if i % t["columns"] == _column(t) and i // t["columns"] in SEASONS:
                return SEASONS[i // t["columns"]], e
    return ("summer" if t["evergreen"] else "bare"), None


def _hash(x, y):
    m = 0xFFFFFFFF
    h = ((x * 521288629) ^ (y * 1597334677) ^ 1779033703) & m
    h = ((h ^ (h >> 16)) * 2146121005) & m
    h = ((h ^ (h >> 15)) * 2221713035) & m           # -2073254261 as an unsigned 32-bit number
    return h ^ (h >> 16)


def variant(x, y):
    return ((_hash(x, y) >> 16) & 32767) % 3


def rotation_deg(x, y):
    return (_hash(x, y) & 65535) * 0.005493164


def models(tree_dir):
    """model key ("medium.maple0_summer") -> obj path."""
    out = {}
    p = os.path.join(tree_dir, "tree-models.properties")
    for line in open(p, encoding="utf-8", errors="replace") if os.path.isfile(p) else []:
        k, _, v = line.strip().partition("=")
        if k.startswith("model."):
            out[k[6:]] = os.path.join(tree_dir, v.replace("/", os.sep))
    return out


def model_key(tree_dir, t, x, y, season_name):
    ms = models(tree_dir)
    name = f"{t['family']}{variant(x, y)}"
    for s in (season_name, "summer", "bare"):
        if f"medium.{name}_{s}" in ms:
            return f"medium.{name}_{s}"
    return None


def mesh(tree_dir, key):
    """Import a tree OBJ once (shared mesh), mirrored to Blender's frame like the Viewpoint models; leaves cut out."""
    name = "TREE_" + key
    me = bpy.data.meshes.get(name)
    if me:
        return me
    path = models(tree_dir)[key]
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=path, forward_axis="Y", up_axis="Z")
    new = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    ob = new[0]
    if len(new) > 1:
        with bpy.context.temp_override(active_object=ob, selected_editable_objects=new):
            bpy.ops.object.join()
    me = ob.data
    import mathutils
    me.transform(mathutils.Matrix.Scale(-1, 4, (0, 1, 0)))
    me.flip_normals()
    me.name = name
    for m in me.materials:
        if m and m.node_tree:
            bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            tex = next((n for n in m.node_tree.nodes if n.type == "TEX_IMAGE"), None)
            if bsdf and tex:
                m.node_tree.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
                m.surface_render_method = "DITHERED"
            m.use_backface_culling = False
    bpy.data.objects.remove(ob, do_unlink=True)
    for o in new[1:]:
        if o.name in bpy.data.objects:
            bpy.data.objects.remove(o, do_unlink=True)
    return me
