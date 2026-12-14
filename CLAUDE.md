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
- Step 2 (0.3.0): asset library + assembly rules. Modules: `sprites` (header-only .pack index, cached JSON;
  floor/wall/box/crop numpy ports of the old pz_pack.py), `viewpoint` (Viewpoint 3D models), `vehicles` (script parser,
  ASCII FBX reader; mod scripts may write `0.35f`), `convert` (sprite/vehicle -> object), `library` (asset .blend per
  piece + index.json + catalogs; registered as "PZ Assets", APPEND_REUSE), `service` (shared state; `piece()` adds to
  the library first = auto-grow), `rules` (`build_fence(segments, kind, coll)` -> ONE object, pole mesh merged in; drawn with the modal
  `pzss.fence_draw` on grid lines; fence types = panel patterns per direction ("sprite:side" tokens, picked by world tile parity,
  panels read west->east / south->north), razor = 89n,88n / 90w,91w (post panel first; pattern restarts per run), gates = 4-tile DoubleDoor 1-4 from
  newtiledefinitions.tiles.txt (wire gate x 66,67,74,75 / y 72,73,64,65); a fence object stores pz_tiles/pz_poles
  so `cut()` can Separate/Delete; `sprites.panel` = stretch, strip_pole (chain-link art pole + cap), coil overhang; custom types in
  `<library>/fence_types.json`; panels cropped with `crop_columns(body=True)` (coil/foot ignored); `safe_collection` = never a CH_/FENCE_
  collection, else "PZ Set"; tile snap), `shapes` (same piece = same shape after move + quarter turns and mean texture
  colour within 0.08; library aliases {"alias","turn","move"}; `piece(exact=True)` places an alias as the game does),
  `starter` (~177 pieces), `ui_assets` (panels). Headless test: point the `library_dir` pref at a scratch folder and
  stub `Library.register` (it saves user prefs). Starter pack: 174 distinct pieces in 8 s.
  Blender 5.2 per-library import methods are LINK/APPEND/PACK only (no APPEND_REUSE): the library uses APPEND.
  Binary vehicle FBX (89 of 242, e.g. all vans) come through Blender's importer with scale 0.0254: reset to identity.
  Library FORMAT 2: older vehicle entries are rebuilt.
- 0.3.1: fence panels whose sprite has a Viewpoint model are placed as that model (`rules._model_matrix`: tile on the
  line's n/w side, quarter turn when the model is for the other edge, mid-tile panels on the line itself); switch
  `models` per type (`_models` in fence_types.json, panel "Use 3D models"). Of fencing_01, only posts have models
  (0, 7, 13, 19, 29, 37, 43, 61, 69, 74, 107, 123); real panel models: fencing_damaged/burnt, fixtures_railings_01,
  walls_exterior_wooden (~85).
- Planned: in-game area import (export mod is a separate PZ mod project) + Convert to 3D (Viewpoint models mod covers
  10,235 sprites, no roofs/doors/windows).
- Character keys are de-duplicated (`Mell_2`) and `source`/`players`/`roles`/`looks_summary` are reserved (0.3.0).
- Security review 2026-12-13: no vulnerabilities (password never stored/logged, TOFU host keys, read-only fixed
  downloads, player names cleaned before use as file names, item names only matched against existing files).
- 0.4.0 (step 3, batch 1): Import area. `area.py` (no bpy: reads FMG PZ2Blender Area Export files, FORMAT 1; lists
  `Zomboid/Lua/FMGPZ2Blender` (single player + hosted write there) or downloads a server's `<zomboid dir>/Lua/FMGPZ2Blender/*.txt`
  with `sftp.download_folder`), `area_build.py` (Builder.run() generator: Viewpoint model / floor / wall panel by the exported
  tile flags (N edge y=+0.5, W edge x=-0.5, NW both) / library piece; overlays on floors and walls; one mesh per piece;
  roofs skipped until batch 2; vehicle yaw sign is a guess, `VEH_TURN_SIGN`), `ui_area.py` (panel "Import area", timer
  build). Headless test 2026-12-13 on 2 real exports: 1,241 objects in 33 s, 1,503 in 56 s (first run builds the library).
  Plan: `docs/step3_plan.md`. The mod: `D:\PZ Modding Projects\FMG-PZ2Blender-Area-Export`.
- 0.4.1 (step 3, batch 2): every exported flag has a rule (area_build docstring): trees from TREE in 3D (`trees.py`,
  rules read from its jar), sloped roofs measured from the sprite outline (`sprites.roof`), stairs ramps, WallSE corner
  posts (`sprites.post`, NW corner), E/S edges (curtains), open doors by the sprite's side; roof trim and wall-like pieces
  without a rule are reported, never placed as a centred panel. No shared planes: per-edge layers 4 mm apart (trim to
  the room side, dirt outside, overlays no shadow) - coplanar layers rendered black. Gap fix: edge panels cropped to the
  edge's main-wall art columns (`sprites.body_columns`). Overlays2x.pack indexed. Viewpoint bush leaves cut out by alpha
  (`viewpoint.cutout`, also applied on library load). Tools: Game view / game camera, Walls Full/Cutaway/Down + roofs +
  top floor (`apply_walls`, pz_cut = a room behind the edge seen from the SE), Wall fix (imports with the fix off),
  Library check + Add missing (area:/tree: keys saved as meshes). Headless test 2026-12-13: 1,283 objects in 27 s.
- 0.5.0 (step 3, batch 3): edges are physical (`phys`: a tile's E edge = the next tile's W, S = next N), so layers and
  crops are shared across tiles - the black window areas were a curtain on an E/S edge coplanar with the next tile's
  wall. All walls_ sprites are placed first (whole area), then frames, then the rest. Corner pieces (WallNW) are one
  object per side, each with its own Cutaway flag; a post goes down only when every wall at its corner does. Two faces
  per wall (Viewpoint's `HiddenFaces` rule, read from its jar): the camera face keeps the game's art, the hidden face
  borrows the room's most used interior wall or the building's most used cladding (`back_art`, `two_face_material`:
  Backfacing mix, alpha = the wall's own holes, borrowed colours mirrored); an outer wall owned by a room tile with
  outside art swaps (wallpaper in front). Overlays moved to the hidden face are mirrored (`pz_flip`). Thin wall-hung
  Viewpoint models (< 6 cm, one attached flag: paintings) are the game's flat sprite on the wall instead. 3D models
  poking through a wall on their own tile's edge (up to 0.3 m) are moved back (`keep_out_of_walls`). Grass and plants
  without a model are tufts of three cards 60 degrees apart (Viewpoint itself grows grass on the GPU; no grass models
  exist in the Viewpoint mods). Mod 0.1.1 writes exact room keys (`name@x,y,z#bx,by`); 0.1.0 room IDs lost precision.
  Headless test 2026-12-13: 1,283 objects in 18 s.
- 0.5.1: ground items placed as their 3D models (`items.py`: item script WorldStaticModel/StaticModel -> model
  script mesh/texture/scale; clothes on the ground take the item's texture variant from its clothing XML; size = mesh
  units x scale x 0.0415 m, measured on a pillow 0.55 m and a school bag 0.40 m; turn from the mod's `I` line, sign
  not yet checked in-game).
- 0.6.0 (step 3, batch 4, roofs): roof tiles by Viewpoint's table (`roofs.py`: reads viewpoint/roof-pieces.txt from
  Viewpoint.jar in the Workshop folder; RoofPiece.height rule decoded from the jar: slope/hip/valley/top/peak/plane,
  H/n per step, 0.412 m a tile at 6 steps a storey), built as a 3x3 grid split through the centre so hip/valley/peak
  creases are exact; texture = the sprite laid onto that surface (`sprites.surface`), see-through fringe grown over so
  seams don't show. Tiles not in the table keep the outline measurement. Eaves (`isEave` / kind eave) continue the
  neighbouring roof's slope past the wall top (only the drawn part shows). `roofs_accents_*` (fascia boards) are edge
  panels on their attached edge (or the sprite's side): they show at the height the game draws them; role "trim"
  (hidden like attached pieces in Cutaway). Gable ends (`add_gables`): where a roof edge stands above its level's floor,
  the tile across has no roof / flat roof / floor at that level, no wall there but a wall below, the edge is filled up
  to the roof line with the building's cladding (map makers leave out the walls the game camera never sees). Hidden
  roof sides that map makers built flat (or left out) are not completed: that would need mirroring the seen slopes.
- 0.6.1 (roof batch fixes): gable ends are walls (stay with Roofs off, lowered by Down / Cutaway like a wall); fascia
  boards go down with the wall on their edge, and free-standing ones (porch beams) go down in Cutaway too. Short pieces
  (`walls_exterior_roofs_*` gable triangles, trim) use the tile span every full wall has (`sprites.tile_span`: n 0-134,
  w 4-143 of 144 columns) instead of a body crop: the body crop squashed low triangles into rectangles, and no crop
  left a 6 cm gap at each piece's end. `body_columns` returns None for a body under half the width. Cladding: walls
  whose outside is the face the camera sees count 3x, plain walls 2x over door / window walls; a room without
  wallpaper (a shed) still gets the cladding on its outer faces.
- 0.6.2 (view + lights): Cutaway / Down cut walls instead of squashing them (`cut_mesh`: a shared `<mesh>~cut` copy
  clipped CUT_M above the foot, UV v scaled with it; the object keeps `pz_full` = its whole mesh; `full_mesh(ob)` for
  library saves; Wall fix restores the whole mesh first). Wall modes apply only to the top floor in view (min of Top
  floor and the highest floor with walls); floors below keep full walls. "Hidden floors still shade": floors above Top
  floor and roofs (Roofs off) stay in the scene as shadow casters only (`visible_camera` and the other rays off,
  `visible_shadow` kept, not selectable); Solid view still draws them. Lights (mod 0.1.2 `L` lines): lamps / porch /
  street lights = point lights at the light's tile, height from the sprite's drawn top, pushed to their wall by the
  attached flag, colour from the game, cutoff distance = the game's radius, LAMP_W W per radius tile; room switches =
  ceiling area lights over the room's tiles (split into rectangles), ROOM_W W per m2. View panel: Lights as in game /
  all on / off, Strength (scales `pz_energy`). Import option "Outside only": leaves out models, pieces, plants, stairs,
  items, non-door/window attached pieces and room-side overlays on room tiles.
- 0.6.3: the View settings (walls, roofs, top floor, shade, lights) apply to whole areas: every piece of the area(s)
  the selection belongs to, else every area (one selected wall had kept Top floor -1 from reaching the rest).
  Basements (negative floors) work with the same Top floor / wall rules.
