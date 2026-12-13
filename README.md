# PZ Scene Setup

A Blender add-on for building **Project Zomboid (Build 42)** scenes, for videos, trailers and server intros.

**What it does now:** fetches players' characters from a single-player save, a server hosted from your PC, or a
dedicated server (over SFTP). It then builds each one in Blender, fully dressed, on the game's own skeleton: body and
skin, hair and beard with their colours, and every worn item with its texture, tint and prints. Mods are included:
the add-on reads the save's or server's mod list and loads models and textures in the game's own order.

**Planned:** a PZ asset library (drag game and mod props into the scene), assembly rules that make dragged-in pieces
look like the game (fence poles, wall joins), and importing an area picked in-game as a full 3D scene.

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
