"""Area exports from the in-game mod "FMG PZ2Blender Area Export" (no bpy: runs in a background thread).

The mod writes <Zomboid>/Lua/FMGPZ2Blender/<name>.txt where the world runs: this PC for single player and a game
hosted from this PC, the server's Zomboid folder (PineHosting: .cache) for a dedicated server (fetched over SFTP).

File (FORMAT 1, tab separated): header lines FMGPZ2B/game/map/mods/area/columns, then
  O x y z sprite object type flags state room extras     (flags/state ","-separated, extras ";"-separated)
  V script x y z angleX angleY angleZ skin hue saturation value
  I item x y z [turn texture]   (turn in degrees, clothing texture variant or -1; mod 0.1.1+)
and a last line  end objects vehicles items missing zLow zHigh.
"""
import datetime
import os
import re

from .paths import zomboid_user_dir

FORMAT = 1
REL = "Lua/FMGPZ2Blender"


def local_dir():
    return os.path.join(zomboid_user_dir(), *REL.split("/"))


def server_dir(areas_root, profile_name):
    return os.path.join(areas_root, "Server_" + re.sub(r"[^A-Za-z0-9_.-]+", "_", profile_name))


def _peek(path):
    """(area text, end line found) from the header and last line, cheap."""
    area, ended = "", False
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f):
                if line.startswith("area\t"):
                    p = line.split("\t")
                    try:
                        x1, y1, x2, y2 = (int(v) for v in p[1:5])
                        area = f"{x2 - x1 + 1} x {y2 - y1 + 1} tiles at {x1},{y1}"
                    except ValueError:
                        pass
                if i > 8:
                    break
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 200))
            ended = b"\nend\t" in f.read()
    except OSError:
        pass
    return area, ended


def list_exports(folder):
    """[{file, name, label, detail}] for the .txt exports in folder, newest first."""
    out = []
    for fn in os.listdir(folder) if os.path.isdir(folder) else []:
        p = os.path.join(folder, fn)
        if not fn.endswith(".txt") or not os.path.isfile(p):
            continue
        area, ended = _peek(p)
        stamp = datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")
        out.append({"file": p, "name": fn[:-4], "time": os.path.getmtime(p),
                    "label": f"{fn[:-4]} - {area or '?'}" + ("" if ended else " (unfinished)"),
                    "detail": f"{stamp}, {os.path.getsize(p) / 1024:.0f} KB"})
    out.sort(key=lambda e: -e["time"])
    return out


def fetch_server(profile, password, areas_root, known_hosts, log):
    """Download the server's exports (read-only) into the areas folder; returns that folder."""
    from . import sftp
    folder = server_dir(areas_root, profile["name"])
    got = sftp.download_folder(profile, password, REL, folder, known_hosts, log)
    password = None
    log(f"{len(got)} export(s) downloaded")
    return folder


def _f(v):
    return float(v)


def read(path):
    """Parse an export. Returns dict: header {format, game, map, mods[], area (x1,y1,x2,y2,z1,z2)}, objects [dict],
    vehicles [dict], items [dict], lights [dict] (mod 0.1.2+), end (dict or None)."""
    head = {"mods": []}
    objects, vehicles, items, lights, end = [], [], [], [], None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.rstrip("\r\n").split("\t")
            tag = p[0]
            try:
                if tag == "O" and len(p) >= 11:
                    objects.append({"x": int(p[1]), "y": int(p[2]), "z": int(p[3]), "sprite": p[4], "object": p[5],
                                    "type": p[6], "flags": set(filter(None, p[7].split(","))),
                                    "state": set(filter(None, p[8].split(","))), "room": p[9],
                                    "extras": [e for e in p[10].split(";") if e]})
                elif tag == "V" and len(p) >= 12:
                    vehicles.append({"script": p[1], "x": _f(p[2]), "y": _f(p[3]), "z": _f(p[4]), "ax": _f(p[5]),
                                     "ay": _f(p[6]), "az": _f(p[7]), "skin": int(p[8]),
                                     "hsv": (_f(p[9]), _f(p[10]), _f(p[11]))})
                elif tag == "I" and len(p) >= 5:
                    items.append({"item": p[1], "x": _f(p[2]), "y": _f(p[3]), "z": _f(p[4]),
                                  "rot": _f(p[5]) if len(p) > 5 else 0.0,
                                  "tex": int(p[6]) if len(p) > 6 and p[6].lstrip("-").isdigit() else -1})
                elif tag == "L" and len(p) >= 16:
                    lights.append({"x": int(p[1]), "y": int(p[2]), "z": int(p[3]), "sprite": p[4], "on": p[5] == "1",
                                   "powered": p[6] == "1", "kind": p[7], "rgb": (_f(p[8]), _f(p[9]), _f(p[10])),
                                   "radius": int(p[11]), "lx": int(p[12]), "ly": int(p[13]), "lz": int(p[14]),
                                   "room": p[15]})
                elif tag == "FMGPZ2B":
                    head["format"] = int(p[1])
                elif tag in ("game", "map"):
                    head[tag] = p[1] if len(p) > 1 else ""
                elif tag == "mods":
                    head["mods"] = [m for m in (p[1] if len(p) > 1 else "").split(";") if m]
                elif tag == "area":
                    head["area"] = tuple(int(v) for v in p[1:7])
                elif tag == "end":
                    end = {"objects": int(p[1]), "vehicles": int(p[2]), "items": int(p[3]), "missing": int(p[4]),
                           "zLow": int(p[5]), "zHigh": int(p[6])}
            except (ValueError, IndexError):
                continue
    if head.get("format") != FORMAT:
        raise RuntimeError(f"not an area export this add-on can read (format {head.get('format')}, expected {FORMAT})")
    if "area" not in head:
        raise RuntimeError("the export has no area line")
    return {"header": head, "objects": objects, "vehicles": vehicles, "items": items, "lights": lights, "end": end}
