"""Build one PZ character in the open Blender from <user>.resolved.json (resolve.py output).

Creates collection "CH_<user>": armature "<user>_Rig" + body + clothing + hair, all bound to the rig.
- Body texture = skin with texture-only items (underwear, socks, gloves, face/muscle overlays) layered on top, tinted.
- Skinned meshes (.x / .fbx / .glb) are re-bound to the body rig by vertex-group (bone) names.
- .fbx meshes stored 100x small are scaled up; static items are attached to their m_AttachBone.
"""
import json
import os

import bpy
from mathutils import Matrix


def has_x_importer():
    try:
        bpy.ops.import_scene.directx_x.get_rna_type()
        return True
    except (KeyError, AttributeError):
        return False


def _import(path):
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".x":
        if not has_x_importer():
            raise RuntimeError("the DirectX (.x) importer is missing: install 'DirectX X Format' from Get Extensions")
        bpy.ops.import_scene.directx_x(filepath=path, set_frame_range=False)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        bpy.ops.import_scene.gltf(filepath=path)
    return [o for o in bpy.data.objects if o not in before]


def _hex(h):
    h = (h or "#ffffff").lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)) + (1.0,)


def _lin(h):
    """Saved colours are sRGB; Blender's colour sockets take linear values (2026-12-05: raw values showed ~2x too light)."""
    def f(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b, a = _hex(h)
    return (f(r), f(g), f(b), a)


def _image(path):
    """Load by file path under a 'pz_' name: the .x importer re-points existing images that share its material's
    texture name (e.g. F_Hair_White.png) at files that don't exist, which turned every hair pink (2026-12-05)."""
    if not path or not os.path.isfile(path):
        return None
    for img in bpy.data.images:
        if img.name.startswith("pz_") and os.path.normcase(bpy.path.abspath(img.filepath)) == os.path.normcase(path):
            return img
    img = bpy.data.images.load(path, check_existing=False)
    img.name = "pz_" + os.path.basename(path)
    return img


def _stamp_decal(tex, tint, decal):
    """Game order: clothing texture x tint, then the decal blitted on top (rect in 256x256 space, scaled to the texture).
    Returns a new packed image, or None if it can't be made."""
    import numpy as np
    base, dimg = _image(tex), _image(decal and decal.get("texture"))
    if not base or not dimg:
        return None
    w, h = base.size
    px = np.array(base.pixels[:], dtype=np.float32).reshape(h, w, 4)
    if tint:
        px[..., :3] *= np.array(_hex(tint)[:3], dtype=np.float32)
    dw, dh = dimg.size
    dp = np.array(dimg.pixels[:], dtype=np.float32).reshape(dh, dw, 4)
    x, y, rw, rh = (int(round(v * w / 256.0)) for v in decal["rect256"])
    if rw <= 0 or rh <= 0:
        return None
    ys = (np.arange(rh) * dh // rh).clip(0, dh - 1); xs = (np.arange(rw) * dw // rw).clip(0, dw - 1)
    patch = dp[::-1][ys][:, xs][::-1]                   # resize (nearest) in top-down order, back to Blender's bottom-up
    y0 = h - (y + rh)                                   # PNG rows count from the top, Blender's from the bottom
    region = px[max(y0, 0):y0 + rh, x:x + rw]
    patch = patch[:region.shape[0], :region.shape[1]]
    a = patch[..., 3:4]
    region[..., :3] = region[..., :3] * (1 - a) + patch[..., :3] * a
    out = bpy.data.images.new(base.name + "_decal", w, h, alpha=True)
    out.pixels.foreach_set(px.ravel()); out.pack()
    return out


def _material(name, tex, tint=None, alpha=True, decal=None):
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.9
    img = _image(tex)
    stamped = _stamp_decal(tex, tint, decal) if decal else None
    if stamped:
        img, tint = stamped, None                       # tint already baked in with the decal
    if img:
        t = nt.nodes.new("ShaderNodeTexImage"); t.image = img
        col = t.outputs["Color"]
        if tint:
            mul = nt.nodes.new("ShaderNodeMix"); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'
            mul.inputs["Factor"].default_value = 1.0
            nt.links.new(col, mul.inputs[6]); mul.inputs[7].default_value = _lin(tint)
            col = mul.outputs[2]
        nt.links.new(col, bsdf.inputs["Base Color"])
        if alpha:
            cut = nt.nodes.new("ShaderNodeMath"); cut.operation = 'GREATER_THAN'; cut.inputs[1].default_value = 0.5
            nt.links.new(t.outputs["Alpha"], cut.inputs[0]); nt.links.new(cut.outputs[0], bsdf.inputs["Alpha"])
    else:
        bsdf.inputs["Base Color"].default_value = _lin(tint or "#ff00ff")   # magenta = texture missing
    return m


def _body_material(name, skin, overlays, masks=()):
    """Skin, then each texture-only clothing layer painted over it by its own alpha (game order).
    Body areas covered by clothing masks are cut away, as the game does, so skin can't poke through."""
    m = bpy.data.materials.new(name)
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]; bsdf.inputs["Roughness"].default_value = 0.9
    base = nt.nodes.new("ShaderNodeTexImage"); base.image = _image(skin)
    col = base.outputs["Color"]
    for tex, tint in overlays:
        img = _image(tex)
        if not img:
            continue
        t = nt.nodes.new("ShaderNodeTexImage"); t.image = img
        layer = t.outputs["Color"]
        if tint:
            mul = nt.nodes.new("ShaderNodeMix"); mul.data_type = 'RGBA'; mul.blend_type = 'MULTIPLY'
            mul.inputs["Factor"].default_value = 1.0
            nt.links.new(layer, mul.inputs[6]); mul.inputs[7].default_value = _lin(tint)
            layer = mul.outputs[2]
        mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'
        nt.links.new(t.outputs["Alpha"], mix.inputs["Factor"])
        nt.links.new(col, mix.inputs[6]); nt.links.new(layer, mix.inputs[7])
        col = mix.outputs[2]
    nt.links.new(col, bsdf.inputs["Base Color"])
    covered = None
    for path in dict.fromkeys(masks):
        img = _image(path)
        if not img:
            continue
        t = nt.nodes.new("ShaderNodeTexImage"); t.image = img
        if covered is None:
            covered = t.outputs["Alpha"]
        else:
            mx = nt.nodes.new("ShaderNodeMath"); mx.operation = 'MAXIMUM'
            nt.links.new(covered, mx.inputs[0]); nt.links.new(t.outputs["Alpha"], mx.inputs[1]); covered = mx.outputs[0]
    if covered is not None:
        keep = nt.nodes.new("ShaderNodeMath"); keep.operation = 'LESS_THAN'; keep.inputs[1].default_value = 0.5
        nt.links.new(covered, keep.inputs[0]); nt.links.new(keep.outputs[0], bsdf.inputs["Alpha"])
    return m


def _toolkit_bodies():
    """The PZ Blender Toolkit's base-body .blend, if that add-on is installed (it holds the exact VTX-Dress group)."""
    import addon_utils
    for m in addon_utils.modules():
        if m.__name__.split(".")[-1] == "PZ_BlenderToolkit":
            p = os.path.join(os.path.dirname(m.__file__), "Assets", "Blend", "CH-PZ_HumanRig_BaseModels.blend")
            if os.path.exists(p):
                return p
    return ""


def _hide_dress_toolkit(body, female):
    """Proven path (FMG-RNGesus hide_dress.py): copy the PZ Blender Toolkit's VTX-Dress group by vertex index."""
    bodies = _toolkit_bodies()
    if not bodies:
        return False
    source = "FemaleBody_BASE" if female else "MaleBody_BASE"
    with bpy.data.libraries.load(bodies, link=False) as (src, dst):
        dst.objects = [source]
    tk = dst.objects[0]
    try:
        if len(tk.data.vertices) != len(body.data.vertices):
            return False
        gi = tk.vertex_groups["VTX-Dress"].index
        ids = [v.index for v in tk.data.vertices if any(g.group == gi and g.weight > 0.5 for g in v.groups)]
    finally:
        me = tk.data
        bpy.data.objects.remove(tk)
        if me.users == 0:
            bpy.data.meshes.remove(me)
    vg = body.vertex_groups.new(name="VTX-Dress"); vg.add(ids, 1.0, 'REPLACE')
    md = body.modifiers.new("Hide Dress", 'MASK'); md.vertex_group = vg.name; md.invert_vertex_group = True
    return True


def _hide_dress(body):
    """The base body carries 'dress' faces between the legs; hide vertices driven by the Dress bones."""
    idx = {g.index for g in body.vertex_groups if "Dress" in g.name}
    if not idx:
        return
    vg = body.vertex_groups.new(name="VTX-Dress")
    vg.add([v.index for v in body.data.vertices if any(g.group in idx and g.weight > 0.5 for g in v.groups)], 1.0, 'REPLACE')
    md = body.modifiers.new("Hide Dress", 'MASK'); md.vertex_group = vg.name; md.invert_vertex_group = True


STATIC_FIX = Matrix.Rotation(-1.5707963, 4, 'X')   # static .x items: mesh axes vs the imported bone axes


def _bake_to_world(o, fmt=".x"):
    """Drop parent + armature modifier, apply the object's world transform into the mesh data.
    .fbx pieces import front-to-back mirrored relative to the .x body (verified 2026-12-05: left side matches,
    depth reversed; .glb hair the same), so they are mirrored in Y to match. 100x-small exports are scaled up."""
    mw = o.matrix_world.copy()
    cm_export = o.parent is not None and abs(o.parent.scale.x - 0.01) < 1e-4
    for md in [md for md in o.modifiers if md.type == 'ARMATURE']:
        o.modifiers.remove(md)
    o.parent = None
    o.data.transform(mw)
    o.matrix_world = Matrix.Identity(4)
    if fmt in (".fbx", ".glb", ".gltf"):
        zs = [v.co.z for v in o.data.vertices]
        if cm_export or (zs and max(zs) - min(zs) < 0.03):   # stored in cm: comes out 100x small
            o.data.transform(Matrix.Scale(100.0, 4))
    if fmt in (".fbx", ".glb", ".gltf"):         # front = +Y; checked in the side view (ponytail, pants, shoes)
        o.data.transform(Matrix.Scale(-1.0, 4, (0.0, 1.0, 0.0)))
        o.data.flip_normals()


def _bind(o, rig, coll):
    for c in o.users_collection:
        c.objects.unlink(o)
    coll.objects.link(o)
    o.parent = rig
    md = o.modifiers.new("Armature", 'ARMATURE'); md.object = rig


def _cleanup(objs, keep):
    for o in objs:
        if o not in keep and o.name in bpy.data.objects:
            bpy.data.objects.remove(o, do_unlink=True)


BEARD_FORWARD = 0.0061     # game units; the owner's own fix on the Long beard (2026-12-13): beards cut into the face


def build(resolved_path, offset=(0.0, 0.0, 0.0), scale=1.0, name=None, beard_forward=BEARD_FORWARD):
    """name: object/collection name to use instead of the character key (a second copy: "Mell_2").
    beard_forward: the beard is moved this far forward (game units, before scale) so it sits on the face, not in it."""
    R = json.load(open(resolved_path, encoding="utf-8"))
    user = name or R["username"]
    colls_before = set(bpy.data.collections)      # only collections the importers add get cleaned up below
    coll = bpy.data.collections.new("CH_" + user)
    bpy.context.scene.collection.children.link(coll)
    report = {"user": user, "parts": [], "skipped": []}

    objs = _import(R["body"]["model"])
    rig = next(o for o in objs if o.type == 'ARMATURE'); rig.name = user + "_Rig"
    body = next(o for o in objs if o.type == 'MESH'); body.name = user + "_Body"
    if rig.animation_data:
        rig.animation_data.action = None
    for pb in rig.pose.bones:                     # the import leaves the clip's last pose on the bones
        pb.location = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0); pb.scale = (1, 1, 1)
    bpy.context.view_layer.update()
    if not _hide_dress_toolkit(body, R["female"]):
        _hide_dress(body)
    for o in (rig, body):
        for c in o.users_collection:
            c.objects.unlink(o)
        coll.objects.link(o)
    _cleanup(objs, {rig, body})

    overlays = []
    for p in R["parts"]:
        label = p["clothingItem"]
        if not p.get("model"):
            if p.get("texture"):
                overlays.append((p["texture"], p.get("tint")))
                report["parts"].append(label + " (painted on body)")
            else:
                report["skipped"].append(label + " (no model or texture)")
            continue
        new = _import(p["model"])
        fmt = os.path.splitext(p["model"])[1].lower()
        meshes = [o for o in new if o.type == 'MESH' and len(o.data.vertices) > 0]
        if p.get("static") and p.get("attachBone") and rig.data.bones.get(p["attachBone"]):
            bone = rig.data.bones[p["attachBone"]]
            for o in meshes:
                _bake_to_world(o, fmt)
                for c in o.users_collection:
                    c.objects.unlink(o)
                coll.objects.link(o)
                o.parent = rig; o.parent_type = 'BONE'; o.parent_bone = bone.name
                o.matrix_world = rig.matrix_world @ bone.matrix_local @ STATIC_FIX
                o.name = f"{user}_{label}"
                o.data.materials.clear(); o.data.materials.append(_material(o.name, p.get("texture"), p.get("tint")))
        else:
            meshes = [o for o in meshes if len(o.vertex_groups) > 0] or meshes
            for o in meshes:
                _bake_to_world(o, fmt)
                _bind(o, rig, coll)
                if not any(k in p["location"].lower() for k in ("dress", "skirt", "robe", "gown")):
                    _hide_dress(o)              # pants etc. carry the same dress faces as the body
                o.name = f"{user}_{label}"
                o.data.materials.clear()
                o.data.materials.append(_material(o.name, p.get("texture"), p.get("tint"), decal=p.get("decalInfo")))
        _cleanup(new, set(meshes))
        report["parts"].append(label + f" ({len(meshes)} mesh)")

    body.data.materials.clear()
    masks = [f for p in R["parts"] if p.get("model") for f in p.get("maskFiles", [])]
    body.data.materials.append(_body_material(user + "_Skin", R["body"]["texture"], overlays, masks))

    for key in ("hair", "beard"):
        h = R.get(key)
        if not h or not h.get("model"):
            continue
        new = _import(h["model"])
        meshes = [o for o in new if o.type == 'MESH' and len(o.vertex_groups) > 0]
        for o in meshes:
            _bake_to_world(o, os.path.splitext(h["model"])[1].lower())
            _bind(o, rig, coll)
            o.name = f"{user}_{key}"
            if key == "beard":
                o.location.y += beard_forward       # rig space: +Y = the character's front
            o.data.materials.clear(); o.data.materials.append(_material(o.name, h.get("texture"), h.get("color")))
        _cleanup(new, set(meshes))
        report["parts"].append(f"{key} {h.get('shownUnderHat') or h['style']}")

    for c in list(bpy.data.collections):          # importers leave empty collections behind (never touch the user's)
        if c not in colls_before and not c.objects and not c.children and c is not coll:
            bpy.data.collections.remove(c)
    rig.location = offset
    # the .x import is mirrored (scale.x negative; display only, pipeline rule). scale: game model units -> set metres
    # (a character is 0.97 units tall; 1.8 makes ~1.75 m on a set where 1 tile = 1 m)
    rig.scale = (-scale, scale, scale)
    report["rig"], report["collection"] = rig.name, coll.name
    return report
