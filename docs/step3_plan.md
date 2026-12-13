# Step 3 plan: in-game area export + Import area + Convert to 3D

Status: owner decisions in (2026-12-13); batch 1 being built.

## The idea in one line
Pick a rectangle in-game, and a small PZ mod writes every tile in it (per floor) plus vehicles and ground items to a
text file. PZ Scene Setup fetches that file (from this PC, a locally hosted game, or a dedicated server over SFTP)
and rebuilds the area in Blender: Viewpoint 3D models where they exist, generated 3D for everything else.

## Owner decisions (2026-12-13)
1. Mod name **FMG PZ2Blender Area Export** (mod ID `FMGPZ2BlenderAreaExport`), its own GitHub repo, in
   `D:\PZ Modding Projects\FMG-PZ2Blender-Area-Export`.
2. Exports must also work on a **locally hosted** game and a **dedicated server**, fetched over **SFTP**.
3. Area picking: **both** on the world map and by marking two corners in the world.

## Part A: the PZ mod

1. **Pick the area**:
   - world map: right-click > "PZ2Blender: export area" > "Pick 2 corners" (Vehicle Zoning's proven picking);
   - in the world: right-click a tile > "PZ2Blender: corner 1" / "corner 2".
   Both fill the same window: size in tiles, floor range (from / to), name, "include ground items", Export button,
   status line with progress.
2. **Who writes the file** (the game's own data lives where the game runs):
   - single player: your game writes it;
   - multiplayer (hosted or dedicated): the **server** writes it, so the file holds exactly what the server has
     (players' bases as they stand). The window sends the request; the server checks you are an admin and replies
     with progress and the result.
3. **File**: `<Zomboid folder>/Lua/FMGPZ2Blender/<name>.txt`
   - single player and hosted: `%USERPROFILE%\Zomboid\Lua\FMGPZ2Blender\` (to confirm for hosted in the test)
   - dedicated (PineHosting): `.cache/Lua/FMGPZ2Blender/` (same place the Reset Tool writes its file).
4. **What's in it** (text, one line per thing, tab separated):
   - header: format version, game version, map, mod list in load order, area and floors;
   - `O` per object: x, y, floor, sprite, object type, tile flags (WallN, WallW, doorN, windowW, solidfloor ...),
     state (open, locked, smashed, glass removed, barricaded), room, attached/overlay sprites;
   - `V` per vehicle: script, position, angles, skin, colour; `I` per ground item: item type and position;
   - footer: counts and the number of tiles that weren't loaded.
5. **Only loaded tiles**: the game (or the server) only keeps the area around players loaded. Tiles that aren't loaded
   are skipped and counted ("1,240 tiles not loaded: stand closer and export again"). In multiplayer, stand in or next
   to the area. Max area 300 x 300 tiles; the work runs a slice per game tick so nothing freezes.
6. **Dedicated server use** needs the mod on every player's PC (all mods in `Mods=` must be), so it goes on the
   Workshop (Unlisted is fine) before it's added to the server. Hosted and single player work with the local copy.

## Part B: "Import area" in PZ Scene Setup

1. **Get the file**: sources as in Get characters: this PC / locally hosted (the `Zomboid\Lua\FMGPZ2Blender` folder)
   or SFTP (same profiles and password pop-up; read-only download of `.cache/Lua/FMGPZ2Blender/*.txt`).
   A list shows the exports found (name, size, date); tick one > Import.
2. Builds `AREA_<name>` with a child collection per floor. 1 tile = 1 m, floor height 2.47 m, PZ y = south as in the
   fence tool; the area's north-west corner lands on the 3D cursor.
3. Per object: Viewpoint 3D model if the sprite has one > library piece > Convert to 3D (Part C).
   Vehicles: the existing vehicle converter. Identical pieces share one mesh.
4. Progress in the status bar and log; summary at the end (models / library / converted / skipped + names).

## Part C: Convert to 3D (sprites with no Viewpoint model)

| Kind | How it's built |
|---|---|
| Floor | flat tile with the flattened floor texture |
| Wall N / W / corner | upright panel on the tile edge, 2.47 m high, flattened wall texture |
| Door | wall panel with the door hole + a door leaf on a hinge (open/closed as exported) |
| Window | wall panel with the window hole + glass card (smashed = no glass) |
| Roof | slope from the roof sprite's direction (N/S/E/W slopes, peaks, flat tops), flattened roof texture |
| Stairs | 3-tile ramp with the stair texture |
| Trees / bushes | two upright crossed cards |
| Everything else | the existing box / card methods |

## Order and test batches
1. **Batch 1**: the mod (all of Part A) + Import with fetch (all 3 sources), Viewpoint models, library pieces, floors,
   walls, vehicles. Test: export a small house + street in single player, on a hosted game, and (after a Workshop
   upload) on the dedicated server; import each in Blender.
2. **Batch 2**: doors, windows, roofs, stairs, trees. Test: the same house plus a 2-floor building.
3. Release: mod GitHub release + Workshop update; PZ Scene Setup 0.4.0.
