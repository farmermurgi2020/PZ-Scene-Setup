"""Project Zomboid vehicles: read the vehicle scripts (with templates), build the 3D model with its wheels and a skin.

Chain: vehicle X { model { file = M } skin { texture = T } wheel ... { offset, radius, width } }  (fields missing
from the vehicle come from `template! = Y` / `template = Y`, i.e. `template vehicle Y { ... }`)
 -> model M { mesh = vehicles/F, scale = 0.008 } -> media/models_X/vehicles/F.fbx (ASCII FBX: read here, Blender
refuses it). Wheels: the game's wheel mesh (media/models/Vehicles_Wheel.txt) at each wheel offset.
Proven on the checkpoint's camo pickup (2026-12-06): mesh units x 0.008 = vehicle units; wheel offset x = side,
y = up, z = front; the whole vehicle is sized by its extents so a pickup is 5.3 m long (owner-approved look).
"""
import os
import re

import bpy
from mathutils import Matrix

M_PER_UNIT = 5.3 / 2.1868          # pickup: extents z 2.1868 vehicle units = 5.3 m on our 1 tile = 1 m sets
MESH_UNIT = 0.008
WHEEL_R, WHEEL_W = 0.15, 0.2        # the wheel mesh's own radius/width in vehicle units (pickup values)


# ---------------------------------------------------------------- scripts

def _parse(text):
    """Script text -> list of (header, block); block = {"fields": [(k, v)], "children": [(header, block)]}."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    root = {"fields": [], "children": []}
    stack, pending = [root], None
    for tok in re.findall(r"\{|\}|[^{}\n]+", text):
        tok = tok.strip().rstrip(",").strip()
        if not tok:
            continue
        if tok == "{":
            blk = {"fields": [], "children": []}
            stack[-1]["children"].append((pending or "", blk))
            stack.append(blk)
            pending = None
        elif tok == "}":
            if len(stack) > 1:
                stack.pop()
            pending = None
        elif "=" in tok:
            k, _, v = tok.partition("=")
            stack[-1]["fields"].append((k.strip(), v.strip()))
        else:
            pending = tok
    return root


def _get(blk, key):
    return next((v for k, v in blk["fields"] if k == key), None)


def _child(blk, header):
    return next((b for h, b in blk["children"] if h == header), None)


def scan(media_roots):
    """name -> vehicle info, from every scripts folder (game first, then mods; later definitions win)."""
    vehicles, templates, models = {}, {}, {}
    for media in media_roots:
        sd = os.path.join(media, "scripts")
        for dp, _, files in os.walk(sd):
            for f in files:
                if not f.endswith(".txt"):
                    continue
                try:
                    text = open(os.path.join(dp, f), encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                if "vehicle" not in text and "model" not in text:
                    continue
                for _, module in _parse(text)["children"]:
                    for h, b in module["children"]:
                        parts = h.split()
                        if len(parts) == 2 and parts[0] == "vehicle":
                            vehicles[parts[1]] = (b, media)
                        elif len(parts) == 3 and parts[:2] == ["template", "vehicle"]:
                            templates[parts[2]] = b
                        elif len(parts) == 2 and parts[0] == "model":
                            models[parts[1]] = (b, media)
    out = {}
    for name, (b, media) in vehicles.items():
        chain = [b]
        for k, v in b["fields"]:
            if k in ("template!", "template") and v in templates:
                chain.append(templates[v])
        info = {"name": name, "skins": [], "wheels": []}
        for blk in chain:
            mdl = _child(blk, "model")
            if mdl and "model" not in info and _get(mdl, "file"):
                info["model"] = _get(mdl, "file")
            if "extents" not in info and _get(blk, "extents"):
                info["extents"] = _fs(_get(blk, "extents"))
            if not info["skins"] or blk is b:           # the vehicle's own skins; else the first template's
                for h, sb in blk["children"]:
                    t = _get(sb, "texture") if h == "skin" else None
                    if t and t not in info["skins"]:
                        info["skins"].append(t)
            if not info["wheels"]:
                for h, wb in blk["children"]:
                    if h.startswith("wheel ") and _get(wb, "offset"):
                        info["wheels"].append({"name": h[6:], "offset": _fs(_get(wb, "offset")),
                                               "radius": _f(_get(wb, "radius") or WHEEL_R, WHEEL_R),
                                               "width": _f(_get(wb, "width") or WHEEL_W, WHEEL_W)})
        m = models.get(info.get("model", ""))
        if m:
            mesh = _get(m[0], "mesh") or ""
            info["mesh"] = _find_file(m[1], mesh, media_roots)
            info["mesh_scale"] = _f(_get(m[0], "scale") or MESH_UNIT, MESH_UNIT)
        if info.get("mesh") and info.get("extents"):
            out[name] = info
    return out


def _f(text, default=0.0):
    """A script number; mod scripts sometimes write Java-style 0.35f."""
    try:
        return float(str(text).strip().rstrip("fFdD"))
    except (TypeError, ValueError):
        return default


def _fs(text):
    return [_f(t) for t in str(text).replace(",", " ").split()]


def _find_file(own_media, mesh, media_roots):
    for media in [own_media] + list(media_roots)[::-1]:
        for ext in (".fbx", ".FBX", ".x", ".glb"):
            p = os.path.join(media, "models_X", *mesh.split("/")) + ext
            if os.path.isfile(p):
                return p
    return None


def texture_path(media_roots, tex):
    """'Vehicles/vehicle_x' -> media/textures/Vehicles/vehicle_x.png (mods first)."""
    for media in list(media_roots)[::-1]:
        p = os.path.join(media, "textures", *tex.split("/")) + ".png"
        if os.path.isfile(p):
            return p
    return None


# ---------------------------------------------------------------- meshes

def _fbx_arrays(block, key):
    out = []
    for m in re.finditer(r"\b%s: \*\d+ \{\s*a: ([^}]*)\}" % key, block):
        out.append([float(t) for t in m.group(1).replace("\n", "").split(",") if t.strip()])
    return out


def load_fbx_ascii(path, name, coll, uv_layer=0):
    """Static meshes of an ASCII FBX: Vertices, PolygonVertexIndex, UV layers. Vehicle files store X = width,
    Y = length (front +Y), Z = up."""
    text = open(path, encoding="utf-8", errors="replace").read()
    if text[:18] == "Kaydara FBX Binary":
        before = set(bpy.data.objects)
        bpy.ops.import_scene.fbx(filepath=path)
        added = [o for o in bpy.data.objects if o not in before]
        new = [o for o in added if o.type == "MESH"]
        # keep the raw mesh, as the text-FBX reader does: Blender's importer adds its own unit scale (0.0254 for these
        # files) and parent nodes, which would shrink the body next to the wheels
        for o in new:
            o.parent = None
            o.matrix_world = Matrix.Identity(4)
            for c in list(o.users_collection):
                c.objects.unlink(o)
            coll.objects.link(o)
        for o in added:
            if o not in new:
                bpy.data.objects.remove(o, do_unlink=True)
        return new
    objs = []
    for gi, part in enumerate(text.split("\tGeometry: ")[1:]):
        block = part.split("\n\tModel: ")[0].split("\n\tMaterial: ")[0]
        vs, pv = _fbx_arrays(block, "Vertices"), _fbx_arrays(block, "PolygonVertexIndex")
        if not vs or not pv:
            continue
        verts, pvi = vs[0], [int(v) for v in pv[0]]
        uvs, uvidx = _fbx_arrays(block, "UV"), _fbx_arrays(block, "UVIndex")
        co = [(verts[i], verts[i + 1], verts[i + 2]) for i in range(0, len(verts), 3)]
        faces, cur = [], []
        for v in pvi:
            if v < 0:
                cur.append(-v - 1); faces.append(cur); cur = []
            else:
                cur.append(v)
        me = bpy.data.meshes.new("%s_%d" % (name, gi))
        me.from_pydata(co, [], faces)
        for li_layer in range(min(len(uvs), len(uvidx))):
            lay = me.uv_layers.new(name="UV%d" % li_layer)
            u, ix = uvs[li_layer], uvidx[li_layer]
            for li in range(len(me.loops)):
                k = int(ix[li])
                lay.data[li].uv = (u[2 * k], u[2 * k + 1])
        if me.uv_layers:
            me.uv_layers.active_index = min(uv_layer, len(me.uv_layers) - 1)
            me.uv_layers[me.uv_layers.active_index].active_render = True
        me.validate()
        ob = bpy.data.objects.new(me.name, me)
        coll.objects.link(ob)
        objs.append(ob)
    return objs


def load_pz_mesh(path, name, coll):
    """The game's text mesh (media/models/*.txt): vertices (position, normal, uv lines), then triangles."""
    lines = [l.strip() for l in open(path, encoding="utf-8", errors="replace")]
    i = lines.index("# Vertex Count:") + 1
    n = int(lines[i]); i = lines.index("# Vertex Buffer:") + 1
    co, uv = [], []
    for k in range(n):
        p = [float(t) for t in lines[i + 3 * k].split(",")]
        t = [float(t) for t in lines[i + 3 * k + 2].split(",")]
        co.append(tuple(p)); uv.append((t[0], 1.0 - t[1]))
    i = lines.index("# Face Data:") + 1
    faces = [tuple(int(t) for t in l.split(",")) for l in lines[i:] if l and not l.startswith("#")]
    me = bpy.data.meshes.new(name)
    me.from_pydata(co, [], faces)
    lay = me.uv_layers.new(name="UVMap")
    for li, loop in enumerate(me.loops):
        lay.data[li].uv = uv[loop.vertex_index]
    me.validate()
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


def build(info, skin, game_media, media_roots, coll, material):
    """The vehicle under an empty `info['name']` at the origin, front +Y, wheels on the ground. material(path) -> mat."""
    name = info["name"]
    parts = load_fbx_ascii(info["mesh"], name + "_body", coll)
    k = MESH_UNIT / info.get("mesh_scale", MESH_UNIT)
    wheel_mesh = os.path.join(game_media, "models", "Vehicles_Wheel.txt")
    wm = material(os.path.join(game_media, "textures", "Vehicles", "vehicle_wheel.png"), clip=False)
    for w in info["wheels"]:
        if not os.path.isfile(wheel_mesh):
            break
        x, y, z = w["offset"]
        side = 1 if x >= 0 else -1
        ob = load_pz_mesh(wheel_mesh, f"{name}_wheel_{w['name']}", coll)
        r, wd = w["radius"] / WHEEL_R, w["width"] / WHEEL_W
        ob.scale = (side * wd / MESH_UNIT * k, r / MESH_UNIT * k, r / MESH_UNIT * k)   # mirror one side: hub out
        ob.location = (-x / MESH_UNIT * k, z / MESH_UNIT * k, y / MESH_UNIT * k)
        ob.data.materials.append(wm)
        parts.append(ob)
    root = bpy.data.objects.new(name, None)
    root.empty_display_size = 1.0
    coll.objects.link(root)
    tex = texture_path(media_roots, skin) if skin else None
    body_mat = material(tex, clip=False) if tex else None
    for o in parts:
        o.parent = root
        if o.type == "MESH" and "_wheel_" not in o.name and body_mat:
            o.data.materials.clear()
            o.data.materials.append(body_mat)
            if o.data.uv_layers:
                o.data.uv_layers.active_index = 0
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ v.co for o in parts if o.type == "MESH" for v in o.data.vertices]
    if pts:
        size = max(max(p[i] for p in pts) - min(p[i] for p in pts) for i in (0, 1))
        s = info["extents"][2] * M_PER_UNIT / size
        root.scale = (s, s, s)
        bpy.context.view_layer.update()
        zmin = min((o.matrix_world @ v.co).z for o in parts if o.type == "MESH" for v in o.data.vertices)
        for o in parts:
            o.location.z -= zmin / s
    return root


def skin_label(tex):
    return tex.split("/")[-1].replace("vehicle_", "")
