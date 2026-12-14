"""3D models for world sprites from the Workshop mod "6301 3D models for Viewpoint" (3810302175).

Its .properties files hold  bind.<sprite>=<model key>,<turn deg>,<dx>,<dy>,<dz>,<scale>  and  model.<key>=<obj path>.
OBJ files are in the PZ frame (x east, y SOUTH, z up, tile units, tile-centre origin) -> Blender y = -y.
"""
import math
import os

import bpy

WORKSHOP_ID = "3810302175"
_IDX = {}


def find_dir(workshop_dir):
    base = os.path.join(workshop_dir or "", WORKSHOP_ID)
    for dp, dn, _ in os.walk(base):
        if os.path.basename(dp) == "voxel-studio":
            return dp
    return ""


def index(vs_dir):
    """(binds, models) for a voxel-studio folder; cached."""
    if vs_dir not in _IDX:
        binds, models = {}, {}
        for fn in (os.listdir(vs_dir) if vs_dir and os.path.isdir(vs_dir) else []):
            if fn.endswith(".properties"):
                for line in open(os.path.join(vs_dir, fn), encoding="utf-8", errors="replace"):
                    k, _, v = line.strip().partition("=")
                    if k.startswith("bind."):
                        p = v.split(",")
                        try:
                            binds[k[5:]] = (p[0], *[float(t) for t in p[1:6]])
                        except (ValueError, IndexError):
                            pass
                    elif k.startswith("model."):
                        models[k[6:]] = v
        _IDX[vs_dir] = (binds, models)
    return _IDX[vs_dir]


def cutout(m):
    """Cut the material out by its texture's alpha (leaf cards on bushes); pieces saved before 0.4.1 lacked it."""
    if not (m and m.node_tree):
        return
    bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    tex = next((n for n in m.node_tree.nodes if n.type == "TEX_IMAGE"), None)
    if bsdf and tex and not bsdf.inputs["Alpha"].is_linked:
        m.node_tree.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
        m.surface_render_method = "DITHERED"


def has(vs_dir, sprite):
    return sprite in index(vs_dir)[0]


def mesh(vs_dir, key):
    """Import a model once; later uses share the mesh (mirrored to Blender's frame, normals kept outward)."""
    import mathutils
    name = "VS_" + key[:40]
    me = bpy.data.meshes.get(name)
    if me:
        return me
    path = os.path.join(vs_dir, index(vs_dir)[1][key].replace("/", os.sep))
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=path, forward_axis="Y", up_axis="Z")
    new = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    ob = new[0]
    if len(new) > 1:
        with bpy.context.temp_override(active_object=ob, selected_editable_objects=new):
            bpy.ops.object.join()
    me = ob.data
    me.transform(mathutils.Matrix.Scale(-1, 4, (0, 1, 0)))
    me.flip_normals()
    me.name = name
    folder = os.path.dirname(path)
    for i, m in enumerate(me.materials):
        if m and m.node_tree:
            m.name = "VSM_%s_%d" % (key[:36], i)
            for n in m.node_tree.nodes:
                if n.type == "TEX_IMAGE":
                    # every model's texture has the same file name, so the importer can hand back another model's
                    # image: load it from this model's own folder by full path
                    fn = os.path.basename(bpy.path.abspath(n.image.filepath)) if n.image else ""
                    own = os.path.join(folder, fn)
                    if fn and os.path.isfile(own):
                        im = bpy.data.images.load(own, check_existing=False)
                        im.name = "VS_" + key[:40]
                        n.image = im
                    n.interpolation = "Closest"      # voxel art: keep the pixels crisp
            cutout(m)
            m.use_backface_culling = False
    bpy.data.objects.remove(ob, do_unlink=True)
    for o in new[1:]:
        if o.name in bpy.data.objects:
            bpy.data.objects.remove(o, do_unlink=True)
    return me


def prop(vs_dir, name, sprite, coll):
    """The sprite's 3D model with the bind's own turn/offset/scale (as the game places it), under an empty `name`
    at the tile centre (0, 0, 0)."""
    key, turn, dx, dy, dz, sc = index(vs_dir)[0][sprite]
    inner = bpy.data.objects.new(name + "_model", mesh(vs_dir, key))
    inner.location = (dx, -dy, dz)
    inner.rotation_euler = (0, 0, math.radians(-turn))
    inner.scale = (sc, sc, sc)
    root = bpy.data.objects.new(name, None)
    root.empty_display_size = 0.5
    coll.objects.link(root)
    coll.objects.link(inner)
    inner.parent = root
    return root
