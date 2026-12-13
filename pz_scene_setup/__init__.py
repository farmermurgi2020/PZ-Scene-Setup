"""PZ Scene Setup - build Project Zomboid scenes in Blender.

Get characters: pick a source (single-player save, a server hosted from this PC, or a dedicated server over SFTP),
fetch its players.db (read-only; a copy goes to the cast folder), tick characters, Build at the 3D cursor.
Animation for the built characters is a separate add-on: PZ Character Animation.
"""
import json
import os
import threading
import traceback

import bpy

from . import builder, fetch, paths

_SOURCES = []       # from fetch.sources()
_SRC_ITEMS = []     # Blender needs dynamic enum items kept alive in Python
_JOB = {}           # the running background job: thread, lines, label


def _prefs():
    return bpy.context.preferences.addons[__package__].preferences


def game_dir():
    return bpy.path.abspath(_prefs().game_dir) or paths.detect_game_dir()


def workshop_dir():
    return bpy.path.abspath(_prefs().workshop_dir) or paths.detect_workshop_dir()


def cast_dir():
    p = bpy.path.abspath(_prefs().cast_dir)
    return p or os.path.join(os.path.expanduser("~"), "Documents", "PZ Scene Setup", "cast")


def _known_hosts():
    return os.path.join(bpy.utils.extension_path_user(__package__, path="", create=True), "known_hosts")


def _profiles():
    return [{"name": p.name, "host": p.host, "port": p.port, "username": p.username, "server": p.server,
             "zomboid_dir": p.zomboid_dir} for p in _prefs().profiles if p.name and p.host]


def _redraw():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _busy():
    return bool(_JOB.get("thread")) and _JOB["thread"].is_alive()


def _run(label, work, done):
    """Run work(log) in a background thread (no bpy inside); progress goes to the panel's status line,
    then done(result) runs in Blender's main thread."""
    wm = bpy.context.window_manager
    lines, box = [], {}

    def target():
        try:
            box["res"] = work(lines.append)
        except Exception as err:
            box["err"] = str(err)
            traceback.print_exc()

    th = threading.Thread(target=target, daemon=True)
    _JOB.update(thread=th, label=label)
    wm.pzss_status = f"{label}: started"
    print(f"[PZ Scene Setup] {label}: started")
    th.start()
    shown = [0]

    def tick():
        for l in lines[shown[0]:]:
            print(f"[PZ Scene Setup] {label}: {l}")
        shown[0] = len(lines)
        if lines:
            wm.pzss_status = f"{label}: {lines[-1]}"
        if th.is_alive():
            _redraw()
            return 0.3
        if "err" in box:
            wm.pzss_status = f"{label} FAILED: {box['err']}"
        else:
            try:
                done(box.get("res"))
            except Exception as err:            # keep the panel usable
                traceback.print_exc()
                wm.pzss_status = f"{label} FAILED: {err}"
        _redraw()
        return None

    bpy.app.timers.register(tick, first_interval=0.3)


# ---------------------------------------------------------------- preferences

class PZSS_Profile(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", description="Your name for this server")
    host: bpy.props.StringProperty(name="Host", description="SFTP host name or IP")
    port: bpy.props.IntProperty(name="Port", default=22, min=1, max=65535)
    username: bpy.props.StringProperty(name="Username", description="SFTP username (the password is asked each time)")
    server: bpy.props.StringProperty(name="Server name", default="Zomboid",
                                     description="The server's name: its Server/<name>.ini and Saves/Multiplayer/<name>")
    zomboid_dir: bpy.props.StringProperty(name="Zomboid folder", default="",
                                          description="Where the game's user data sits on the host (e.g. .cache). "
                                                      "Empty = look in .cache, Zomboid and the home folder")


class PZSS_UL_profiles(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        layout.label(text=item.name or "(no name)", icon='NETWORK_DRIVE')
        layout.label(text=f"{item.username}@{item.host}:{item.port}" if item.host else "")


class PZSS_OT_profile_add(bpy.types.Operator):
    """Add an SFTP server profile (no password is stored)"""
    bl_idname = "pzss.profile_add"
    bl_label = "Add server"

    def execute(self, context):
        p = _prefs()
        it = p.profiles.add()
        it.name = f"Server {len(p.profiles)}"
        p.profile_index = len(p.profiles) - 1
        return {'FINISHED'}


class PZSS_OT_profile_remove(bpy.types.Operator):
    """Remove the chosen SFTP server profile"""
    bl_idname = "pzss.profile_remove"
    bl_label = "Remove server"

    def execute(self, context):
        p = _prefs()
        if 0 <= p.profile_index < len(p.profiles):
            p.profiles.remove(p.profile_index)
            p.profile_index = max(0, p.profile_index - 1)
        return {'FINISHED'}


class PZSS_OT_profile_import(bpy.types.Operator):
    """Copy server profiles from a pz-sftp config.json (host, port, username, server name; it holds no passwords)"""
    bl_idname = "pzss.profile_import"
    bl_label = "Import pz-sftp profiles"
    filepath: bpy.props.StringProperty(subtype='FILE_PATH',
                                       default=os.path.join(os.path.expanduser("~"), ".pz-sftp", "config.json"))

    def execute(self, context):
        p = _prefs()
        try:
            cfg = json.load(open(self.filepath, encoding="utf-8")).get("profiles", {})
        except (OSError, ValueError) as err:
            self.report({'ERROR'}, f"can't read {self.filepath}: {err}")
            return {'CANCELLED'}
        have = {x.name for x in p.profiles}
        n = 0
        for name, c in cfg.items():
            if name in have:
                continue
            it = p.profiles.add()
            it.name, it.host, it.port, it.username = name, c.get("host", ""), int(c.get("port", 22)), c.get("username", "")
            it.server = c.get("server", "Zomboid")
            n += 1
        bpy.ops.wm.save_userpref()
        self.report({'INFO'}, f"{n} profile(s) imported")
        return {'FINISHED'}


class PZSS_Prefs(bpy.types.AddonPreferences):
    bl_idname = __package__
    game_dir: bpy.props.StringProperty(name="Project Zomboid folder", subtype='DIR_PATH', default="",
                                       description="The game's install folder (holds media). Empty = found through Steam")
    workshop_dir: bpy.props.StringProperty(name="Workshop folder", subtype='DIR_PATH', default="",
                                           description="steamapps/workshop/content/108600. Empty = found through Steam")
    cast_dir: bpy.props.StringProperty(name="Cast folder", subtype='DIR_PATH', default="",
                                       description="Where fetched saves and look recipes go. "
                                                   "Empty = Documents/PZ Scene Setup/cast")
    profiles: bpy.props.CollectionProperty(type=PZSS_Profile)
    profile_index: bpy.props.IntProperty()

    def draw(self, context):
        lay = self.layout
        col = lay.column()
        col.prop(self, "game_dir")
        col.label(text="In use: " + (game_dir() or "NOT FOUND - set it above"), icon='CHECKMARK' if game_dir() else 'ERROR')
        col.prop(self, "workshop_dir")
        col.label(text="In use: " + (workshop_dir() or "NOT FOUND - mods can't be read"),
                  icon='CHECKMARK' if workshop_dir() else 'ERROR')
        col.prop(self, "cast_dir")
        col.label(text="In use: " + cast_dir())
        if not builder.has_x_importer():
            col.label(text="Needs the 'DirectX X Format' importer: Get Extensions > search DirectX", icon='ERROR')
        box = lay.box()
        box.label(text="Dedicated servers (SFTP) - the password is asked each time and never saved", icon='LOCKED')
        row = box.row()
        row.template_list("PZSS_UL_profiles", "", self, "profiles", self, "profile_index", rows=3)
        sub = row.column(align=True)
        sub.operator("pzss.profile_add", text="", icon='ADD')
        sub.operator("pzss.profile_remove", text="", icon='REMOVE')
        sub.separator()
        sub.operator("pzss.profile_import", text="", icon='IMPORT')
        if 0 <= self.profile_index < len(self.profiles):
            p = self.profiles[self.profile_index]
            c = box.column(align=True)
            for k in ("name", "host", "port", "username", "server", "zomboid_dir"):
                c.prop(p, k)


# ---------------------------------------------------------------- Get characters

def _src_items(self, context):
    kind = context.window_manager.pzss_src_kind.lower()
    _SRC_ITEMS[:] = [(s["id"], s["label"], s["detail"]) for s in _SOURCES if s["kind"] == kind] or \
        [("NONE", "(press refresh)" if not _SOURCES else "(none found)", "")]
    return _SRC_ITEMS


def _kind_changed(self, context):
    items = _src_items(self, context)
    if items[0][0] != "NONE":
        context.window_manager.pzss_src_id = items[0][0]


def _fill_chars(res):
    wm = bpy.context.window_manager
    wm.pzss_folder = res["folder"]
    wm.pzss_chars.clear()
    for c in res["characters"]:
        it = wm.pzss_chars.add()
        it.name, it.character = c["key"], c["character"]
        tags = [c["sex"]] + (["dead - no clothes"] if c["dead"] else []) + (["admin"] if c["admin"] else [])
        it.info = ", ".join(tags) + (f", {c['worn']} worn" if c["worn"] >= 0 else ", unreadable")
        it.use = False


class PZSS_Char(bpy.types.PropertyGroup):
    character: bpy.props.StringProperty()
    info: bpy.props.StringProperty()
    use: bpy.props.BoolProperty(name="Use", default=False)


class PZSS_OT_sources(bpy.types.Operator):
    """Look for single-player saves, servers hosted from this PC, and your SFTP server profiles"""
    bl_idname = "pzss.sources"
    bl_label = "Find sources"

    def execute(self, context):
        if _busy():
            self.report({'WARNING'}, "Still busy: " + _JOB["label"]); return {'CANCELLED'}
        profiles = _profiles()

        def done(res):
            _SOURCES[:] = res
            wm = bpy.context.window_manager
            n = {k: sum(s["kind"] == k for s in res) for k in ("sp", "host", "sftp")}
            wm.pzss_status = f"Find sources: {n['sp']} single-player saves, {n['host']} hosted servers, {n['sftp']} SFTP servers"
            items = _src_items(None, bpy.context)
            if items and items[0][0] != "NONE":
                wm.pzss_src_id = items[0][0]
        _run("Find sources", lambda log: fetch.sources(profiles), done)
        return {'FINISHED'}


class PZSS_OT_fetch(bpy.types.Operator):
    """Copy the chosen source's players.db (and mod list) and list its characters. Read-only on the save/server.
SFTP: type the server password in the window that opens (used for this login only, never saved)"""
    bl_idname = "pzss.fetch"
    bl_label = "Fetch characters"
    password: bpy.props.StringProperty(name="Password", subtype='PASSWORD', options={'SKIP_SAVE'})

    def _check(self, context):
        wm = context.window_manager
        if _busy():
            return "Still busy: " + _JOB["label"]
        if wm.pzss_src_id in ("", "NONE"):
            return "Pick a source first (refresh the list)"
        return None

    def invoke(self, context, event):
        err = self._check(context)
        if err:
            self.report({'ERROR'}, err); return {'CANCELLED'}
        if context.window_manager.pzss_src_kind == "SFTP":
            return context.window_manager.invoke_props_dialog(self, title="Server password", confirm_text="Fetch")
        return self.execute(context)

    def draw(self, context):
        self.layout.label(text=f"Server: {context.window_manager.pzss_src_id}")
        self.layout.prop(self, "password")
        self.layout.label(text="Used for this login only; never saved", icon='LOCKED')

    def execute(self, context):
        wm = context.window_manager
        err = self._check(context)
        if err:
            self.report({'ERROR'}, err); return {'CANCELLED'}
        kind, ident, root = wm.pzss_src_kind.lower(), wm.pzss_src_id, cast_dir()
        password, self.password = self.password, ""
        profile, hosts = None, None
        if kind == "sftp":
            profile = next((p for p in _profiles() if p["name"] == ident), None)
            if not profile:
                self.report({'ERROR'}, "That server profile is gone; refresh the list"); return {'CANCELLED'}
            if not password:
                self.report({'ERROR'}, "No password typed"); return {'CANCELLED'}
            hosts = _known_hosts()

        def work(log):
            folder = fetch.fetch(kind, ident, root, log, profile=profile, password=password, known_hosts=hosts)
            return {"folder": folder, "characters": fetch.list_chars(folder)}

        def done(res):
            _fill_chars(res)
            bpy.context.window_manager.pzss_status = \
                f"Fetch: {len(res['characters'])} character(s) from {os.path.basename(res['folder'])}"
        _run("Fetch " + ident, work, done)
        return {'FINISHED'}


class PZSS_OT_tick_all(bpy.types.Operator):
    """Tick or untick every character in the list"""
    bl_idname = "pzss.tick_all"
    bl_label = "Tick all"
    on: bpy.props.BoolProperty(default=True)

    def execute(self, context):
        for c in context.window_manager.pzss_chars:
            c.use = self.on
        return {'FINISHED'}


def _remove_character(key):
    coll = bpy.data.collections.get("CH_" + key)
    if not coll:
        return
    for o in list(coll.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.collections.remove(coll)


def _build_all(res):
    wm, scene = bpy.context.window_manager, bpy.context.scene
    cur = scene.cursor.location
    built, skipped, n_new = [], [], 0
    keys = list(res["resolved"])
    wm.progress_begin(0, len(keys))
    for i, key in enumerate(keys):
        old = scene.objects.get(key + "_Rig")
        if old and not wm.pzss_replace:
            skipped.append(key)
            continue
        place = (tuple(old.location), tuple(old.rotation_euler)) if old else None
        if old:
            _remove_character(key)
        wm.pzss_status = f"Build: {key} ({i + 1}/{len(keys)})"
        print(f"[PZ Scene Setup] Build: {key}")
        off = place[0] if place else (cur.x + n_new * wm.pzss_spacing, cur.y, cur.z)
        builder.build(res["resolved"][key], offset=off, scale=wm.pzss_scale)
        rig = scene.objects.get(key + "_Rig")
        if place and rig:
            rig.rotation_euler = place[1]
        if not place:
            n_new += 1
        miss = res["counts"].get(key, {}).get("missing", 0)
        built.append(key + (" (replaced)" if place else "") + (f" ({miss} missing)" if miss else ""))
        wm.progress_update(i + 1)
    wm.progress_end()
    msg = f"Build: {len(built)} built" + (f": {', '.join(built)}" if built else "")
    if skipped:
        msg += f"; already in scene, skipped: {', '.join(skipped)}"
    if res.get("unreadable"):
        msg += f"; could not read the save data of: {', '.join(res['unreadable'])}"
    if res.get("missingMods"):
        msg += f"; mods not downloaded: {', '.join(res['missingMods'][:5])}"
    wm.pzss_status = msg
    print("[PZ Scene Setup] " + msg)


class PZSS_OT_build(bpy.types.Operator):
    """Read the ticked characters' looks, find their model and texture files, and build them at the 3D cursor
(in a row along X). Characters already in the scene are skipped unless Replace is on (then they keep their spot)"""
    bl_idname = "pzss.build"
    bl_label = "Build ticked characters"

    def execute(self, context):
        wm = context.window_manager
        if _busy():
            self.report({'WARNING'}, "Still busy: " + _JOB["label"]); return {'CANCELLED'}
        keys = [c.name for c in wm.pzss_chars if c.use]
        if not keys or not wm.pzss_folder:
            self.report({'ERROR'}, "Fetch a source and tick at least one character"); return {'CANCELLED'}
        if not builder.has_x_importer():
            self.report({'ERROR'}, "Install the 'DirectX X Format' importer first (Get Extensions > search DirectX)")
            return {'CANCELLED'}
        gd, wd, folder = game_dir(), workshop_dir(), wm.pzss_folder
        if not gd:
            self.report({'ERROR'}, "Project Zomboid folder not found: set it in the add-on preferences"); return {'CANCELLED'}
        _run(f"Read looks ({len(keys)})", lambda log: fetch.looks(folder, keys, gd, wd, log), _build_all)
        return {'FINISHED'}


class PZSS_PT_get(bpy.types.Panel):
    bl_label = "Get characters"
    bl_idname = "PZSS_PT_get"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "PZ Scene Setup"
    bl_order = 0

    def draw(self, context):
        wm, lay = context.window_manager, self.layout
        col = lay.column(align=True)
        col.label(text="1. Source")
        col.prop(wm, "pzss_src_kind", text="")
        row = col.row(align=True)
        row.prop(wm, "pzss_src_id", text="")
        row.operator("pzss.sources", text="", icon='FILE_REFRESH')
        if wm.pzss_src_kind == "SFTP":
            if not _profiles():
                col.label(text="Add your server in the add-on preferences", icon='PREFERENCES')
            col.label(text="A password window opens on Fetch", icon='LOCKED')
        else:
            col.label(text="Save and quit to the menu first for the latest outfits", icon='INFO')
        big = lay.column()
        big.scale_y = 1.3
        big.operator("pzss.fetch", text="Fetch characters", icon='IMPORT')
        if wm.pzss_status:
            box = lay.box()
            box.label(text=wm.pzss_status, icon='TIME' if _busy() else 'INFO')
        if len(wm.pzss_chars):
            box = lay.box()
            row = box.row()
            row.label(text=f"2. Characters - {os.path.basename(wm.pzss_folder)}")
            sub = row.row(align=True)
            sub.operator("pzss.tick_all", text="", icon='CHECKBOX_HLT').on = True
            sub.operator("pzss.tick_all", text="", icon='CHECKBOX_DEHLT').on = False
            for c in wm.pzss_chars:
                r = box.row(align=True)
                r.prop(c, "use", text=f"{c.name}  ({c.character})" if c.character != c.name else c.name)
                r.label(text=c.info)
            col = lay.column(align=True)
            col.label(text="3. Build at the 3D cursor")
            row = col.row(align=True)
            row.prop(wm, "pzss_scale")
            row.prop(wm, "pzss_spacing")
            col.prop(wm, "pzss_replace", text="Replace characters already in the scene")
            big = lay.column()
            big.scale_y = 1.3
            big.operator("pzss.build", text="Build ticked characters", icon='OUTLINER_OB_ARMATURE')


CLASSES = (PZSS_Profile, PZSS_UL_profiles, PZSS_OT_profile_add, PZSS_OT_profile_remove, PZSS_OT_profile_import,
           PZSS_Prefs, PZSS_Char, PZSS_OT_sources, PZSS_OT_fetch, PZSS_OT_tick_all, PZSS_OT_build, PZSS_PT_get)
WM_PROPS = ("pzss_src_kind", "pzss_src_id", "pzss_chars", "pzss_folder", "pzss_status", "pzss_scale", "pzss_spacing",
            "pzss_replace")


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    wm = bpy.types.WindowManager
    wm.pzss_src_kind = bpy.props.EnumProperty(name="Source", items=[
        ("SP", "Single-player save", "A save in your Zomboid/Saves folder"),
        ("HOST", "Server hosted from this PC", "A server started with Host in the game menu"),
        ("SFTP", "Dedicated server (SFTP)", "A rented server; add it in the add-on preferences")], default="SP",
        update=_kind_changed)
    wm.pzss_src_id = bpy.props.EnumProperty(name="Save / server", items=_src_items)
    wm.pzss_chars = bpy.props.CollectionProperty(type=PZSS_Char)
    wm.pzss_folder = bpy.props.StringProperty()
    wm.pzss_status = bpy.props.StringProperty()
    wm.pzss_scale = bpy.props.FloatProperty(name="Scale", default=1.8, min=0.1, max=10,
                                            description="1.8 = about 1.75 m tall on a set where 1 tile = 1 m")
    wm.pzss_spacing = bpy.props.FloatProperty(name="Spacing", default=1.0, min=0, max=20, unit='LENGTH',
                                              description="Distance between new characters along X")
    wm.pzss_replace = bpy.props.BoolProperty(name="Replace", default=False)


def unregister():
    wm = bpy.types.WindowManager
    for p in WM_PROPS:
        if hasattr(wm, p):
            delattr(wm, p)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
