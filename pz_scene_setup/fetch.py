"""Get characters from a single-player save, a server hosted from this PC, or a dedicated server (SFTP).

Read-only on every source: files are copied into <cast folder>/<source folder>/ and only the copies are read.
Plain Python (no bpy) so it can run in a background thread; progress goes through log(msg).

Sources:
  sp    <mode>/<save>  ~/Zomboid/Saves/<mode>/<save>/players.db + mods.txt (mod list)
  host  <server>       ~/Zomboid/Saves/Multiplayer/<server>/players.db + ~/Zomboid/Server/<server>.ini + ~/Zomboid/db/<server>.db
  sftp  <profile>      <zomboid dir>/Saves/Multiplayer/<srv>/players.db, Server/<srv>.ini, db/<srv>.db over SFTP
"""
import datetime
import json
import os
import re
import shutil
import sqlite3

from . import looks as read_looks
from . import resolve as resolve_cast
from .paths import zomboid_user_dir

ADMIN_ROLE = 7


def _stamp(path):
    return datetime.datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")


def _char_names(db):
    try:
        return [r[1].strip() for r in read_looks.player_rows(db)]
    except Exception:
        return []


def sources(profiles):
    """Every source found: SP saves (newest first), hosted servers, and the SFTP profiles given (list of dicts)."""
    zomboid = zomboid_user_dir()
    out = []
    saves = os.path.join(zomboid, "Saves")
    sp = []
    for mode in (os.listdir(saves) if os.path.isdir(saves) else []):
        if mode == "Multiplayer" or not os.path.isdir(os.path.join(saves, mode)):
            continue
        for save in os.listdir(os.path.join(saves, mode)):
            db = os.path.join(saves, mode, save, "players.db")
            if os.path.isfile(db) and not save.endswith("_crash"):
                sp.append((os.path.getmtime(db), mode, save, db))
    for _, mode, save, db in sorted(sp, reverse=True):
        names = _char_names(db)
        out.append({"kind": "sp", "id": f"{mode}/{save}",
                    "label": f"{mode} / {save} - {', '.join(names) or 'no character'}",
                    "detail": f"last saved {_stamp(db)}"})
    mp = os.path.join(saves, "Multiplayer")
    for name in sorted(os.listdir(mp) if os.path.isdir(mp) else []):
        db = os.path.join(mp, name, "players.db")
        if os.path.isfile(db) and os.path.isfile(os.path.join(zomboid, "Server", name + ".ini")):
            out.append({"kind": "host", "id": name, "label": f"{name} - {len(_char_names(db))} character(s)",
                        "detail": f"last saved {_stamp(db)}"})
    for p in profiles:
        out.append({"kind": "sftp", "id": p["name"], "label": p["name"],
                    "detail": f"{p['host']}:{p['port']}, server name {p.get('server') or 'Zomboid'}"})
    return out


def folder_name(kind, ident):
    base = {"sp": "SP_", "host": "Host_", "sftp": "Server_"}[kind] + ident.replace("/", "_")
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", base)


def _copy(src, dst_dir, name, log):
    if src and os.path.isfile(src):
        dst = os.path.join(dst_dir, name or os.path.basename(src))
        if os.path.normcase(os.path.abspath(src)) != os.path.normcase(os.path.abspath(dst)):
            shutil.copy2(src, dst)
        log(f"copied {os.path.basename(src).replace('_download_', '')} ({os.path.getsize(dst) / 1024:.0f} KB)")
        return os.path.basename(dst)
    return None


def fetch(kind, ident, cast_root, log, profile=None, password=None, known_hosts=None):
    zomboid = zomboid_user_dir()
    folder = os.path.join(cast_root, folder_name(kind, ident))
    os.makedirs(folder, exist_ok=True)
    if kind == "sp":
        save = os.path.join(zomboid, "Saves", *ident.split("/"))
        files = {"players": os.path.join(save, "players.db"), "mods": os.path.join(save, "mods.txt"), "roles": None}
    elif kind == "host":
        files = {"players": os.path.join(zomboid, "Saves", "Multiplayer", ident, "players.db"),
                 "mods": os.path.join(zomboid, "Server", ident + ".ini"),
                 "roles": os.path.join(zomboid, "db", ident + ".db")}
    elif kind == "sftp":
        from . import sftp
        files = sftp.download(profile, password, folder, known_hosts, log)
        password = None
    else:
        raise RuntimeError(f"unknown source kind {kind}")
    if not files.get("players") or not os.path.isfile(files["players"]):
        raise RuntimeError(f"no players.db at {files.get('players')}")
    mods_name = None
    if files.get("mods"):
        mods_name = os.path.basename(files["mods"]).replace("_download_", "")
    info = {"kind": kind, "id": ident, "fetched": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "players": _copy(files["players"], folder, "players.db", log),
            "mods": _copy(files["mods"], folder, mods_name, log),
            "roles": _copy(files["roles"], folder, "roles.db", log)}
    for f in os.listdir(folder):                    # SFTP downloads land as _download_*; the copies above keep them
        if f.startswith("_download_"):
            os.remove(os.path.join(folder, f))
    json.dump(info, open(os.path.join(folder, "source.json"), "w", encoding="utf-8"), indent=2)
    if kind != "sftp":
        log("tip: save and quit to the menu first so the copy holds the latest outfits")
    return folder


def _admins(folder):
    path = os.path.join(folder, "roles.db")
    if not os.path.isfile(path):
        return set()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return {read_looks.char_key(u) for u, r in con.execute("select username, role from whitelist") if r == ADMIN_ROLE and u}
    except sqlite3.Error:
        return set()
    finally:
        con.close()


def list_chars(folder):
    adm = _admins(folder)
    chars = []
    for key, name, dead, data in read_looks.player_rows(os.path.join(folder, "players.db")):
        try:
            desc, _, worn, _ = read_looks.parse_player(data, name)
            sex, n_worn = ("female" if desc["female"] else "male"), len(worn)
        except Exception:
            sex, n_worn = "?", -1
        chars.append({"key": key, "character": name.strip(), "dead": bool(dead), "admin": key in adm,
                      "sex": sex, "worn": n_worn})
    return chars


def looks(folder, keys, game_dir, workshop_dir, log):
    """Look recipes + resolved model/texture files for those character keys."""
    log(f"reading looks of {len(keys)} character(s)")
    for line in read_looks.write_looks(os.path.join(folder, "players.db"), folder, set(keys)):
        if line.startswith("==") or "FAILED" in line:
            log(line)
    info = json.load(open(os.path.join(folder, "source.json"), encoding="utf-8"))
    mods = os.path.join(folder, info["mods"]) if info.get("mods") else None
    resolve_cast.configure(game_dir, workshop_dir)
    log("finding model and texture files (game + mods; takes a few seconds)")
    res, missing_mods = resolve_cast.resolve_all(folder, mods, set(keys), log=lambda m: log(m.replace("[resolve] ", "")))
    return {"folder": folder, "resolved": {k: os.path.join(folder, k + ".resolved.json") for k in res},
            "counts": res, "missingMods": missing_mods, "unreadable": [k for k in keys if k not in res]}
