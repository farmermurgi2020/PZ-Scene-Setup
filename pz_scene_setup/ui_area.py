"""Import area panel: pick an export (this PC / hosted game, or downloaded from a dedicated server over SFTP),
choose floors, Import at the 3D cursor. The build runs a slice per timer tick so Blender stays usable."""
import os
import threading
import traceback

import bpy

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
        b = area_build.Builder(data, name, tuple(context.scene.cursor.location), z1, z2, _status)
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
        if wm.pzss_area_status:
            lay.box().label(text=wm.pzss_area_status, icon='TIME' if _busy() else 'INFO')


CLASSES = (PZSS_OT_area_list, PZSS_OT_area_fetch, PZSS_OT_area_import, PZSS_PT_area)
WM_PROPS = ("pzss_area_src", "pzss_area_profile", "pzss_area_file", "pzss_area_z_from", "pzss_area_z_to",
            "pzss_area_status")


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


def unregister():
    wm = bpy.types.WindowManager
    for p in WM_PROPS:
        if hasattr(wm, p):
            delattr(wm, p)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
