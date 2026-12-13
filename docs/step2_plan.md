# Step 2 plan: PZ asset library + assembly rules (for approval)

Goal: build PZ scenes yourself by dragging game pieces into Blender, with the fiddly game rules (fence poles, Hesco
stacking, tile grid) applied for you. Everything lives in **PZ Scene Setup** (new panel "Asset library").

## 1. The library = Blender's own Asset Browser
- Pieces are stored as Blender assets in a **library folder** (setting; default `Documents/PZ Scene Setup/library`,
  shared by all your projects). The add-on registers it in Blender as "PZ Assets" automatically.
- You drag a piece from the Asset Browser (any editor > Asset Browser > "PZ Assets") into the 3D view.
- Catalogs (folders on the left): Fences & walls, Military, Street, Furniture, Vegetation, Floors, Vehicles, Signs,
  plus "My conversions" for anything you add yourself.

## 2. How a game piece becomes an asset (same methods as the checkpoint set, already proven)
| Game piece | How it's built | Count available |
|---|---|---|
| Sprite with a Viewpoint 3D model | real 3D model, its own texture | 10,235 sprites |
| Floor sprite | flat 1 m tile, un-skewed from the iso image | ~2,400 |
| Wall / fence sprite without a model | flat panel, empty edge columns cropped (no gaps) | walls 10,083, fencing 1,210 (part) |
| Other prop without a model | box textured from the sprite's faces; signs as flat cards | the rest |
| Vehicle | real 3D model + the game's wheels, at the script's wheel spots; skin choice | 241 types |

Scale: 1 tile = 1 m (characters build at 1.8 to match). Mods' own tile packs are read too (208 subscribed items).

## 3. "Asset library" panel (browse and convert)
- **Search** every sprite name (game + mods) with a picture of the sprite, and whether it will come out as
  *3D model*, *flat* or *box*.
- **Add to library** (pick a catalog) or **Place in scene now** (at the 3D cursor).
- **Vehicles**: pick type and skin, add to library or place.
- **Starter pack** button: builds about 200 pieces in one go (~a few minutes, with progress):
  fences (chain-link panels + pole + gates, razor wire, wooden, Hesco ground + stacked), military (crates, barrels,
  lockers, sandbags, tents, warning signs), street (barriers, cones, lamps, dumpsters, burnt cars), basic furniture,
  trees and bushes, floors (asphalt, grass, dirt, concrete), ~10 vehicles (camo pickup and van, police, ambulance,
  burnt wrecks).

## 4. Assembly rules (the part that makes dragged pieces look like the game)
- **Fence run tool**: pick a fence type, click a start and end point (or follow a drawn curve) -> panels every tile,
  a **pole every 2 tiles** as in-game, plus poles at both ends, corners and gate sides; optional gate gap.
  Wire fences first (chain-link, razor wire), then wooden/metal fences with their own pole spacing.
- **Hesco stacking**: a "stack" button puts the top-block version on a selected ground block.
- **Tile snapping**: a toggle that snaps moved pieces to the 1 m tile grid and 90-degree turns, like placing in-game.
- Rules are kept in one table, so new ones (wall corners, door frames) are one line each later.

## 5. Also in this batch
- Name-collision fix from the security review: two players whose names clean to the same file name get `Name_2`;
  a player named `source` no longer overwrites the fetch's bookkeeping file.

## Not in step 2
In-game area export / import / Convert to 3D (step 3), roofs, doors and windows (no Viewpoint models; step 3).

## Testing (one session for the whole batch)
Starter pack builds; search + convert a game sprite and a mod sprite; drag 10 pieces from the Asset Browser;
fence run with a corner and a gate (poles every 2 tiles); Hesco stack; tile snapping; vehicle with a chosen skin;
rebuild the checkpoint from library pieces and compare with the current one.

## Decisions (owner, 2026-12-13)
1. One shared library folder for all projects.
2. Starter pack as listed. **Rule: the library grows by itself** - any piece placed in a scene that isn't in the
   library yet is added to it automatically ("Place in scene now" here, and every piece of an area imported from
   the game in step 3).
3. Drag from Blender's built-in Asset Browser.
