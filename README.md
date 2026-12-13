# PZ Scene Setup

A Blender add-on for building **Project Zomboid (Build 42)** scenes, for videos, trailers and server intros.

**What it does now:** fetches players' characters from a single-player save, a server hosted from your PC, or a
dedicated server (over SFTP). It then builds each one in Blender, fully dressed, on the game's own skeleton: body and
skin, hair and beard with their colours, and every worn item with its texture, tint and prints. Mods are included:
the add-on reads the save's or server's mod list and loads models and textures in the game's own order.

It also keeps a **PZ asset library** of game and mod pieces (props, fences, floors, vehicles) in Blender's own Asset
Browser, and has **assembly rules** that put pieces together the way the game does (draw a fence on the tile grid,
snapping to whole tiles).

**Planned:** importing an area picked in-game as a full 3D scene.

To animate the characters, use the companion add-on
[PZ Character Animation](https://github.com/farmermurgi2020/PZ-Character-Animation).

## Requirements

- Blender **5.0 or newer** (tested on 5.2), Windows 64-bit (the SFTP part ships Windows libraries).
- **Project Zomboid** installed through Steam, with the mods your characters wear subscribed on the Workshop.
  The add-on finds the game and Workshop folders through Steam; you can set them by hand in the preferences.
- The **DirectX X Format** importer: in Blender, *Edit > Preferences > Get Extensions*, search "DirectX", install.
- Optional: the **PZ Blender Toolkit** add-on. If it's installed, the hidden "dress" faces under clothes are cut
  with its exact vertex group; without it, a close approximation is used.

## Install

1. Download `pz_scene_setup-<version>.zip` from [Releases](https://github.com/farmermurgi2020/PZ-Scene-Setup/releases).
2. In Blender, drag the zip into the window, or use *Edit > Preferences > Add-ons > Install from Disk*.
3. The tab **PZ Scene Setup** appears in the 3D view's sidebar (press N).

## Use

1. **Source:** choose *Single-player save*, *Server hosted from this PC* or *Dedicated server (SFTP)*, then press
   the refresh button and pick one. For a save or hosted server, save and quit to the menu first, so the newest
   outfits are written.
2. **Fetch characters:** the save's `players.db` (and mod list) is *copied* into your cast folder; the save itself is
   never changed. For SFTP a password window opens.
3. Tick characters, set the scale (1.8 = about 1.75 m tall where 1 tile = 1 m) and press **Build**. Characters appear
   at the 3D cursor in a row. With *Replace* on, a character that's already in the scene is rebuilt in the same spot.

### Asset library

The library is one shared folder (default `Documents/PZ Scene Setup/library`, set in the preferences) that Blender
lists as **PZ Assets** in its Asset Browser, sorted into catalogs (Fences & walls, Military, Street, Furniture,
Vegetation, Floors, Vehicles, ...). Drag pieces from there into any scene.

- **Build starter pack** fills it with about 175 pieces in a few seconds to minutes (pieces already there are skipped).
- **One asset per piece:** the game often has several sprites of one piece, only turned, shifted or raised (a stacked
  crate, the four facings of a Hesco block). They share one asset; turn and raise it yourself. Pieces that differ in
  colour (a green and a tan crate) stay separate. **Merge duplicates** (the merge button next to the starter pack)
  tidies a library built by an older version; it asks first, because it deletes the extra files.
- New pieces go into the active collection, or into a **PZ Set** collection when the active one belongs to a
  character or a built fence.
- **Search** finds any tile sprite of the game or your subscribed mods by name; *Place* puts it at the 3D cursor,
  *Add* only saves it. **Vehicles**: load the list, pick a vehicle and skin, then place or add.
- The library **grows by itself**: anything placed from the panel or used by an assembly rule that isn't in it yet is
  converted and added.
- How sprites become 3D: the 3D models of the Workshop mod *6301 3D models for Viewpoint* where one exists; otherwise
  floors become flat tiles, walls and fences flat panels, crates and blocks boxes, and the rest upright cards.
- After subscribing to a new mod, press **Re-read game and mods**.

### Assembly rules

- **Fence tool** (like building walls in The Sims): pick the fence type, press **Draw**, click a start point on the
  tile grid and click the end of each run; the run and the tiles it borders are highlighted while you move. Runs
  follow the grid lines, as the game's fences stand on tile edges. Press **G** and the next piece is the game's 4-tile
  double gate. Backspace undoes, Enter or right-click finishes, Esc cancels. Every run starts with the pattern's first
  panel (razor wire: the panel with the post). Chain-link gets the game's pole at the ends, corners and gate sides and
  every 2 tiles; razor wire repeats the game's two-tile section with a continuous coil. Each fence is one object.
- **Separate / Delete:** click both ends of a stretch of an existing fence to split it off as its own object or to
  remove it (repeat for more stretches; Enter when done).
- **Your own fence and wall types:** select pieces from the library in the scene (or pick one in the search) and press
  **+** next to the fence type. Give the panels along X and Y (sprite names, repeated tile by tile, the first one
  starting each run; add `:n` or `:w` to choose the sprite's north or west edge), an optional pole, an optional 4-tile
  gate, and whether to **stretch** the art to fill the tile (on: no gaps; off: the sprite's true width). Types are
  saved in the library folder, so every project has them; **-** removes one.
- **Use 3D models** (on by default, saved per fence type): a panel whose sprite has a 3D model in the
  *3D models for Viewpoint* mod is placed as that model, standing on the fence line as the game places it, instead of
  a flat picture (about 85 panels have one: damaged and burnt fences, railings, wooden walls). Off: every panel is flat.
  The built-in chain-link and razor wire panels have no model, so they stay flat either way (their poles are 3D).
- **Snap to tiles:** moving snaps to whole metres (1 tile = 1 m) and turning to 90 degrees.

### Dedicated servers (SFTP)

Add your server in *Preferences > Add-ons > PZ Scene Setup*: host, port, username and the server's name (the name of
its `Server/<name>.ini`, usually `Zomboid`). The *Zomboid folder* can stay empty: the add-on looks in `.cache`
(used by most game hosts), `Zomboid` and the home folder.

- The **password is asked each time** in a pop-up, used for that login only, and never saved or written to a log.
- Access is **read-only**: the add-on only lists and downloads three files (`players.db`, the server `.ini` for the mod
  list, and the server database for admin roles).
- The server's host key is trusted on first connect; if it changes later, the download stops.

## Where files go

Fetched data goes to the *Cast folder* (preferences; default `Documents/PZ Scene Setup/cast`), one folder per source:
`SP_<mode>_<save>`, `Host_<server>`, `Server_<profile>`. Each holds the copied files, a look recipe per character
(`<name>.json`) and the files it resolved to (`<name>.resolved.json`).

## Build from source

```
blender --command extension build --source-dir pz_scene_setup --output-dir dist
```

## License

GPL-3.0-or-later (as Blender add-ons are). Bundled libraries keep their own licenses: paramiko (LGPL-2.1),
cryptography (Apache-2.0 / BSD), bcrypt (Apache-2.0), PyNaCl (Apache-2.0), cffi and pycparser (MIT / BSD), invoke (BSD).
Project Zomboid is a game by The Indie Stone; this add-on reads its files from your own install and isn't affiliated
with it.
