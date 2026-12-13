# CLAUDE.md

Blender extension (add-on) **PZ Scene Setup** for Project Zomboid B42 video scenes. Public repo; no personal
details, server names, local paths, or images of players' characters in it.

- Package: `pz_scene_setup/` (extension: `blender_manifest.toml`; paramiko + deps bundled as wheels in `wheels/`,
  Windows cp313). Modules: `fetch.py` (sources, copy, list, looks; no bpy, runs in a thread), `sftp.py`
  (read-only download, password from the Blender pop-up, never stored), `looks.py` (players.db reader),
  `resolve.py` (recipe -> model/texture files; `configure(game_dir, workshop_dir)` first), `builder.py` (build a
  dressed character in Blender), `paths.py` (Steam detection), `__init__.py` (prefs, panel, operators).
- Build: `blender --command extension build --source-dir pz_scene_setup --output-dir dist`; install in the live
  Blender with `bpy.ops.extensions.package_install_files(filepath=<zip>, repo="user_default", enable_on_install=True)`.
- Companion add-on: PZ Character Animation (sibling repo). Builder facts (T-pose reset, fbx/glb
  mirroring, static items on m_AttachBone, masks, decals, scale.x = -1): the `pz-video-cast` skill.
- Planned: asset library, assembly rules (chain-link fence: a pole every 2 tiles), in-game area import (export mod is a
  separate PZ mod project) + Convert to 3D (Viewpoint models mod covers 10,235 sprites, no roofs/doors/windows).
- Open fix, bundle with step 2 (asset library): character keys can collide after cleaning (e.g. "Mell" / "Mell!" both
  -> `Mell`, one look overwrites the other) and a player named `source` overwrites `source.json` (mod list lost).
  Fix in `looks.char_key` / `player_rows`: number duplicates (`Mell_2`) and reserve `source`.
- Security review 2026-12-13: no vulnerabilities (password never stored/logged, TOFU host keys, read-only fixed
  downloads, player names cleaned before use as file names, item names only matched against existing files).
