"""Read-only SFTP download of a dedicated server's character files (paramiko, bundled as wheels).

The password is passed in from Blender's pop-up, used for the login only, and never stored or printed.
Host keys are trusted on first connect and kept in the add-on's user folder; a changed key aborts the download.
"""
import os
import posixpath

# folders the game's user data can sit in on a host: PineHosting and most panels start the server with
# -cachedir=.cache; a plain install uses Zomboid in the user's home
ZOMBOID_DIRS = (".cache", "Zomboid", "")


def _exists(sftp, path):
    try:
        sftp.stat(path)
        return True
    except OSError:
        return False


def _connect(profile, password, known_hosts, log):
    import paramiko
    client = paramiko.SSHClient()
    if os.path.isfile(known_hosts):
        client.load_host_keys(known_hosts)
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())   # new hosts only; changed keys still fail
    log(f"connecting to {profile['host']}:{profile['port']} as {profile['username']}")
    try:
        client.connect(profile["host"], port=int(profile["port"]), username=profile["username"], password=password,
                       look_for_keys=False, allow_agent=False, timeout=20)
    except paramiko.AuthenticationException:
        raise RuntimeError("login refused: wrong password or username")
    finally:
        password = None
    os.makedirs(os.path.dirname(known_hosts), exist_ok=True)
    client.save_host_keys(known_hosts)
    return client


def download_folder(profile, password, rel, out_dir, known_hosts, log, suffix=".txt"):
    """Copy every <suffix> file in <zomboid dir>/<rel> (e.g. Lua/FMGPZ2Blender) into out_dir. Read-only.
    Returns the local file names."""
    client = _connect(profile, password, known_hosts, log)
    password = None
    try:
        sftp = client.open_sftp()
        dirs = [profile["zomboid_dir"]] if profile.get("zomboid_dir") else list(ZOMBOID_DIRS)
        base = next((d for d in dirs if _exists(sftp, posixpath.join(d, rel))), None)
        if base is None:
            raise RuntimeError(f"no {rel} folder on the server (looked in: "
                               + ", ".join(d or "home folder" for d in dirs) + "). Export an area in-game first")
        folder = posixpath.join(base, rel)
        os.makedirs(out_dir, exist_ok=True)
        got = []
        for name in sorted(sftp.listdir(folder)):
            safe = os.path.basename(name)
            if not safe.endswith(suffix) or safe != name or safe.startswith("."):
                continue
            size = sftp.stat(posixpath.join(folder, name)).st_size
            log(f"downloading {name} ({size / 1024:.0f} KB)")
            sftp.get(posixpath.join(folder, name), os.path.join(out_dir, safe))
            got.append(safe)
        return got
    finally:
        client.close()


def download(profile, password, out_dir, known_hosts, log):
    """Copy players.db, the server .ini (mod list) and the server db (admin roles) into out_dir.
    profile: dict with host, port, username, server (server name, default Zomboid), zomboid_dir ('' = find it)."""
    import paramiko
    srv = profile.get("server") or "Zomboid"
    client = paramiko.SSHClient()
    if os.path.isfile(known_hosts):
        client.load_host_keys(known_hosts)
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())   # new hosts only; changed keys still fail
    log(f"connecting to {profile['host']}:{profile['port']} as {profile['username']}")
    try:
        client.connect(profile["host"], port=int(profile["port"]), username=profile["username"], password=password,
                       look_for_keys=False, allow_agent=False, timeout=20)
    except paramiko.AuthenticationException:
        raise RuntimeError("login refused: wrong password or username")
    finally:
        password = None
    try:
        os.makedirs(os.path.dirname(known_hosts), exist_ok=True)
        client.save_host_keys(known_hosts)
        sftp = client.open_sftp()
        dirs = [profile["zomboid_dir"]] if profile.get("zomboid_dir") else list(ZOMBOID_DIRS)
        base = next((d for d in dirs if _exists(sftp, posixpath.join(d, "Saves", "Multiplayer", srv, "players.db"))), None)
        if base is None:
            raise RuntimeError(f"no Saves/Multiplayer/{srv}/players.db on the server (looked in: "
                               + ", ".join(d or "home folder" for d in dirs) + "). Check the server name in the profile")
        log(f"found the server's files in {base or 'the home folder'}")
        want = {"players": posixpath.join(base, "Saves", "Multiplayer", srv, "players.db"),
                "mods": posixpath.join(base, "Server", srv + ".ini"),
                "roles": posixpath.join(base, "db", srv + ".db")}
        os.makedirs(out_dir, exist_ok=True)
        got = {}
        for key, remote in want.items():
            if not _exists(sftp, remote):
                log(f"not on the server: {remote}")
                got[key] = None
                continue
            local = os.path.join(out_dir, "_download_" + posixpath.basename(remote))
            size = sftp.stat(remote).st_size
            log(f"downloading {posixpath.basename(remote)} ({size / 1024:.0f} KB)")
            sftp.get(remote, local)
            got[key] = local
        return got
    finally:
        client.close()
