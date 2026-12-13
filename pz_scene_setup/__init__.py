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

from . import builder, fetch, library, paths, ui_area, ui_assets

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
    return p or os.path.join(library.documents_dir(), "PZ Scene Setup", "cast")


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
    library_dir: bpy.props.StringProperty(name="Asset library folder", subtype='DIR_PATH', default="",
                                          description="The shared PZ Assets library (all projects). "
                                                      "Empty = Documents/PZ Scene Setup/library")
    beard_forward: bpy.props.FloatProperty(name="Beard forward (cm)", default=1.1, min=-5.0, max=5.0, precision=2,
                                           description="New beards are moved this far forward (cm on a 1.75 m character) "
                                                       "so they sit on the face instead of cutting into it")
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
        col.prop(self, "library_dir")
        col.label(text="In use: " + (bpy.path.abspath(self.library_dir) or
                                     os.path.join(library.documents_dir(), "PZ Scene Setup", "library")))
        col.prop(self, "beard_forward")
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


class PZSS_Target(bpy.types.PropertyGroup):
    with_: bpy.props.EnumProperty(name="Replace with", items=lambda self, context: _target_items(self, context),
                                  description="Keep this scene character, or replace it with a ticked character")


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


def _scene_rigs(scene):
    return sorted((o for o in scene.objects if o.type == 'ARMATURE' and o.name.endswith("_Rig")),
                  key=lambda o: o.name.lower())


_TARGET_ITEMS = []


def _target_items(self, context):
    """Choices for one scene character: keep it, or a ticked character from the fetched source."""
    wm = context.window_manager
    _TARGET_ITEMS[:] = [("KEEP", "Keep", "Leave this character as it is")] + \
        [(c.name, c.name, f"Replace with {c.character}") for c in wm.pzss_chars if c.use]
    return _TARGET_ITEMS


def _sync_targets(context):
    """The Replace list = the characters in the scene (choices of characters still there are kept)."""
    wm = context.window_manager
    rigs = [r.name for r in _scene_rigs(context.scene)]
    for i in reversed(range(len(wm.pzss_targets))):
        if wm.pzss_targets[i].name not in rigs:
            wm.pzss_targets.remove(i)
    have = {t.name for t in wm.pzss_targets}
    for r in rigs:
        if r not in have:
            wm.pzss_targets.add().name = r


def _mode_changed(self, context):
    if context.window_manager.pzss_build_mode == "REPLACE":
        _sync_targets(context)


def _free_name(scene, key):
    """Key, or Key_2, Key_3... when a character with that name is already in the scene."""
    name, n = key, 1
    while scene.objects.get(name + "_Rig") or bpy.data.collections.get("CH_" + name):
        n += 1
        name = f"{key}_{n}"
    return name


def _delete_character(rig):
    """Remove a character: its rig, everything parented to it, and its CH_ collection once empty."""
    objs = [rig] + list(rig.children_recursive)
    colls = {c for o in objs for c in o.users_collection if c.name.startswith("CH_")}
    for o in objs:
        bpy.data.objects.remove(o, do_unlink=True)
    for c in colls:
        if not c.objects and not c.children:
            bpy.data.collections.remove(c)


def _parent_collections(coll):
    found = [c for c in bpy.data.collections if coll.name in c.children]
    return found + [s.collection for s in bpy.data.scenes if coll.name in s.collection.children]


def _build_all(res, plan):
    """plan: ("ADD", [keys]) -> new characters in a row at the 3D cursor;
    ("REPLACE", [(scene rig name, key)]) -> each scene character is deleted and the new one takes its place, size,
    collection and clip."""
    wm, scene = bpy.context.window_manager, bpy.context.scene
    mode, jobs = plan
    cur = scene.cursor.location.copy()
    built, failed = [], []
    wm.progress_begin(0, len(jobs))
    for i, job in enumerate(jobs):
        key = job if mode == "ADD" else job[1]
        if key not in res["resolved"]:
            failed.append(key)
            continue
        old = scene.objects.get(job[0]) if mode == "REPLACE" else None
        keep = None
        if old:
            ad = old.animation_data
            coll = next((c for c in old.users_collection if c.name.startswith("CH_")), None)
            keep = {"loc": old.location.copy(), "rot": old.rotation_euler.copy(), "mode": old.rotation_mode,
                    "scale": old.scale.copy(), "parent": old.parent,
                    "action": ad.action if ad else None,
                    "slot": getattr(ad, "action_slot", None) if ad else None,
                    "colls": _parent_collections(coll) if coll else [], "old": old.name[:-4]}
            if keep["action"]:
                keep["action"].use_fake_user = True          # survives the delete below
            _delete_character(old)
        name = _free_name(scene, key)
        wm.pzss_status = f"Build: {name} ({i + 1}/{len(jobs)})"
        print(f"[PZ Scene Setup] Build: {name}" + (f" (replaces {keep['old']})" if keep else ""))
        off = (cur.x + len(built) * wm.pzss_spacing, cur.y, cur.z)
        rep = builder.build(res["resolved"][key], offset=off, scale=wm.pzss_scale, name=name,
                            beard_forward=_prefs().beard_forward / 180.0)     # cm at 1.8 scale -> game units
        rig = scene.objects.get(rep["rig"])
        if keep and rig:
            rig.rotation_mode = keep["mode"]
            rig.location, rig.rotation_euler, rig.scale = keep["loc"], keep["rot"], keep["scale"]
            if keep["parent"]:
                rig.parent = keep["parent"]
            new_coll = bpy.data.collections.get(rep["collection"])
            if keep["colls"] and new_coll and scene.collection not in keep["colls"]:
                for c in keep["colls"]:
                    if new_coll.name not in c.children:
                        c.children.link(new_coll)
                if new_coll.name in scene.collection.children:
                    scene.collection.children.unlink(new_coll)
            act = keep["action"]
            if act:
                rig.animation_data_create()
                rig.animation_data.action = act
                if keep["slot"] is not None and hasattr(rig.animation_data, "action_slot"):
                    try:
                        rig.animation_data.action_slot = keep["slot"]
                    except Exception:
                        pass
                act.use_fake_user = False
        miss = res["counts"].get(key, {}).get("missing", 0)
        built.append(name + (f" (replaced {keep['old']})" if keep else "") + (f" ({miss} missing)" if miss else ""))
        wm.progress_update(i + 1)
    wm.progress_end()
    _sync_targets(bpy.context)
    msg = f"Build: {len(built)} built" + (f": {', '.join(built)}" if built else "")
    unread = sorted(set(failed) | set(res.get("unreadable") or []))
    if unread:
        msg += f"; could not read the save data of: {', '.join(unread)}"
    if res.get("missingMods"):
        msg += f"; mods not downloaded: {', '.join(res['missingMods'][:5])}"
    wm.pzss_status = msg
    print("[PZ Scene Setup] " + msg)
    _undo_step("PZ Scene Setup: " + ("add" if mode == "ADD" else "replace") + " characters")


def _undo_step(label):
    """The build runs after the button's own undo step, so add one: Ctrl+Z then takes the whole build back."""
    try:
        win = bpy.context.window_manager.windows[0]
        with bpy.context.temp_override(window=win):
            bpy.ops.ed.undo_push(message=label)
    except Exception:
        pass


class PZSS_OT_targets(bpy.types.Operator):
    """Replace list: set every (or every selected) scene character to one ticked character, clear, or re-read the scene"""
    bl_idname = "pzss.targets"
    bl_label = "Replace list"
    action: bpy.props.EnumProperty(items=[("ALL", "All", ""), ("SELECTED", "Selected", ""), ("CLEAR", "Clear", ""),
                                          ("REFRESH", "Refresh", "")])

    def execute(self, context):
        wm = context.window_manager
        _sync_targets(context)
        if self.action == "REFRESH":
            return {'FINISHED'}
        pick = "KEEP" if self.action == "CLEAR" else wm.pzss_fill
        if pick in ("", "KEEP") and self.action != "CLEAR":
            self.report({'ERROR'}, "Tick a character in the list above first"); return {'CANCELLED'}
        chosen = None
        if self.action == "SELECTED":
            chosen = set()
            for o in context.selected_objects:          # a selected body or clothing piece counts for its rig
                r = o if o.type == 'ARMATURE' else o.find_armature() or o.parent
                if r and r.name.endswith("_Rig"):
                    chosen.add(r.name)
            if not chosen:
                self.report({'ERROR'}, "Select characters in the viewport first"); return {'CANCELLED'}
        n = 0
        for t in wm.pzss_targets:
            if chosen is None or t.name in chosen:
                t.with_ = pick
                n += 1
        self.report({'INFO'}, f"{n} character(s) set to {pick if pick != 'KEEP' else 'keep'}")
        return {'FINISHED'}


class PZSS_OT_build(bpy.types.Operator):
    """Add: build the ticked characters at the 3D cursor, in a row along X.
Replace: each scene character given a replacement is deleted, and the new one takes its place, size, collection and clip"""
    bl_idname = "pzss.build"
    bl_label = "Build"

    def execute(self, context):
        wm = context.window_manager
        if _busy():
            self.report({'WARNING'}, "Still busy: " + _JOB["label"]); return {'CANCELLED'}
        if not wm.pzss_folder:
            self.report({'ERROR'}, "Fetch a source first"); return {'CANCELLED'}
        if wm.pzss_build_mode == "ADD":
            keys = [c.name for c in wm.pzss_chars if c.use]
            plan = ("ADD", keys)
            if not keys:
                self.report({'ERROR'}, "Tick at least one character"); return {'CANCELLED'}
        else:
            _sync_targets(context)
            pairs = [(t.name, t.with_) for t in wm.pzss_targets if t.with_ not in ("", "KEEP")]
            plan = ("REPLACE", pairs)
            keys = sorted({k for _, k in pairs})
            if not pairs:
                self.report({'ERROR'}, "Choose a replacement for at least one scene character"); return {'CANCELLED'}
        if not builder.has_x_importer():
            self.report({'ERROR'}, "Install the 'DirectX X Format' importer first (Get Extensions > search DirectX)")
            return {'CANCELLED'}
        gd, wd, folder = game_dir(), workshop_dir(), wm.pzss_folder
        if not gd:
            self.report({'ERROR'}, "Project Zomboid folder not found: set it in the add-on preferences"); return {'CANCELLED'}
        _run(f"Read looks ({len(keys)})", lambda log: fetch.looks(folder, keys, gd, wd, log),
             lambda res: _build_all(res, plan))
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
            col.label(text="3. Build")
            col.prop(wm, "pzss_build_mode", expand=True)
            if wm.pzss_build_mode == "ADD":
                row = col.row(align=True)
                row.prop(wm, "pzss_scale")
                row.prop(wm, "pzss_spacing")
                big = lay.column()
                big.scale_y = 1.3
                n = sum(c.use for c in wm.pzss_chars)
                big.operator("pzss.build", text=f"Add {n} ticked at the 3D cursor", icon='OUTLINER_OB_ARMATURE')
            else:
                box = lay.box()
                row = box.row(align=True)
                row.prop(wm, "pzss_fill", text="")
                row.operator("pzss.targets", text="All").action = "ALL"
                row.operator("pzss.targets", text="Selected").action = "SELECTED"
                row.operator("pzss.targets", text="", icon='X').action = "CLEAR"
                row.operator("pzss.targets", text="", icon='FILE_REFRESH').action = "REFRESH"
                if not len(wm.pzss_targets):
                    box.label(text="No characters in the scene (press refresh)", icon='INFO')
                for t in wm.pzss_targets:
                    r = box.row(align=True)
                    r.label(text=t.name[:-4], icon='OUTLINER_OB_ARMATURE')
                    r.prop(t, "with_", text="")
                n = sum(t.with_ not in ("", "KEEP") for t in wm.pzss_targets)
                big = lay.column()
                big.scale_y = 1.3
                big.operator("pzss.build", text=f"Replace {n} character(s)", icon='FILE_REFRESH')
                lay.label(text="Old characters are deleted; new ones keep their spot, size and clip", icon='INFO')


CLASSES = (PZSS_Profile, PZSS_UL_profiles, PZSS_OT_profile_add, PZSS_OT_profile_remove, PZSS_OT_profile_import,
           PZSS_Prefs, PZSS_Char, PZSS_Target, PZSS_OT_sources, PZSS_OT_fetch, PZSS_OT_tick_all, PZSS_OT_targets,
           PZSS_OT_build, PZSS_PT_get)
WM_PROPS = ("pzss_src_kind", "pzss_src_id", "pzss_chars", "pzss_folder", "pzss_status", "pzss_scale", "pzss_spacing",
            "pzss_build_mode", "pzss_targets", "pzss_fill")


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    ui_assets.register()
    ui_area.register()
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
    wm.pzss_build_mode = bpy.props.EnumProperty(name="Build", items=[
        ("ADD", "Add new", "Build the ticked characters at the 3D cursor"),
        ("REPLACE", "Replace in scene", "Swap characters already in the scene for ticked ones")], default="ADD",
        update=_mode_changed)
    wm.pzss_targets = bpy.props.CollectionProperty(type=PZSS_Target)
    wm.pzss_fill = bpy.props.EnumProperty(name="Set to", items=_target_items,
                                          description="The ticked character to put in with All / Selected")


def unregister():
    wm = bpy.types.WindowManager
    for p in WM_PROPS:
        if hasattr(wm, p):
            delattr(wm, p)
    ui_area.unregister()
    ui_assets.unregister()
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
