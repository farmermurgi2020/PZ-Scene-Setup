"""Panels "Asset library" and "Assembly rules" in the PZ Scene Setup tab."""
import bpy
import bpy.utils.previews
from mathutils import Vector

from . import convert, rules, service, starter, viewpoint

_PREVIEWS = {}
_QUEUE = {"items": [], "done": 0, "added": 0, "failed": []}
MAX_RESULTS = 300


def _status(msg):
    bpy.context.window_manager.pzss_asset_status = msg
    print("[PZ Scene Setup] " + msg)
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _target_coll(context):
    return rules.safe_collection(context)


# ---------------------------------------------------------------- search

class PZSS_AssetHit(bpy.types.PropertyGroup):
    tag: bpy.props.StringProperty()


class PZSS_UL_assets(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        lib = service._S.get("lib")
        have = bool(lib) and lib.has(item.name)
        layout.label(text=item.name, icon='CHECKMARK' if have else 'BLANK1')
        layout.label(text=item.tag)


def _search(self, context):
    wm = context.window_manager
    wm.pzss_assets.clear()
    terms = [t for t in wm.pzss_asset_search.lower().split() if t]
    if not terms:
        return
    C = service.ctx(log=_status)
    binds = viewpoint.index(C.vs_dir)[0] if C.vs_dir else {}
    n = 0
    for name in sorted(C.index.names()):
        low = name.lower()
        if all(t in low for t in terms):
            it = wm.pzss_assets.add()
            it.name = name
            it.tag = "3D model" if name in binds else C.index.source(name).replace(".pack", "")
            n += 1
            if n >= MAX_RESULTS:
                break
    wm.pzss_asset_index = 0
    _status(f"{n}{'+' if n >= MAX_RESULTS else ''} sprites match '{wm.pzss_asset_search}'")


def _selected(context):
    wm = context.window_manager
    i = wm.pzss_asset_index
    return wm.pzss_assets[i].name if 0 <= i < len(wm.pzss_assets) else None


def _preview_icon(name):
    pcoll = _PREVIEWS.get("main")
    if pcoll is None or not name:
        return 0
    if name not in pcoll:
        path = convert.preview_png(service.ctx(), name)
        if not path:
            return 0
        pcoll.load(name, path, 'IMAGE')
    return pcoll[name].icon_id


class PZSS_OT_asset(bpy.types.Operator):
    """Add the chosen sprite to the library, or place it at the 3D cursor (it is added to the library too)"""
    bl_idname = "pzss.asset"
    bl_label = "Asset"
    bl_options = {'REGISTER', 'UNDO'}
    action: bpy.props.EnumProperty(items=[("ADD", "Add to library", ""), ("PLACE", "Place at 3D cursor", "")])

    def execute(self, context):
        name = _selected(context)
        if not name:
            self.report({'ERROR'}, "Search and pick a sprite first"); return {'CANCELLED'}
        try:
            if self.action == "ADD":
                added = service.add_to_library(name)
                _status(f"{name}: {'added to the library' if added else 'already in the library'}")
            else:
                ob = service.piece(name, _target_coll(context))
                ob.location = context.scene.cursor.location
                for o in context.selected_objects:
                    o.select_set(False)
                ob.select_set(True); context.view_layer.objects.active = ob
                _status(f"{name}: placed")
        except Exception as err:
            self.report({'ERROR'}, f"{name}: {err}"); return {'CANCELLED'}
        return {'FINISHED'}


# ---------------------------------------------------------------- vehicles

_VEH_ITEMS, _SKIN_ITEMS = [], []


def _veh_items(self, context):
    if "veh" not in service._S:
        return [("NONE", "(press Load vehicles)", "")]
    _VEH_ITEMS[:] = [(n, n, f"{len(i['wheels'])} wheels, {len(i['skins'])} skin(s)")
                     for n, i in sorted(service.vehicle_list().items())]
    return _VEH_ITEMS


def _skin_items(self, context):
    info = service.vehicle_list().get(context.window_manager.pzss_vehicle) if "veh" in service._S else None
    _SKIN_ITEMS[:] = [(s, s.split("/")[-1], s) for s in (info["skins"] if info else [])] or [("", "(default)", "")]
    return _SKIN_ITEMS


class PZSS_OT_vehicle(bpy.types.Operator):
    """Load the vehicle list, add the chosen vehicle and skin to the library, or place it at the 3D cursor"""
    bl_idname = "pzss.vehicle"
    bl_label = "Vehicle"
    bl_options = {'REGISTER', 'UNDO'}
    action: bpy.props.EnumProperty(items=[("LOAD", "Load", ""), ("ADD", "Add", ""), ("PLACE", "Place", "")])

    def execute(self, context):
        wm = context.window_manager
        if self.action == "LOAD":
            n = len(service.vehicle_list())
            _status(f"{n} vehicles found"); return {'FINISHED'}
        if wm.pzss_vehicle in ("", "NONE"):
            self.report({'ERROR'}, "Load the vehicles and pick one"); return {'CANCELLED'}
        key = service.vehicle_key(wm.pzss_vehicle, wm.pzss_vehicle_skin)
        try:
            if self.action == "ADD":
                _status(f"{wm.pzss_vehicle}: " + ("added" if service.add_to_library(key) else "already in the library"))
            else:
                ob = service.piece(key, _target_coll(context))
                ob.location = context.scene.cursor.location
                _status(f"{wm.pzss_vehicle}: placed")
        except Exception as err:
            self.report({'ERROR'}, f"{wm.pzss_vehicle}: {err}"); return {'CANCELLED'}
        return {'FINISHED'}


# ---------------------------------------------------------------- starter pack (one piece per tick, UI stays usable)

def _tick():
    q = _QUEUE
    if not q["items"]:
        _status(f"Starter pack: done - {q['added']} added, {q['done'] - q['added'] - len(q['failed'])} already there"
                + (f", {len(q['failed'])} failed: {', '.join(q['failed'][:5])}" if q["failed"] else ""))
        return None
    key, cat = q["items"].pop(0)
    q["done"] += 1
    try:
        if service.add_to_library(key, cat):
            q["added"] += 1
    except Exception as err:
        q["failed"].append(key)
        print(f"[PZ Scene Setup] starter pack: {key} failed: {err}")
    _status(f"Starter pack: {q['done']}/{q['done'] + len(q['items'])} - {key}")
    return 0.01


class PZSS_OT_starter(bpy.types.Operator):
    """Build the starter pack (~180 pieces) into the library. Pieces already there are skipped; takes a few minutes"""
    bl_idname = "pzss.starter"
    bl_label = "Build starter pack"

    def execute(self, context):
        if _QUEUE["items"]:
            self.report({'WARNING'}, "The starter pack is already being built"); return {'CANCELLED'}
        C = service.ctx(log=_status)
        _QUEUE.update(items=starter.items(C, service.vehicle_list(), service.shape_of), done=0, added=0, failed=[])
        _status(f"Starter pack: {len(_QUEUE['items'])} pieces queued")
        bpy.app.timers.register(_tick, first_interval=0.1)
        return {'FINISHED'}


class PZSS_OT_library_refresh(bpy.types.Operator):
    """Re-read the game and mod files (after subscribing to a mod or changing a folder setting)"""
    bl_idname = "pzss.library_refresh"
    bl_label = "Re-read game and mods"

    def execute(self, context):
        service.reset()
        service.ctx(log=_status)
        _status(f"{len(service.ctx().index.sprites)} sprites indexed; library: {service.lib().root}")
        return {'FINISHED'}


# ---------------------------------------------------------------- assembly rules

def _ground_point(context, event, z):
    """The point under the mouse on the ground plane z, snapped to the nearest tile corner (grid line crossing)."""
    from bpy_extras import view3d_utils
    region, rv3d = context.region, context.region_data
    co = (event.mouse_region_x, event.mouse_region_y)
    o = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
    d = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
    if abs(d.z) < 1e-6:
        return None
    t = (z - o.z) / d.z
    if t < 0 and rv3d.is_perspective:
        return None
    p = o + d * t
    return Vector((round(p.x), round(p.y), z))


def _axis_end(a, p):
    """Fences run along the grid: keep the longer of the two directions."""
    return Vector((p.x, a.y, a.z)) if abs(p.x - a.x) >= abs(p.y - a.y) else Vector((a.x, p.y, a.z))


MODE_TEXT = {"DRAW": "Draw", "SEPARATE": "Separate", "DELETE": "Delete"}


class PZSS_OT_fence_draw(bpy.types.Operator):
    """Draw a fence on the tile grid, or cut one. Draw: click the start, click the end of each run; G places the
4-tile gate next. Separate / Delete: click both ends of the stretch to split off or remove. Backspace undoes,
Enter or right-click finishes, Esc cancels"""
    bl_idname = "pzss.fence_draw"
    bl_label = "Draw fence"
    bl_options = {'REGISTER', 'UNDO'}
    mode: bpy.props.EnumProperty(items=[("DRAW", "Draw", ""), ("SEPARATE", "Separate", ""), ("DELETE", "Delete", "")])

    @classmethod
    def description(cls, context, props):
        return {"DRAW": "Draw a fence on the tile grid: click the start, then the end of each run. G: the next piece is "
                        "the 4-tile gate. Backspace: undo. Enter / right-click: finish. Esc: cancel",
                "SEPARATE": "Split part of a fence into its own object: click both ends of the stretch on the fence "
                            "line (repeat as needed). Enter / right-click: done",
                "DELETE": "Remove part of a fence: click both ends of the stretch on the fence line (repeat as "
                          "needed). Enter / right-click: done"}[props.mode]

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'ERROR'}, "Use it from the 3D view's sidebar"); return {'CANCELLED'}
        self.kind = context.window_manager.pzss_fence_kind
        types = rules.fence_types()
        if self.mode == "DRAW" and self.kind not in types:
            self.report({'ERROR'}, "Pick a fence type first"); return {'CANCELLED'}
        if self.mode != "DRAW" and not rules.fences(context.scene):
            self.report({'ERROR'}, "No fences in the scene"); return {'CANCELLED'}
        self.has_gate = bool(types.get(self.kind, {}).get("gate_x"))
        self.z = context.scene.cursor.location.z
        self.points, self.gates, self.hover, self.gate_next, self.cuts = [], [], None, False, 0
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_VIEW')
        context.window_manager.modal_handler_add(self)
        context.window.cursor_modal_set('CROSSHAIR')
        self._header(context)
        return {'RUNNING_MODAL'}

    def _end_point(self, p):
        a = self.points[-1]
        e = _axis_end(a, p)
        if self.mode == "DRAW" and self.gate_next:             # a gate is exactly 4 tiles, towards the mouse
            d = e - a
            if d.length < 0.5:
                d = Vector((1, 0, 0))
            e = a + d.normalized() * rules.GATE_TILES
            e = Vector((round(e.x), round(e.y), a.z))
        return e

    def _segments(self):
        segs = [(self.points[i], self.points[i + 1], self.gates[i]) for i in range(len(self.points) - 1)]
        return [s for s in segs if (s[1] - s[0]).length > 0.5]

    def _header(self, context):
        cur = ""
        if self.points and self.hover is not None:
            cur = f"  |  this stretch: {int((self._end_point(self.hover) - self.points[-1]).length)} tiles"
        if self.mode == "DRAW":
            runs = self._segments()
            tiles = int(sum((b - a).length for a, b, _ in runs))
            step = "Click the start point" if not self.points else (
                "Click where the gate goes" if self.gate_next else "Click the end of the run")
            gate = ("  |  G: gate " + ("ON" if self.gate_next else "off")) if self.has_gate else ""
            text = (f"Draw {rules.fence_types()[self.kind]['label']}: {step}{gate}  |  Backspace: undo  |  "
                    f"Enter / right-click: finish  |  Esc: cancel  |  {len(runs)} run(s), {tiles} tiles{cur}")
        else:
            step = "Click one end of the stretch" if not self.points else "Click the other end"
            text = (f"{MODE_TEXT[self.mode]} fence part: {step}  |  Enter / right-click: done  |  Esc: stop  |  "
                    f"{self.cuts} tile(s) so far{cur}")
        context.area.header_text_set(text)

    def _draw(self):
        import gpu
        from gpu_extras.batch import batch_for_shader
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        z = self.z + 0.01

        def tiles_along(a, b, col):
            tris = []
            d = b - a
            n = int(round(d.length))
            if n == 0:
                return
            ux, uy = (1 if d.x > 0 else -1 if d.x < 0 else 0), (1 if d.y > 0 else -1 if d.y < 0 else 0)
            for i in range(n):                         # the squares on both sides of the run
                x0, y0 = a.x + ux * i, a.y + uy * i
                for side in (-1, 0):
                    if ux:
                        xa, xb, ya, yb = min(x0, x0 + ux), max(x0, x0 + ux), a.y + side, a.y + side + 1
                    else:
                        xa, xb, ya, yb = a.x + side, a.x + side + 1, min(y0, y0 + uy), max(y0, y0 + uy)
                    tris += [(xa, ya, z), (xb, ya, z), (xb, yb, z), (xa, ya, z), (xb, yb, z), (xa, yb, z)]
            sh.uniform_float("color", col)
            batch_for_shader(sh, 'TRIS', {"pos": tris}).draw(sh)

        def bar(a, b, col, w=0.06):
            d = (b - a)
            if d.length < 1e-6:
                return
            n = Vector((-d.y, d.x, 0)).normalized() * w
            q = [a + n, b + n, b - n, a - n]
            tris = [tuple(v[:2]) + (z + 0.005,) for v in (q[0], q[1], q[2], q[0], q[2], q[3])]
            sh.uniform_float("color", col)
            batch_for_shader(sh, 'TRIS', {"pos": tris}).draw(sh)

        cut_col = (1.0, 0.25, 0.2, 0.9) if self.mode == "DELETE" else (1.0, 0.8, 0.1, 0.9)
        for a, b, gate in self._segments():
            tiles_along(a, b, (0.2, 0.6, 1.0, 0.18))
            bar(a, b, (1.0, 0.55, 0.1, 0.95) if gate else (0.2, 0.8, 1.0, 0.95))
        if self.points and self.hover is not None:
            a = self.points[-1]
            b = self._end_point(self.hover)
            if self.mode == "DRAW":
                tiles_along(a, b, (1.0, 0.6, 0.1, 0.22) if self.gate_next else (1.0, 1.0, 1.0, 0.15))
                bar(a, b, (1.0, 0.55, 0.1, 0.9) if self.gate_next else (1.0, 1.0, 1.0, 0.7))
            else:
                tiles_along(a, b, cut_col[:3] + (0.2,))
                bar(a, b, cut_col, 0.09)
        if self.hover is not None:                     # the grid point under the mouse
            p = self._end_point(self.hover) if self.points else self.hover
            bar(p - Vector((0.15, 0, 0)), p + Vector((0.15, 0, 0)), (1, 1, 1, 1), 0.15)
        gpu.state.blend_set('NONE')

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
        context.window.cursor_modal_restore()
        context.area.header_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        context.area.tag_redraw()
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or \
                event.type.startswith('NDOF') or (event.type.startswith('NUMPAD_') and event.value == 'PRESS'):
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            self.hover = _ground_point(context, event, self.z)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type == 'G' and event.value == 'PRESS' and self.mode == "DRAW" and self.has_gate:
            self.gate_next = not self.gate_next
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            p = _ground_point(context, event, self.z)
            if p is None:
                return {'RUNNING_MODAL'}
            if not self.points:
                self.points.append(p)
            else:
                e = self._end_point(p)
                if (e - self.points[-1]).length > 0.5:
                    if self.mode == "DRAW":
                        self.points.append(e)
                        self.gates.append(self.gate_next)
                        self.gate_next = False
                    else:                                  # cut right away, then start the next stretch
                        self.cuts += rules.cut(context.scene, self.points[-1], e, self.mode)
                        self.points = []
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type == 'BACK_SPACE' and event.value == 'PRESS':
            if self.points:
                self.points.pop()
                if self.gates and len(self.gates) >= len(self.points):
                    self.gates.pop()
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type == 'ESC' and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'} if self.mode == "DRAW" else {'FINISHED'}
        if event.type in {'RET', 'NUMPAD_ENTER', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            if self.mode != "DRAW":
                _status(f"{MODE_TEXT[self.mode]}: {self.cuts} tile(s)")
                return {'FINISHED'}
            segs = self._segments()
            if not segs:
                return {'CANCELLED'}
            try:
                ob, panels, poles = rules.build_fence(segs, self.kind, _target_coll(context))
            except Exception as err:
                self.report({'ERROR'}, str(err)); return {'CANCELLED'}
            for o in context.selected_objects:
                o.select_set(False)
            ob.select_set(True); context.view_layer.objects.active = ob
            _status(f"{ob.name}: {len(segs)} run(s), {panels} tile(s), {poles} pole(s). Delete it to remove it all")
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


def _stretch_get(self):
    try:
        return bool(rules.fence_types().get(self.pzss_fence_kind, {}).get("stretch", True))
    except Exception:
        return True


def _stretch_set(self, value):
    rules.set_stretch(self.pzss_fence_kind, value)


def _models_get(self):
    try:
        return bool(rules.fence_types().get(self.pzss_fence_kind, {}).get("models", True))
    except Exception:
        return True


def _models_set(self, value):
    rules.set_switch(self.pzss_fence_kind, "models", value)


_FENCE_ITEMS = []


def _fence_items(self, context):
    try:
        types = rules.fence_types()
    except Exception:
        types = dict(rules.FENCES)
    _FENCE_ITEMS[:] = [(k, t["label"], rules.describe(t)) for k, t in types.items()]
    return _FENCE_ITEMS


def _sprite_of(o):
    """The game sprite a scene object was made from (library pieces remember it), or None."""
    sp = o.get("pz_sprite")
    if not sp and o.name.startswith("PZ_"):
        sp = o.name[3:].split(".")[0]
    return str(sp) if sp and not str(sp).startswith("vehicle:") else None


def _picked_sprites(context):
    """(sprites, objects that aren't game pieces) from the selection (active first), else the search pick."""
    objs = [context.active_object] + [o for o in context.selected_objects if o != context.active_object]
    objs = [o for o in objs if o]
    out = [_sprite_of(o) for o in objs if _sprite_of(o)]
    unknown = [o.name for o in objs if not _sprite_of(o)]
    if not out and _selected(context):
        out = [_selected(context)]
    return list(dict.fromkeys(out)), unknown


class PZSS_OT_fence_type_add(bpy.types.Operator):
    """Add your own fence or wall type to the Draw fence tool from library pieces (select them in the scene, or pick
one in the search). Saved in the library folder, so every project has it"""
    bl_idname = "pzss.fence_type_add"
    bl_label = "New fence type"
    name: bpy.props.StringProperty(name="Name", default="My fence")
    along_x: bpy.props.StringProperty(name="Panels along X",
                                      description="Sprite names repeated tile by tile on east-west runs, comma separated; "
                                                  "add :n or :w to choose the sprite's north or west edge")
    along_y: bpy.props.StringProperty(name="Panels along Y", description="Same for north-south runs (empty = as X)")
    pole: bpy.props.StringProperty(name="Pole", description="Pole sprite at ends, corners and gate sides (empty = none)")
    every: bpy.props.IntProperty(name="Pole every (tiles)", default=0, min=0, max=20, description="0 = only ends and corners")
    gate_x: bpy.props.StringProperty(name="Gate along X", description="The 4 gate tiles on east-west runs, west to east "
                                                                     "(empty = no gate)")
    gate_y: bpy.props.StringProperty(name="Gate along Y", description="The 4 gate tiles on north-south runs, south to "
                                                                     "north")
    stretch: bpy.props.BoolProperty(name="Stretch to fill the tile", default=True,
                                    description="Crop the panel art to its body so panels meet without gaps. Off: keep "
                                                "the sprite's true width (gaps show where the art doesn't reach the "
                                                "tile edge)")
    strip_pole: bpy.props.BoolProperty(name="Remove thin pole from the art", default=False,
                                       description="Cut a thin pole on the panel's edge out of the picture (use with a "
                                                   "Pole sprite)")
    models: bpy.props.BoolProperty(name="Use 3D models", default=True,
                                   description="A panel sprite that has a Viewpoint 3D model is placed as that model "
                                               "instead of a flat picture")
    _unknown = []

    def invoke(self, context, event):
        picked, unknown = _picked_sprites(context)
        PZSS_OT_fence_type_add._unknown = unknown
        if picked:
            self.along_x = ", ".join(picked)
        return context.window_manager.invoke_props_dialog(self, width=480)

    def draw(self, context):
        lay = self.layout
        if PZSS_OT_fence_type_add._unknown:
            box = lay.box()
            box.label(text="Not game pieces (skipped): " + ", ".join(PZSS_OT_fence_type_add._unknown[:3]), icon='ERROR')
            box.label(text="Use pieces from the PZ Assets library or the search")
        for p in ("name", "along_x", "along_y", "pole", "every", "gate_x", "gate_y", "stretch", "strip_pole", "models"):
            lay.prop(self, p)

    def execute(self, context):
        C = service.ctx()
        def toks(text):
            return [t.strip() for t in text.split(",") if t.strip()]
        x, y = toks(self.along_x), toks(self.along_y)
        y = y or x
        gx, gy = toks(self.gate_x), toks(self.gate_y)
        bad = [t for t in x + y + toks(self.pole) + gx + gy if t.partition(":")[0] not in C.index.sprites]
        if not x or bad:
            self.report({'ERROR'}, f"Unknown sprite(s): {', '.join(bad)}" if bad else "Give at least one panel sprite")
            return {'CANCELLED'}
        key = "U_" + "".join(ch if ch.isalnum() else "_" for ch in self.name)[:40]
        rules.save_custom(key, {"label": self.name, "x": x, "y": y, "pole": self.pole.strip() or None,
                                "every": self.every, "stretch": self.stretch, "strip_pole": self.strip_pole, "models": self.models,
                                "gate_x": gx, "gate_y": gy or gx})
        context.window_manager.pzss_fence_kind = key
        _status(f"Fence type '{self.name}' added")
        return {'FINISHED'}


class PZSS_OT_fence_type_remove(bpy.types.Operator):
    """Remove the chosen fence type (only your own types; the built-in ones stay)"""
    bl_idname = "pzss.fence_type_remove"
    bl_label = "Remove fence type"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        k = context.window_manager.pzss_fence_kind
        if k in rules.FENCES:
            self.report({'ERROR'}, "Built-in types can't be removed"); return {'CANCELLED'}
        rules.remove_custom(k)
        context.window_manager.pzss_fence_kind = "CHAIN"
        return {'FINISHED'}


class PZSS_OT_merge(bpy.types.Operator):
    """Merge library pieces that are the same piece (same shape and colour, only turned, shifted or raised) into one
each; the extra files are deleted and their names point to the kept piece"""
    bl_idname = "pzss.merge"
    bl_label = "Merge duplicates"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event, title="Merge duplicate pieces in the library?",
                                                     message="Extra copies are deleted from the library folder",
                                                     confirm_text="Merge")

    def execute(self, context):
        groups, merged = service.merge_duplicates()
        _status(f"Merged {merged} duplicate piece(s) into {groups}" if merged else "No duplicates in the library")
        return {'FINISHED'}


def _snap_changed(self, context):
    rules.set_tile_snap(context.scene, context.window_manager.pzss_tile_snap)


# ---------------------------------------------------------------- panels

class PZSS_PT_assets(bpy.types.Panel):
    bl_label = "Asset library"
    bl_idname = "PZSS_PT_assets"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "PZ Scene Setup"
    bl_order = 1
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        wm, lay = context.window_manager, self.layout
        col = lay.column(align=True)
        col.label(text="Drag pieces from the Asset Browser > PZ Assets", icon='ASSET_MANAGER')
        row = col.row(align=True)
        row.operator("pzss.starter", icon='PACKAGE')
        row.operator("pzss.merge", text="", icon='AUTOMERGE_ON')
        row.operator("pzss.library_refresh", text="", icon='FILE_REFRESH')
        if wm.pzss_asset_status:
            lay.box().label(text=wm.pzss_asset_status, icon='INFO')
        box = lay.box()
        box.label(text="Any game or mod piece by name", icon='VIEWZOOM')
        box.label(text="(searches the game files, not the scene)")
        box.prop(wm, "pzss_asset_search", text="", icon='VIEWZOOM')
        if len(wm.pzss_assets):
            box.template_list("PZSS_UL_assets", "", wm, "pzss_assets", wm, "pzss_asset_index", rows=6)
            name = _selected(context)
            if name:
                icon = _preview_icon(name)
                if icon:
                    box.template_icon(icon_value=icon, scale=6)
                row = box.row(align=True)
                row.operator("pzss.asset", text="Add to library", icon='ADD').action = "ADD"
                row.operator("pzss.asset", text="Place", icon='OBJECT_ORIGIN').action = "PLACE"
        box = lay.box()
        box.label(text="Vehicles", icon='AUTO')
        if "veh" not in service._S:
            box.operator("pzss.vehicle", text="Load vehicles").action = "LOAD"
        else:
            box.prop(wm, "pzss_vehicle", text="")
            box.prop(wm, "pzss_vehicle_skin", text="Skin")
            row = box.row(align=True)
            row.operator("pzss.vehicle", text="Add to library", icon='ADD').action = "ADD"
            row.operator("pzss.vehicle", text="Place", icon='OBJECT_ORIGIN').action = "PLACE"


class PZSS_PT_rules(bpy.types.Panel):
    bl_label = "Assembly rules"
    bl_idname = "PZSS_PT_rules"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "PZ Scene Setup"
    bl_order = 2
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        wm, lay = context.window_manager, self.layout
        lay.prop(wm, "pzss_tile_snap", text="Snap to tiles (1 m, 90 degree turns)", icon='SNAP_GRID')
        box = lay.box()
        box.label(text="Fence", icon='MOD_LATTICE')
        row = box.row(align=True)
        row.prop(wm, "pzss_fence_kind", text="")
        row.operator("pzss.fence_type_add", text="", icon='ADD')
        row.operator("pzss.fence_type_remove", text="", icon='REMOVE')
        box.prop(wm, "pzss_fence_stretch", icon='FULLSCREEN_ENTER')
        box.prop(wm, "pzss_fence_models", icon='MESH_CUBE')
        row = box.row(align=True)
        row.operator("pzss.fence_draw", text="Draw", icon='GREASEPENCIL').mode = "DRAW"
        row.operator("pzss.fence_draw", text="Separate", icon='MOD_EDGESPLIT').mode = "SEPARATE"
        row.operator("pzss.fence_draw", text="Delete", icon='TRASH').mode = "DELETE"
        col = box.column(align=True)
        col.label(text="Draw: click start, click end of each run")
        col.label(text="G: next piece is the 4-tile gate")
        col.label(text="Separate / Delete: click both ends of a stretch")
        col.label(text="Backspace: undo  |  Enter / right-click: done")


CLASSES = (PZSS_AssetHit, PZSS_UL_assets, PZSS_OT_asset, PZSS_OT_vehicle, PZSS_OT_starter, PZSS_OT_library_refresh,
           PZSS_OT_fence_draw, PZSS_OT_fence_type_add, PZSS_OT_fence_type_remove, PZSS_OT_merge, PZSS_PT_assets, PZSS_PT_rules)
WM_PROPS = ("pzss_assets", "pzss_asset_index", "pzss_asset_search", "pzss_asset_status", "pzss_vehicle",
            "pzss_vehicle_skin", "pzss_fence_kind", "pzss_fence_stretch", "pzss_fence_models", "pzss_tile_snap")


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    wm = bpy.types.WindowManager
    wm.pzss_assets = bpy.props.CollectionProperty(type=PZSS_AssetHit)
    wm.pzss_asset_index = bpy.props.IntProperty()
    wm.pzss_asset_search = bpy.props.StringProperty(name="Search", update=_search,
                                                    description="Words in the sprite name, e.g. 'military crate' or 'fencing_01'")
    wm.pzss_asset_status = bpy.props.StringProperty()
    wm.pzss_vehicle = bpy.props.EnumProperty(name="Vehicle", items=_veh_items)
    wm.pzss_vehicle_skin = bpy.props.EnumProperty(name="Skin", items=_skin_items)
    wm.pzss_fence_kind = bpy.props.EnumProperty(name="Fence", items=_fence_items)
    wm.pzss_fence_stretch = bpy.props.BoolProperty(
        name="Stretch to fill the tile", get=_stretch_get, set=_stretch_set,
        description="On: the panel art is cropped to fill each tile, so panels meet without gaps. Off: the sprite's "
                    "true width (gaps where the art doesn't reach the tile edge). Saved for this fence type; affects "
                    "fences drawn from now on")
    wm.pzss_fence_models = bpy.props.BoolProperty(
        name="Use 3D models", get=_models_get, set=_models_set,
        description="On: a panel sprite that has a Viewpoint 3D model is placed as that model (as the game places it). "
                    "Off: every panel is a flat picture. Saved for this fence type; affects fences drawn from now on")
    wm.pzss_tile_snap = bpy.props.BoolProperty(name="Snap to tiles", default=False, update=_snap_changed)
    _PREVIEWS["main"] = bpy.utils.previews.new()


def unregister():
    wm = bpy.types.WindowManager
    for p in WM_PROPS:
        if hasattr(wm, p):
            delattr(wm, p)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
    for p in _PREVIEWS.values():
        bpy.utils.previews.remove(p)
    _PREVIEWS.clear()
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
