"""Panels "Asset library" and "Assembly rules" in the PZ Scene Setup tab."""
import bpy
import bpy.utils.previews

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

class PZSS_OT_fence(bpy.types.Operator):
    """New: a fence line at the 3D cursor (Tab, then extrude with E to draw the run). Gate: mark the selected edges as a
gate (no panel). Build: panels, a pole every 2 tiles as in-game, poles at corners, ends and gate sides"""
    bl_idname = "pzss.fence"
    bl_label = "Fence"
    bl_options = {'REGISTER', 'UNDO'}
    action: bpy.props.EnumProperty(items=[("NEW", "New", ""), ("GATE", "Gate", ""), ("BUILD", "Build", "")])

    def execute(self, context):
        wm = context.window_manager
        if self.action == "NEW":
            ob = rules.new_line(context, wm.pzss_fence_kind)
            for o in context.selected_objects:
                o.select_set(False)
            ob.select_set(True); context.view_layer.objects.active = ob
            _status("Fence line added: Tab into edit mode and extrude with E (hold Ctrl to snap to whole tiles)")
            return {'FINISHED'}
        ob = context.active_object
        if not ob or "pz_fence" not in ob:
            self.report({'ERROR'}, "Select a fence line first"); return {'CANCELLED'}
        if self.action == "GATE":
            was_edit = ob.mode == 'EDIT'
            if was_edit:
                bpy.ops.object.mode_set(mode='OBJECT')
            attr = ob.data.attributes.get(rules.GATE_ATTR) or ob.data.attributes.new(rules.GATE_ATTR, 'BOOLEAN', 'EDGE')
            sel = [e.index for e in ob.data.edges if e.select]
            for i in sel:
                attr.data[i].value = not attr.data[i].value
            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')
            _status(f"{len(sel)} edge(s) switched gate on/off" if sel else "Select edges in edit mode first")
            return {'FINISHED'}
        if ob.mode == 'EDIT':
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            coll, panels, poles = rules.build_fence(ob)
        except Exception as err:
            self.report({'ERROR'}, str(err)); return {'CANCELLED'}
        _status(f"Fence built in {coll.name}: {panels} panel(s), {poles} pole(s). The line is hidden; unhide it to edit")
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
        box.label(text="Fence run: draw a path, get a fence", icon='MOD_LATTICE')
        box.prop(wm, "pzss_fence_kind", text="")
        row = box.row(align=True)
        row.operator("pzss.fence", text="New line", icon='ADD').action = "NEW"
        row.operator("pzss.fence", text="Gate", icon='UNLINKED').action = "GATE"
        row.operator("pzss.fence", text="Build", icon='CHECKMARK').action = "BUILD"
        col = box.column(align=True)
        col.label(text="1. New line at the 3D cursor")
        col.label(text="2. Tab, select the end point, E then X or Y")
        col.label(text="    (hold Ctrl for whole tiles); repeat")
        col.label(text="3. Gate: select edges, press Gate")
        col.label(text="4. Build (again after any change)")


CLASSES = (PZSS_AssetHit, PZSS_UL_assets, PZSS_OT_asset, PZSS_OT_vehicle, PZSS_OT_starter, PZSS_OT_library_refresh,
           PZSS_OT_fence, PZSS_OT_merge, PZSS_PT_assets, PZSS_PT_rules)
WM_PROPS = ("pzss_assets", "pzss_asset_index", "pzss_asset_search", "pzss_asset_status", "pzss_vehicle",
            "pzss_vehicle_skin", "pzss_fence_kind", "pzss_tile_snap")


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
    wm.pzss_fence_kind = bpy.props.EnumProperty(name="Fence", items=[(k, v[0], f"{v[1]}, pole every {v[3]} tiles")
                                                                     for k, v in rules.FENCES.items()])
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
