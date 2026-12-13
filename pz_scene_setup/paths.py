"""Find Project Zomboid's game folder and its Steam Workshop folder (Steam registry + libraryfolders.vdf)."""
import os
import re

PZ_APP = "108600"


def _steam_root():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return winreg.QueryValueEx(k, "SteamPath")[0]
    except Exception:
        for p in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam",
                  os.path.expanduser("~/.steam/steam"), os.path.expanduser("~/Library/Application Support/Steam")):
            if os.path.isdir(p):
                return p
    return None


def steam_libraries():
    root = _steam_root()
    if not root:
        return []
    libs = [os.path.normpath(root)]
    vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
    try:
        text = open(vdf, encoding="utf-8", errors="replace").read()
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            p = os.path.normpath(m.group(1).replace("\\\\", "\\"))
            if p not in libs:
                libs.append(p)
    except OSError:
        pass
    return libs


def detect_game_dir():
    """The ProjectZomboid install folder (holds media/), or ''."""
    for lib in steam_libraries():
        p = os.path.join(lib, "steamapps", "common", "ProjectZomboid")
        if os.path.isdir(os.path.join(p, "media")):
            return p
    return ""


def detect_workshop_dir():
    """steamapps/workshop/content/108600 (every subscribed PZ Workshop item), or ''."""
    for lib in steam_libraries():
        p = os.path.join(lib, "steamapps", "workshop", "content", PZ_APP)
        if os.path.isdir(p):
            return p
    return ""


def zomboid_user_dir():
    """The game's user folder (Saves, Server, db)."""
    return os.path.join(os.path.expanduser("~"), "Zomboid")

