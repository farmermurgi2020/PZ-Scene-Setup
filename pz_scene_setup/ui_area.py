"""Import area panel: pick an export (this PC / hosted game, or downloaded from a dedicated server over SFTP),
choose floors, Import at the 3D cursor. The build runs a slice per timer tick so Blender stays usable."""
import math
import os
import threading
import traceback

import bpy
from mathutils import Euler, Vector

from . import area, area_build, library

_LIST = []          # exports shown in the list
_ITEMS = []         # Blender keeps dynamic enum items alive through this
_JOB = {}           # background download / running build


def _prefs():
    return bpy.context.preferences.addons[__package__].preferences


def _profiles():
    return [{"name": p.name, "host": p.host, "port": p.port, "username": p.username, "server": p.server,
             "zomboid_dir": p.zomboid_dir} for p in _prefs().profiles if p.name and p.host]


def areas_root():
    return os.path.join(library.documents_dir(), "PZ Scene Setup", "areas")


def _status(text):
    bpy.context.window_manager.pzss_area_status = text
    print("[PZ Scene Setup] Import area: " + text)
    for win in bpy.context.window_manager.windows:
        for a in win.screen.areas:
            if a.type == 'VIEW_3D':
                a.tag_redraw()


def _busy():
    return bool(_JOB.get("busy"))


def _folder(wm):
    if wm.pzss_area_src == "SFTP":
        return area.server_dir(areas_root(), wm.pzss_area_profile) if wm.pzss_area_profile not in ("", "NONE") else ""
    return area.local_dir()


def _refresh(wm):
    _LIST[:] = area.list_exports(_folder(wm))
    items = _file_items(None, bpy.context)
    if items and items[0][0] != "NONE":
        wm.pzss_area_file = items[0][0]


def _file_items(self, context):
    _ITEMS[:] = [(e["file"], e["label"], e["detail"]) for e in _LIST] or [("NONE", "(no exports found)", "")]
    return _ITEMS


_PROFILE_ITEMS = []


def _profile_items(self, context):
    _PROFILE_ITEMS[:] = [(p["name"], p["name"], f"{p['host']}:{p['port']}") for p in _profiles()] \
        or [("NONE", "(add a server in the add-on preferences)", "")]
    return _PROFILE_ITEMS


def _src_changed(self, context):
    _refresh(context.window_manager)


class PZSS_OT_area_list(bpy.types.Operator):
    """Look for area exports (this PC: Zomboid/Lua/FMGPZ2Blender; server: the files downloaded last time)"""
    bl_idname = "pzss.area_list"
    bl_label = "Find exports"

    def execute(self, context):
        wm = context.window_manager
        _refresh(wm)
        _status(f"{len(_LIST)} export(s) in {_folder(wm) or '(no server picked)'}")
        return {'FINISHED'}


class PZSS_OT_area_fetch(bpy.types.Operator):
    """Download the dedicated server's area exports (read-only). Type the server password in the window that opens
(used for this login only, never saved)"""
    bl_idname = "pzss.area_fetch"
    bl_label = "Download exports"
    password: bpy.props.StringProperty(name="Password", subtype='PASSWORD', options={'SKIP_SAVE'})

    def invoke(self, context, event):
        if _busy():
            self.report({'WARNING'}, "Still busy"); return {'CANCELLED'}
        if context.window_manager.pzss_area_profile in ("", "NONE"):
            self.report({'ERROR'}, "Add your server in the add-on preferences first"); return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, title="Server password", confirm_text="Download")

    def draw(self, context):
        self.layout.label(text=f"Server: {context.window_manager.pzss_area_profile}")
        self.layout.prop(self, "password")
        self.layout.label(text="Used for this login only; never saved", icon='LOCKED')

    def execute(self, context):
        wm = context.window_manager
        password, self.password = self.password, ""
        profile = next((p for p in _profiles() if p["name"] == wm.pzss_area_profile), None)
        if not profile or not password:
            self.report({'ERROR'}, "Pick a server and type its password"); return {'CANCELLED'}
        hosts = os.path.join(bpy.utils.extension_path_user(__package__, path="", create=True), "known_hosts")
        lines, box = [], {}

        def work():
            try:
                area.fetch_server(profile, password, areas_root(), hosts, lines.append)
            except Exception as err:
                box["err"] = str(err)
                traceback.print_exc()

        th = threading.Thread(target=work, daemon=True)
        password = None
        _JOB["busy"] = True
        th.start()
        shown = [0]

        def tick():
            for l in lines[shown[0]:]:
                _status("Download: " + l)
            shown[0] = len(lines)
            if th.is_alive():
                return 0.3
            _JOB["busy"] = False
            if "err" in box:
                _status("Download FAILED: " + box["err"])
            else:
                _refresh(bpy.context.window_manager)
                _status(f"Download: done, {len(_LIST)} export(s)")
            return None
        bpy.app.timers.register(tick, first_interval=0.3)
        return {'FINISHED'}


class PZSS_OT_area_import(bpy.types.Operator):
    """Build the chosen export at the 3D cursor (north-west corner on the cursor), one collection per floor"""
    bl_idname = "pzss.area_import"
    bl_label = "Import area"

    def execute(self, context):
        wm = context.window_manager
        if _busy():
            self.report({'WARNING'}, "Still busy"); return {'CANCELLED'}
        path = wm.pzss_area_file
        if path in ("", "NONE") or not os.path.isfile(path):
            self.report({'ERROR'}, "Pick an export first (refresh the list)"); return {'CANCELLED'}
        try:
            data = area.read(path)
        except Exception as err:
            self.report({'ERROR'}, f"Can't read the export: {err}"); return {'CANCELLED'}
        name = os.path.splitext(os.path.basename(path))[0]
        z1, z2 = sorted((wm.pzss_area_z_from, wm.pzss_area_z_to))
        _status(f"{name}: loading the tile index (first time takes a while)")
        b = area_build.Builder(data, name, tuple(context.scene.cursor.location), z1, z2, _status,
                               fix_gaps=wm.pzss_area_fix_gaps, outside_only=wm.pzss_area_outside)
        steps = b.run()
        _JOB["busy"] = True

        def tick():
            try:
                msg = next(steps)
            except Exception as err:
                traceback.print_exc()
                msg = None
                _status(f"{name}: FAILED: {err}")
                _JOB["busy"] = False
                return None
            if msg is not None:
                _status(f"{name}: {msg}")
                return 0.01
            _JOB["busy"] = False
            for line in b.report():
                print("[PZ Scene Setup] Import area: " + line)
            _status(b.summary())
            return None
        bpy.app.timers.register(tick, first_interval=0.05)
        return {'FINISHED'}


def _scope(context):
    """Selected objects that came from an import, else every imported object in the scene."""
    sel = [o for o in context.selected_objects if o.get("pz_kind")]
    return sel or [o for o in context.scene.objects if o.get("pz_kind")]


def _area_scope(context):
    """Every piece of the imported area(s) the selection belongs to, else every imported piece: the View settings
    work on whole areas (one selected wall must not keep the rest of its area from changing)."""
    def area_of(ob):
        c = ob.users_collection[0].name if ob.users_collection else ""
        return c.rsplit(" Floor ", 1)[0] if " Floor " in c else None
    names = {area_of(o) for o in context.selected_objects if o.get("pz_kind")} - {None}
    objs = [o for o in context.scene.objects if o.get("pz_kind")]
    return [o for o in objs if area_of(o) in names] if names else objs


GAME_ROT =(math.radians(60), 0.0, math.radians(45))     # the game's view: from the south-east, 2:1 (30 deg down)


class PZSS_OT_game_view(bpy.types.Operator):
    """Look at the scene like the game: orthographic, from the south-east, 30 degrees down. Camera: add a render
camera with that view, aimed at the selection (or the 3D cursor)"""
    bl_idname = "pzss.game_view"
    bl_label = "Game view"
    camera: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'})

    def execute(self, context):
        rot = Euler(GAME_ROT)
        sel = [o for o in context.selected_objects if o.type == 'MESH']
        if sel:
            pts = [o.matrix_world.translation for o in sel]
            target = sum(pts, Vector()) / len(pts)
        else:
            target = context.scene.cursor.location.copy()
        if self.camera:
            cam = bpy.data.objects.new("PZ Game Camera", bpy.data.cameras.new("PZ Game Camera"))
            cam.data.type = 'ORTHO'
            cam.data.ortho_scale = 30
            cam.data.clip_end = 500
            cam.rotation_euler = rot
            cam.location = target - (rot.to_matrix() @ Vector((0, 0, -1))) * 80
            context.scene.collection.objects.link(cam)
            context.scene.camera = cam
            _status("Game camera added and set as the scene camera (numpad 0 to look through it)")
            return {'FINISHED'}
        r3d = context.space_data.region_3d if context.space_data and context.space_data.type == 'VIEW_3D' else None
        if not r3d:
            self.report({'ERROR'}, "Use this from the 3D viewport's sidebar"); return {'CANCELLED'}
        r3d.view_perspective = 'ORTHO'
        r3d.view_rotation = rot.to_quaternion()
        r3d.view_location = target
        return {'FINISHED'}


class PZSS_OT_walls(bpy.types.Operator):
    """Apply the Walls setting, roofs and top floor to the imported area(s) (selected objects, or all of them)"""
    bl_idname = "pzss.walls"
    bl_label = "Apply walls"

    def execute(self, context):
        wm = context.window_manager
        n = area_build.apply_walls(_area_scope(context), wm.pzss_walls_mode, wm.pzss_show_roofs, wm.pzss_top_floor,
                                   wm.pzss_shade, wm.pzss_lights, wm.pzss_light_strength)
        _status(f"Walls {wm.pzss_walls_mode.lower()}: {n} pieces updated")
        return {'FINISHED'}


def _walls_changed(self, context):
    bpy.ops.pzss.walls()


class PZSS_Row(bpy.types.PropertyGroup):
    info: bpy.props.StringProperty()
    use: bpy.props.BoolProperty(default=True)


class PZSS_OT_wall_fix(bpy.types.Operator):
    """Find: list the wall pieces imported without the gap fix (selected objects, or all). Fix: crop the ticked ones to
their wall's art and stretch it to the full tile, for every copy"""
    bl_idname = "pzss.wall_fix"
    bl_label = "Wall fix"
    action: bpy.props.EnumProperty(items=[("FIND", "Find", ""), ("FIX", "Fix", "")])

    def execute(self, context):
        wm = context.window_manager
        objs = _scope(context)
        if self.action == "FIND":
            wm.pzss_wallfix.clear()
            for sprite, n in sorted(area_build.unfixed(objs).items()):
                r = wm.pzss_wallfix.add()
                r.name, r.info = sprite, f"{n}x"
            _status(f"Wall fix: {len(wm.pzss_wallfix)} wall piece(s) can be fixed" if len(wm.pzss_wallfix)
                    else "Wall fix: nothing to fix (imported with Fix wall gaps on)")
            return {'FINISHED'}
        todo = {r.name for r in wm.pzss_wallfix if r.use}
        n = area_build.fix_walls(objs, todo, [o for o in context.scene.objects if o.get("pz_kind") == "edge"])
        wm.pzss_wallfix.clear()
        _status(f"Wall fix: {n} piece(s) fixed")
        return {'FINISHED'}


class PZSS_OT_lib_check(bpy.types.Operator):
    """Check: compare the imported pieces (selected objects, or all) with the PZ Assets library. Add: save the ticked
missing pieces into the library"""
    bl_idname = "pzss.lib_check"
    bl_label = "Library check"
    action: bpy.props.EnumProperty(items=[("CHECK", "Check", ""), ("ADD", "Add", "")])

    def execute(self, context):
        wm = context.window_manager
        objs = _scope(context)
        if self.action == "CHECK":
            rows = area_build.library_status(objs)
            wm.pzss_libmiss.clear()
            for key, kind, n, has in rows:
                if not has:
                    r = wm.pzss_libmiss.add()
                    r.name, r.info = key, f"{kind}, {n}x"
            have = sum(1 for r in rows if r[3])
            _status(f"Library check: {len(rows)} different pieces in {len(objs)} objects - {have} in the library, "
                    f"{len(rows) - have} missing")
            return {'FINISHED'}
        keys = [r.name for r in wm.pzss_libmiss if r.use]
        try:
            n = area_build.add_to_library(keys, objs)
        except Exception as err:
            traceback.print_exc()
            self.report({'ERROR'}, f"Library: {err}"); return {'CANCELLED'}
        wm.pzss_libmiss.clear()
        _status(f"Library: {n} piece(s) added")
        return {'FINISHED'}


class PZSS_PT_area(bpy.types.Panel):
    bl_label = "Import area"
    bl_idname = "PZSS_PT_area"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "PZ Scene Setup"
    bl_order = 3
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        wm, lay = context.window_manager, self.layout
        col = lay.column(align=True)
        col.label(text="Export in-game with FMG PZ2Blender Area Export", icon='INFO')
        col.prop(wm, "pzss_area_src", text="")
        if wm.pzss_area_src == "SFTP":
            col.prop(wm, "pzss_area_profile", text="")
            col.operator("pzss.area_fetch", text="Download exports", icon='IMPORT')
        row = col.row(align=True)
        row.prop(wm, "pzss_area_file", text="")
        row.operator("pzss.area_list", text="", icon='FILE_REFRESH')
        row = lay.row(align=True)
        row.prop(wm, "pzss_area_z_from", text="Floors")
        row.prop(wm, "pzss_area_z_to", text="to")
        big = lay.column()
        big.scale_y = 1.3
        big.operator("pzss.area_import", text="Import at the 3D cursor", icon='OUTLINER_COLLECTION')
        row = lay.row(align=True)
        row.prop(wm, "pzss_area_fix_gaps")
        row.prop(wm, "pzss_area_outside")
        if wm.pzss_area_status:
            lay.box().label(text=wm.pzss_area_status, icon='TIME' if _busy() else 'INFO')

        box = lay.box()
        box.label(text="View", icon='VIEW_CAMERA')
        row = box.row(align=True)
        row.operator("pzss.game_view", text="Game view", icon='VIEW_ORTHO').camera = False
        row.operator("pzss.game_view", text="Add game camera", icon='CAMERA_DATA').camera = True
        box.prop(wm, "pzss_walls_mode", expand=True)
        row = box.row(align=True)
        row.prop(wm, "pzss_show_roofs")
        row.prop(wm, "pzss_top_floor")
        box.prop(wm, "pzss_shade")
        row = box.row(align=True)
        row.prop(wm, "pzss_lights", text="")
        row.prop(wm, "pzss_light_strength")
        box.label(text="Works on the selected area(s), or every imported area", icon='INFO')

        box = lay.box()
        row = box.row()
        row.label(text="Wall fix", icon='MOD_EDGESPLIT')
        row.operator("pzss.wall_fix", text="Find").action = "FIND"
        for r in wm.pzss_wallfix:
            rr = box.row(align=True)
            rr.prop(r, "use", text=r.name)
            rr.label(text=r.info)
        if len(wm.pzss_wallfix):
            box.operator("pzss.wall_fix", text=f"Fix {sum(r.use for r in wm.pzss_wallfix)} ticked").action = "FIX"

        box = lay.box()
        row = box.row()
        row.label(text="Library check", icon='ASSET_MANAGER')
        row.operator("pzss.lib_check", text="Check").action = "CHECK"
        for r in list(wm.pzss_libmiss)[:40]:
            rr = box.row(align=True)
            rr.prop(r, "use", text=r.name)
            rr.label(text=r.info)
        if len(wm.pzss_libmiss) > 40:
            box.label(text=f"... and {len(wm.pzss_libmiss) - 40} more (all ticked)")
        if len(wm.pzss_libmiss):
            box.operator("pzss.lib_check", text=f"Add {sum(r.use for r in wm.pzss_libmiss)} missing to the library",
                         icon='ADD').action = "ADD"


CLASSES = (PZSS_Row, PZSS_OT_area_list, PZSS_OT_area_fetch, PZSS_OT_area_import, PZSS_OT_game_view, PZSS_OT_walls,
           PZSS_OT_wall_fix, PZSS_OT_lib_check, PZSS_PT_area)
WM_PROPS = ("pzss_area_src", "pzss_area_profile", "pzss_area_file", "pzss_area_z_from", "pzss_area_z_to",
            "pzss_area_status", "pzss_area_fix_gaps", "pzss_walls_mode", "pzss_show_roofs", "pzss_top_floor",
            "pzss_wallfix", "pzss_libmiss", "pzss_area_outside", "pzss_shade", "pzss_lights", "pzss_light_strength")


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    wm = bpy.types.WindowManager
    wm.pzss_area_src = bpy.props.EnumProperty(name="Exports from", items=[
        ("LOCAL", "This PC (single player / hosted)", "Zomboid/Lua/FMGPZ2Blender on this PC"),
        ("SFTP", "Dedicated server (SFTP)", "Download the server's exports first")], default="LOCAL",
        update=_src_changed)
    wm.pzss_area_profile = bpy.props.EnumProperty(name="Server", items=_profile_items, update=_src_changed)
    wm.pzss_area_file = bpy.props.EnumProperty(name="Export", items=_file_items)
    wm.pzss_area_z_from = bpy.props.IntProperty(name="Floors from", default=-32, min=-32, max=31)
    wm.pzss_area_z_to = bpy.props.IntProperty(name="Floors to", default=31, min=-32, max=31)
    wm.pzss_area_status = bpy.props.StringProperty()
    wm.pzss_area_fix_gaps = bpy.props.BoolProperty(
        name="Fix wall gaps", default=True,
        description="Crop every wall panel to its wall's art and stretch it to the full tile, so walls meet without gaps")
    wm.pzss_walls_mode = bpy.props.EnumProperty(name="Walls", items=[
        ("FULL", "Full", "Every wall at full height (outside shots)"),
        ("CUT", "Cutaway", "Lower the walls between the camera (south-east) and a room, like the game"),
        ("DOWN", "Down", "Every wall lowered")], default="FULL", update=_walls_changed,
        description="Applies to the top floor in view (Top floor); floors below keep their full walls, like the game")
    wm.pzss_show_roofs = bpy.props.BoolProperty(name="Roofs", default=True, update=_walls_changed)
    wm.pzss_top_floor = bpy.props.IntProperty(name="Top floor", default=31, min=-32, max=31, update=_walls_changed,
                                              description="Hide every floor above this one")
    wm.pzss_area_outside = bpy.props.BoolProperty(
        name="Outside only", default=False,
        description="Leave out what is inside the buildings (furniture, fixtures, room-side decorations, items); "
                    "walls, doors, windows, floors, roofs and lights stay. For outside shots: faster, lighter scenes")
    wm.pzss_shade = bpy.props.BoolProperty(
        name="Hidden floors still shade", default=True, update=_walls_changed,
        description="Upper floors and roofs taken out of view still cast their shadow, so rooms below stay lit like "
                    "rooms (ceilings keep covering them). Off: they are gone, light falls straight in")
    wm.pzss_lights = bpy.props.EnumProperty(name="Lights", items=[
        ("GAME", "Lights as in game", "Lights that are switched on and have power in the export"),
        ("ALL", "All lights on", "Every lamp, room light and street light on"),
        ("NONE", "Lights off", "No game lights")], default="GAME", update=_walls_changed)
    wm.pzss_light_strength = bpy.props.FloatProperty(name="Strength", default=1.0, min=0.0, soft_max=10.0,
                                                     update=_walls_changed,
                                                     description="Brightness of every imported game light")
    wm.pzss_wallfix = bpy.props.CollectionProperty(type=PZSS_Row)
    wm.pzss_libmiss = bpy.props.CollectionProperty(type=PZSS_Row)


def unregister():
    wm = bpy.types.WindowManager
    for p in WM_PROPS:
        if hasattr(wm, p):
            delattr(wm, p)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
