"""Build an area export in Blender: one collection per floor, 1 tile = 1 m, floors 2.47 m apart, PZ y (south) = -Y,
the area's north-west corner on the 3D cursor.

Every object the game exported gets a rule (first that applies):
  tree (TREE in 3D mod)          -> its 3D tree: species/stage from the trunk, season from the foliage overlay
  Viewpoint 3D model             -> the library piece, placed as the game places that sprite
  floor / flat roof / overlay    -> flat tile, stacked a few mm apart
  sloped roof                    -> a sloped tile, heights measured from the sprite's outline
  stairs                         -> a ramp, a third of a floor per tile
  corner post (WallSE)           -> a thin post at the tile's north-west corner
  anything on a tile edge        -> upright panel(s) on that edge: N, W, NW corner, E, S (curtains, switches)
  grass and plants without a model -> tufts: three crossed cards from the game's art, turned per tile
  flat wall-hung 3D model        -> (paintings, signs) a flat panel from the game's own sprite on its wall
  anything else                  -> the library piece (box, card)
Edges are physical: a tile's east edge is the next tile's west edge (south = next tile's north), so a curtain on an east
edge and the wall it hangs on share one stack. No two pieces share a plane: every piece on an edge gets its own layer a
few mm apart (trim on the room side, dirt on the outside), and overlays don't cast shadows. A wall-like piece without a
rule is reported, never guessed. Corner pieces (north + west in one sprite) become one object per side.
Two faces per wall (as Viewpoint's HiddenFaces): the game draws only the face the camera sees. The other face borrows
art: a face looking into a room gets that room's own wallpaper (its most used interior wall), a face looking outside gets
the building's most used outside cladding; the wall's own holes (doors, windows) are kept.
Furniture: a 3D model that pokes through a wall on its own tile's edge is moved back into its tile.
Wall gaps: every panel on an edge is cropped to the main wall's art and stretched to the full metre (Fix wall gaps).
Objects carry pz_kind / pz_role / pz_edge / pz_cut / pz_level / pz_key for the Walls modes and the Library check.
build() is a generator: it yields a status line every few hundred objects.
"""
import math
import os

import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import convert, items, roofs, service, sprites, trees, viewpoint

LEVEL_M = sprites.WALL_M
LAYER = 0.004
ATTACHED = {"attachedN": "n", "attachedW": "w", "attachedE": "e", "attachedS": "s"}
FLAT_MODEL_M = 0.06         # a wall-hung 3D model thinner than this is drawn as the game's flat sprite instead
PUSH_MAX_M = 0.3            # furniture poking through a wall by up to this much is moved back into its tile
PLANT_TURNS = (0, 60, 120)
LAMP_W = 12.0               # point light watts per tile of the game's light radius (Light strength scales all lights)
ROOM_W = 25.0               # ceiling panel watts per square metre of room
ROOM_RGB = (1.0, 0.92, 0.8)
INSIDE_KINDS = ("model", "piece", "plant", "stairs", "tree")   # what "Outside only" leaves out on room tiles
ROOF_TYPES = {"WestRoofB", "WestRoofM", "WestRoofT"}
FLOOR_FLAGS = {"solidfloor", "FloorOverlay"}
MAIN_WALL = {"WallN", "WallW", "WallNW", "WallNTrans", "WallWTrans", "DoorWallN", "DoorWallW", "WindowN", "WindowW"}
SIDE_FLAGS = {
    "n": {"WallN", "WallNTrans", "DoorWallN", "doorN", "windowN", "WindowN", "HoppableN", "TallHoppableN", "attachedN",
          "climbSheetN"},
    "w": {"WallW", "WallWTrans", "DoorWallW", "doorW", "windowW", "WindowW", "HoppableW", "TallHoppableW", "attachedW",
          "climbSheetW"},
    "e": {"attachedE"},
    "s": {"attachedS"},
}
SIDE_TYPES = {"curtainN": "n", "curtainW": "w", "curtainE": "e", "curtainS": "s", "doorFrN": "n", "doorFrW": "w"}
# where each edge lies on its tile, and which way is "into the tile that owns it"
EDGE_POS = {"n": (0, 0.5), "s": (0, -0.5), "w": (-0.5, 0), "e": (0.5, 0)}
INTO_TILE = {"n": (0, -1), "s": (0, 1), "w": (1, 0), "e": (-1, 0)}
VEH_TURN_SIGN, VEH_TURN_OFFSET = -1.0, 0.0      # vehicle yaw = sign * angleY + offset (degrees)


def phys(x, y, z, side):
    """The physical edge: (x, y, z, 'n'|'w'). East = the next tile's west, south = the next tile's north."""
    if side == "e":
        return (x + 1, y, z, "w")
    if side == "s":
        return (x, y + 1, z, "n")
    return (x, y, z, side)


def faces(edge):
    """Tiles on the two faces of a physical edge: (A = the face the game's camera sees, B = the hidden face)."""
    x, y, z, side = edge
    return (x, y, z), ((x, y - 1, z) if side == "n" else (x - 1, y, z))


def room_art(sprite):
    return "interior" in sprite


def is_plant(o):
    s = o["sprite"]
    return o["type"] == "Grass" or "vegitation" in o["flags"] or s.startswith(("e_", "d_plants", "vegetation_", "f_"))


def edge_sides(o):
    F = o["flags"]
    if "WallNW" in F:
        return ("n", "w")
    for side, flags in SIDE_FLAGS.items():
        if F & flags:
            return (side,)
    if o["type"] in SIDE_TYPES:
        return (SIDE_TYPES[o["type"]],)
    return None


def overlay_kind(sprite):
    if sprite.startswith("overlay_grime") or "_grime" in sprite or sprite.startswith(("trash_walls", "f_wallvines")):
        return "outside"
    if "interior" in sprite or "detailing" in sprite:
        return "room"
    return "front"


class Builder:
    def __init__(self, data, name, origin, z_from, z_to, log, fix_gaps=True, outside_only=False):
        self.d, self.name, self.log, self.fix = data, name, log, fix_gaps
        self.outside_only = outside_only
        self.ox, self.oy, self.oz = origin
        self.x1, self.y1 = data["header"]["area"][0], data["header"]["area"][1]
        self.z_from, self.z_to = z_from, z_to
        self.C = service.ctx(log=log)
        self.tree_dir = trees.find_dir(service.workshop_dir())
        self.meshes, self.colls, self.stack, self.layers, self.crops, self.roof_cache = {}, {}, {}, {}, {}, {}
        self.rooms = {}
        for o in data["objects"]:
            r = o["room"]
            self.rooms.setdefault((o["x"], o["y"], o["z"]), None if r in ("-1", "") else r)
        self.walls_at = {}              # physical edge -> True when the wall there is cut in Cutaway
        self.wall_sprite = {}           # physical edge -> its walls_ sprite (gables borrow the wall below)
        self.roof_table = roofs.table(service.workshop_dir())
        self.roof_sprite = {}           # tile -> roof sprite (eaves continue the roof next to them)
        for o in data["objects"]:
            if o["sprite"].startswith("roofs_") and o["type"] in ROOF_TYPES:
                self.roof_sprite.setdefault((o["x"], o["y"], o["z"]), o["sprite"])
        self.roof_h = {}                # tile -> roof height function (gables follow it)
        self.topped = {(o["x"], o["y"], o["z"]) for o in data["objects"]     # tiles with a floor or roof of any kind
                       if o["flags"] & FLOOR_FLAGS or o["type"] in ROOF_TYPES or o["sprite"].startswith("roofs_")}
        self.models, self.posts = [], []
        self._learn_faces()
        self.counts = {k: 0 for k in ("model", "tree", "floor", "roof", "wall", "attached", "overlay", "post",
                                       "stairs", "piece", "plant", "vehicle", "item", "trim", "gable", "light", "inside")}
        self.skipped = {}
        self.root = bpy.data.collections.new("AREA_" + name)
        bpy.context.scene.collection.children.link(self.root)
        self.root["pz_area"] = name

    # ------------------------------------------------------------ helpers
    def coll(self, z):
        if z not in self.colls:
            c = bpy.data.collections.new(f"{self.name} Floor {z}")
            c["pz_level"] = z
            self.root.children.link(c)
            self.colls[z] = c
        return self.colls[z]

    def tile(self, x, y, z):
        return Matrix.Translation((self.ox + (x - self.x1) + 0.5, self.oy - ((y - self.y1) + 0.5), self.oz + z * LEVEL_M))

    def skip(self, reason, sprite):
        self.skipped.setdefault(reason, {})
        self.skipped[reason][sprite] = self.skipped[reason].get(sprite, 0) + 1

    def in_room(self, x, y, z):
        return self.rooms.get((x, y, z)) is not None

    @staticmethod
    def building(room):
        return room.partition("#")[2] or "area" if room else "area"

    def _learn_faces(self):
        """Each room's wallpaper (its most used interior wall, per side n/w) and each building's most used cladding."""
        paper, clad = {}, {}
        for o in self.d["objects"]:
            s = o["sprite"]
            if not s.startswith("walls_") or not o["flags"] & MAIN_WALL:
                continue
            sides = ("n", "w") if "WallNW" in o["flags"] else (edge_sides(o) or ())
            for side in sides:
                if side not in ("n", "w"):
                    continue
                a, b = faces(phys(o["x"], o["y"], o["z"], side))
                ra, rb = self.rooms.get(a), self.rooms.get(b)
                if room_art(s):
                    if ra:
                        c = paper.setdefault(ra, {})
                        c[(s, side)] = c.get((s, side), 0) + 1
                elif ra or rb:                 # walls whose outside is the face the camera sees count most
                    c = clad.setdefault(self.building(ra or rb), {})
                    plain = not (o["flags"] & {"DoorWallN", "DoorWallW", "WindowN", "WindowW"})   # not a door / window
                    c[(s, side)] = c.get((s, side), 0) + (3 if rb and not ra else 1) * (2 if plain else 1)
        self.paper, self.clad = paper, clad

    @staticmethod
    def _most(counts, side):
        if not counts:
            return None
        same = {k: v for k, v in counts.items() if k[1] == side}
        return max((same or counts).items(), key=lambda kv: kv[1])[0]

    def back_art(self, edge, sprite):
        """(front sprite, side) and (back sprite, side) for a wall's two faces; None = the wall's own art."""
        a, b = faces(edge)
        ra, rb = self.rooms.get(a), self.rooms.get(b)
        side = edge[3]
        paper = lambda r: self._most(self.paper.get(r), side)
        clad = lambda r: self._most(self.clad.get(self.building(r)) or
                                    {k: v for c in self.clad.values() for k, v in c.items()}, side)
        front = back = None
        if ra and not rb:                    # outer wall seen from inside: wallpaper in front, cladding behind
            if room_art(sprite):
                back = clad(ra)
            else:
                front = paper(ra)
                back = (sprite, side) if front else clad(ra)   # no wallpaper (a shed): the outside still matches
        elif rb and not ra:                  # outer wall seen from outside: its own art in front, the room's behind
            back = paper(rb) if not room_art(sprite) else None
        elif ra and rb and ra != rb:         # between two rooms: each side its own room's wallpaper
            back = paper(rb)
        if front and front[0] == sprite:
            front = back = None
        if back and back[0] == sprite and not front:
            back = None
        return front, back

    def _tex(self, sprite, arr, suffix):
        path = os.path.join(self.C.tex_dir, f"{sprite}{suffix}.png")
        return path if os.path.isfile(path) else convert.save_png(arr, path)

    def _flat(self, sprite, side):
        key = (sprite, side)
        if key not in self.crops:
            self.crops[key] = sprites.wall(self.C.index.image(sprite), side)[0]
        return self.crops[key]

    # ------------------------------------------------------------ meshes (one per piece, shared by every copy)
    def _floor_mesh(self, sprite):
        m = convert.material(self._tex(sprite, sprites.floor(self.C.index.image(sprite)), ""), clip=True)
        return convert._mesh("PZA_" + sprite, [(-.5, -.5, 0), (.5, -.5, 0), (.5, .5, 0), (-.5, .5, 0)], [(0, 1, 2, 3)],
                             [(0, 0), (1, 0), (1, 1), (0, 1)], [m])

    def _borrow(self, own, art, mirror):
        """own's shape and holes (alpha) with the colours of another wall's art (cropped to its body, stretched)."""
        s, side = art
        flat = self._flat(s, side)
        c = sprites.body_columns(flat)
        if c:
            flat = flat[:, c[0]:c[1] + 1]
        H, W = own.shape[:2]
        src = flat[(np.arange(H) * flat.shape[0]) // H][:, (np.arange(W) * flat.shape[1]) // W]
        if mirror:                       # seen from behind: mirror the colours so they read the right way round
            src = src[:, ::-1]
        out = own.copy()
        ok = src[:, :, 3] > 0
        out[ok, :3] = src[ok, :3]
        return out

    def _edge_mesh(self, sprite, side, crop, front=None, back=None, flip=False):
        """One panel on a tile edge. n/s run west -> east, w/e run south -> north; crop = (first, last) art column.
        front/back = (sprite, side) art borrowed for the face the camera sees / the hidden face; flip = mirror the art
        (an overlay that sits on the hidden face)."""
        h = sprites.WALL_M
        flat = self._flat(sprite, side)
        suffix = "_wall_" + side
        if crop:
            flat = flat[:, crop[0]:crop[1] + 1]
            suffix += f"_c{crop[0]}-{crop[1]}"
        name = sprite + suffix
        if front:
            name += f"_F{front[0]}{front[1]}"
            fpath = self._tex(name, self._borrow(flat, front, False), "")
        else:
            fpath = self._tex(sprite, flat, suffix)
        if back:
            own = back[0] == sprite
            bname = name + ("_Bown" if own else f"_B{back[0]}{back[1]}")
            bpath = self._tex(bname, flat if own else self._borrow(flat, back, True), "")
            mat = two_face_material(fpath, bpath)
        else:
            mat = convert.material(fpath)
        ex, ey = EDGE_POS[side]
        if side in ("n", "s"):
            verts = [(-.5, ey, 0), (.5, ey, 0), (.5, ey, h), (-.5, ey, h)]
        else:
            verts = [(ex, -.5, 0), (ex, .5, 0), (ex, .5, h), (ex, -.5, h)]
        uvs = [(1, 0), (0, 0), (0, 1), (1, 1)] if flip else [(0, 0), (1, 0), (1, 1), (0, 1)]
        return convert._mesh("PZA_" + sprite + "_" + side, verts, [(0, 1, 2, 3)], uvs, [mat])

    def _plant_mesh(self, sprite):
        """Grass / plant tuft: the game's art on three upright cards 60 degrees apart (as Viewpoint's painted grass)."""
        full = self.C.index.image(sprite)
        H, W = full.shape[:2]
        m = convert.material(self._tex(sprite, full, "_card"))
        w, h = W / convert.PX_PER_M_H, H / convert.PX_PER_M_V
        z0 = -(32.0 * W / 128.0) / convert.PX_PER_M_V
        verts, fs, uvs = [], [], []
        for a in PLANT_TURNS:
            c, s_ = math.cos(math.radians(a + 45)), math.sin(math.radians(a + 45))
            b = len(verts)
            for x, z in ((-w / 2, z0), (w / 2, z0), (w / 2, z0 + h), (-w / 2, z0 + h)):
                verts.append((x * c, x * s_, z))
            fs.append((b, b + 1, b + 2, b + 3))
            uvs += [(0, 0), (1, 0), (1, 1), (0, 1)]
        return convert._mesh("PZA_" + sprite + "_tuft", verts, fs, uvs, [m])

    def _post_mesh(self, sprite):
        strip, w, h, base = sprites.post(self.C.index.image(sprite))
        m = convert.material(self._tex(sprite, strip, "_post"))
        s = w / 2
        cx, cy = -0.5, 0.5                                        # the tile's north-west corner
        v = [(cx - s, cy - s, base), (cx + s, cy - s, base), (cx + s, cy + s, base), (cx - s, cy + s, base)]
        v += [(x, y, base + h) for x, y, _ in v]
        f = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        return convert._mesh("PZA_" + sprite + "_post", v, f, [(0, 0), (1, 0), (1, 1), (0, 1)] * 4, [m])

    def _roof(self, sprite):
        """(height function, exact) for a roof sprite: Viewpoint's table first, else measured from the outline."""
        if sprite not in self.roof_cache:
            piece = self.roof_table.get(sprite)
            fn = roofs.height_fn(piece, LEVEL_M) if piece else None
            if fn:
                self.roof_cache[sprite] = (fn, True)
            else:
                r = None if piece else sprites.roof(self.C.index.image(sprite))
                if r:
                    hm = r[1]
                    fn = lambda u, v, h=hm: (h["nw"] * (0.5 - u) * (0.5 - v) + h["ne"] * (0.5 + u) * (0.5 - v)
                                             + h["sw"] * (0.5 - u) * (0.5 + v) + h["se"] * (0.5 + u) * (0.5 + v))
                self.roof_cache[sprite] = (fn, False) if fn else None
        return self.roof_cache[sprite]

    def _surface_mesh(self, name, height, tex_path, clip):
        """A tile-sized surface following height(u, v): a 3x3 grid, each quarter split along the diagonal through the
        tile centre, so the ridges and creases of hips, valleys and peaks are exact."""
        m = convert.material(tex_path, clip=clip)
        g = (-0.5, 0.0, 0.5)
        verts, uvs = [], []
        for v in g:                       # v south
            for u in g:                   # u east
                verts.append((u, -v, float(height(u, v))))
        idx = lambda i, j: j * 3 + i      # i = u index, j = v index
        faces = []
        for j in range(2):
            for i in range(2):
                a, b, c, d = idx(i, j), idx(i + 1, j), idx(i + 1, j + 1), idx(i, j + 1)
                # the diagonal through the tile centre (index 4)
                if 4 in (a, c):
                    faces += [(a, d, c), (a, c, b)]
                else:
                    faces += [(b, a, d), (b, d, c)]
        loops = [(verts[i][0] + 0.5, verts[i][1] + 0.5) for f in faces for i in f]
        me = convert._mesh(name, verts, faces, [(0, 0)] * len(loops), [m])
        lay = me.uv_layers[0]
        for li, uv in enumerate(loops):
            lay.data[li].uv = uv
        return me

    def _roof_mesh(self, sprite):
        fn, exact = self._roof(sprite)
        tex = sprites.surface(self.C.index.image(sprite), fn, opaque=True)
        return self._surface_mesh("PZA_" + sprite + "_roof", fn, self._tex(sprite, tex, "_roof2"), clip=False)

    def _eave_mesh(self, sprite, side, drop):
        """An eave: the roof next to it carried on past the wall top, dropping `drop` m per tile; only the art's own
        drawn part shows."""
        top = LEVEL_M
        fn = {"n": lambda u, v: top - drop * (v + 0.5), "s": lambda u, v: top - drop * (0.5 - v),
              "w": lambda u, v: top - drop * (u + 0.5), "e": lambda u, v: top - drop * (0.5 - u)}[side]
        tex = sprites.surface(self.C.index.image(sprite), fn, opaque=False)
        return self._surface_mesh(f"PZA_{sprite}_eave_{side}", fn,
                                  self._tex(sprite, tex, f"_eave_{side}_{int(drop * 1000)}"), clip=True)

    def _stairs_mesh(self, sprite, kind):
        """Stairs: a ramp, a third of a floor per tile. stairsBN/MN/TN climb north, stairsBW/MW/TW climb west."""
        step = {"B": 0, "M": 1, "T": 2}[kind[6]]
        lo, hi = LEVEL_M * step / 3, LEVEL_M * (step + 1) / 3
        m = convert.material(self._tex(sprite, sprites.floor(self.C.index.image(sprite)), "_stairs"), clip=True)
        if kind.endswith("N"):
            v = [(-.5, -.5, lo), (.5, -.5, lo), (.5, .5, hi), (-.5, .5, hi)]
        else:
            v = [(.5, -.5, lo), (.5, .5, lo), (-.5, .5, hi), (-.5, -.5, hi)]
        return convert._mesh("PZA_" + sprite + "_" + kind, v, [(0, 1, 2, 3)], [(0, 0), (1, 0), (1, 1), (0, 1)], [m])

    def _library(self, key):
        tmp = bpy.data.collections.new("pzss_area_tmp")
        try:
            ob = service.piece(key, tmp, exact=True)
            res = (ob.data, ob.matrix_world.copy())
            bpy.data.objects.remove(ob, do_unlink=True)
        finally:
            bpy.data.collections.remove(tmp)
        res[0].use_fake_user = False
        return res

    def mesh(self, kind, sprite, extra=None):
        k = (kind, sprite, extra)
        if k not in self.meshes:
            if kind in ("model", "piece"):
                self.meshes[k] = self._library(sprite)
            elif kind == "floor":
                self.meshes[k] = (self._floor_mesh(sprite), Matrix())
            elif kind == "roof":
                self.meshes[k] = (self._roof_mesh(sprite), Matrix())
            elif kind == "eave":
                self.meshes[k] = (self._eave_mesh(sprite, *extra), Matrix())
            elif kind == "post":
                self.meshes[k] = (self._post_mesh(sprite), Matrix())
            elif kind == "stairs":
                self.meshes[k] = (self._stairs_mesh(sprite, extra), Matrix())
            elif kind == "tree":
                self.meshes[k] = (trees.mesh(self.tree_dir, sprite), Matrix())
            elif kind == "plant":
                self.meshes[k] = (self._plant_mesh(sprite), Matrix())
            else:                                              # edge: extra = (side, crop, front, back, flip)
                self.meshes[k] = (self._edge_mesh(sprite, *extra), Matrix())
        return self.meshes[k]

    def place(self, kind, sprite, o, nudge=Matrix(), extra=None, meta=None):
        me, base = self.mesh(kind, sprite, extra)
        ob = bpy.data.objects.new("PZA_" + sprite, me)
        ob.matrix_world = self.tile(o["x"], o["y"], o["z"]) @ nudge @ base
        ob["pz_sprite"] = sprite
        ob["pz_level"] = o["z"]
        ob["pz_tile"] = f"{o['x']},{o['y']},{o['z']}"
        for k, v in (meta or {}).items():
            ob[k] = v
        self.coll(o["z"]).objects.link(ob)
        return ob

    # ------------------------------------------------------------ classification
    def classify(self, o):
        s, F = o["sprite"], o["flags"]
        if self.tree_dir and trees.identify(s):
            return "tree"
        if self.C.vs_dir and viewpoint.has(self.C.vs_dir, s):
            return "model"
        if s not in self.C.index.sprites:
            return "missing"
        if F & FLOOR_FLAGS or s.startswith(("floors_", "blends_")):
            return "floor"
        if s.startswith("roofs_accents"):
            return "accent"
        if "isEave" in F or (self.roof_table.get(s) or {}).get("kind") == "eave":
            return "eave"
        if o["type"] in ROOF_TYPES or s.startswith("roofs_"):
            return "roof" if self._roof(s) else "roof_trim"
        if o["type"].startswith("stairs"):
            return "stairs"
        if "WallSE" in F:
            return "post"
        if edge_sides(o):
            return "edge"
        if F & {"WallN", "WallW", "WallNW", "WallSE"} or o["type"] == "wall":
            return "unknown_wall"
        if is_plant(o):
            return "plant"
        return "piece"

    def flat_model_side(self, o):
        """The wall a thin wall-hung 3D model (painting, sign board) hangs on, or None."""
        sides = [ATTACHED[f] for f in o["flags"] if f in ATTACHED]
        if len(sides) != 1:
            return None
        me, base = self.mesh("model", o["sprite"])
        pts = [base @ Vector(v.co) for v in me.vertices]
        if not pts:
            return None
        axis = 1 if sides[0] in ("n", "s") else 0
        depth = max(p[axis] for p in pts) - min(p[axis] for p in pts)
        return sides[0] if depth < FLAT_MODEL_M else None

    def _layer(self, o, side, how):
        """Next free layer on this physical edge: (nudge matrix, True when the piece sits on the hidden face)."""
        edge = phys(o["x"], o["y"], o["z"], side)
        n = self.layers.get(edge, 0)
        self.layers[edge] = n + 1
        ix, iy = INTO_TILE[side]
        if how != "front":
            inside = self.in_room(o["x"], o["y"], o["z"])
            if (inside if how == "room" else not inside) is False:
                ix, iy = -ix, -iy
        # the hidden face (B) is north of an n edge, west of a w edge
        hidden = (edge[3] == "n" and iy < 0 and n > 0) or (edge[3] == "w" and ix < 0 and n > 0)
        return Matrix.Translation((ix * LAYER * n, iy * LAYER * n, 0)), hidden

    def cut_flag(self, edge):
        """Cutaway lowers a wall when a room lies behind it (seen from the game's camera, south-east)."""
        return self.in_room(*faces(edge)[1])

    # ------------------------------------------------------------ objects
    def add_edge(self, o, sprite, side, role, how, shadow=True):
        edge = phys(o["x"], o["y"], o["z"], side)
        crop = self.crops.get(("edge",) + edge) if self.fix else None
        if crop is None and self.fix and role in ("wall", "trim"):
            flat = self._flat(sprite, side)
            # gable pieces and fascia boards are short: their tile span is the one every full wall has
            short = role == "trim" or sprite.startswith("walls_exterior_roofs")
            crop = (None if short else sprites.body_columns(flat)) or sprites.tile_span(flat, side)
            if crop and role == "wall":
                self.crops[("edge",) + edge] = crop
        front = back = None
        if role == "wall" and sprite.startswith("walls_") and side in ("n", "w"):
            front, back = self.back_art(edge, sprite)
        nudge, hidden = self._layer(o, side, how)
        flip = role == "overlay" and hidden
        cut = self.cut_flag(edge)
        if role == "trim":                 # a fascia board goes down with the wall under it; a free beam (porch) always
            cut = self.walls_at.get(edge, self.walls_at.get(edge[:2] + (edge[2] - 1, edge[3]), True))
        if role == "wall":
            self.walls_at[edge] = self.walls_at.get(edge, False) or cut
            if sprite.startswith("walls_"):
                self.wall_sprite.setdefault(edge, sprite)
        key = f"area:edge:{sprite}:{side}" + (f":F{front[0]}" if front else "") + (f":B{back[0]}" if back else "") \
            + (":flip" if flip else "")
        ob = self.place("edge", sprite, o, nudge, extra=(side, crop, front, back, flip),
                        meta={"pz_kind": "edge", "pz_role": role, "pz_edge": side, "pz_cut": cut,
                              "pz_fixed": bool(self.fix), "pz_key": key,
                              "pz_front": front[0] + ":" + front[1] if front else "",
                              "pz_back": back[0] + ":" + back[1] if back else "", "pz_flip": flip})
        if not shadow:
            ob.visible_shadow = False
            ob["pz_shadow"] = False
        return ob

    def _inside(self, o, kind):
        """Outside only: furniture, fixtures and room-side decorations on a room's tiles (doors, windows and the
        walls themselves stay)."""
        if not self.outside_only or not self.in_room(o["x"], o["y"], o["z"]):
            return False
        if kind in INSIDE_KINDS:
            return True
        if kind == "edge" and not o["flags"] & MAIN_WALL:
            return o["object"] not in ("Door", "Window") and not o["type"].startswith(("door", "window"))
        return False

    def add_object(self, o):
        kind = self.classify(o)
        s = o["sprite"]
        if self._inside(o, kind):
            self.counts["inside"] += 1
            return
        extras = list(o["extras"])
        try:
            if kind == "missing":
                self.skip("sprite not found in the game or mod tile packs", s); return
            if kind == "roof_trim":
                self.skip("roof trim / ridge piece without a rule yet (not placed)", s); return
            if kind == "unknown_wall":
                self.skip("wall-like piece without a rule (not placed)", s); return
            if kind == "tree":
                t = trees.identify(s)
                season, used = trees.season(t, extras)
                if used:
                    extras.remove(used)
                key = trees.model_key(self.tree_dir, t, o["x"], o["y"], season)
                if not key:
                    self.skip("tree model not found", s); return
                img = self.C.index.image(s) if s in self.C.index.sprites else None
                height = (sprites.bbox(img)[3] - sprites.bbox(img)[1]) / (78.4 * img.shape[1] / 128.0) if img is not None else 6.0
                sc = Matrix.Scale(max(height, 0.5), 4)
                rot = Matrix.Rotation(math.radians(trees.rotation_deg(o["x"], o["y"])), 4, 'Z')
                self.place("tree", key, o, rot @ sc, meta={"pz_kind": "tree", "pz_key": "tree:" + key})
                self.counts["tree"] += 1
            elif kind == "floor":
                self.add_floor(o, s)
                self.counts["floor"] += 1
            elif kind == "roof":
                self.place("roof", s, o, meta={"pz_kind": "roof", "pz_key": f"area:roof:{s}"})
                self.roof_h.setdefault((o["x"], o["y"], o["z"]), self._roof(s)[0])
                self.counts["roof"] += 1
            elif kind == "eave":
                self.add_eave(o)
            elif kind == "accent":                 # fascia boards: drawn on a tile edge, at the height the game draws them
                sides = [ATTACHED[f] for f in o["flags"] if f in ATTACHED] or [sprites.wall_side(self.C.index.image(s))]
                self.add_edge(o, s, sides[0], "trim", "front")
                self.counts["trim"] += 1
            elif kind == "stairs":
                self.place("stairs", s, o, extra=o["type"], meta={"pz_kind": "stairs", "pz_key": f"area:stairs:{s}"})
                self.counts["stairs"] += 1
            elif kind == "post":
                ob = self.place("post", s, o, meta={"pz_kind": "post", "pz_cut": False, "pz_key": f"area:post:{s}"})
                self.posts.append(ob)
                self.counts["post"] += 1
            elif kind == "edge":
                sides = edge_sides(o)
                if o["object"] == "Door" and "open" in o["state"]:
                    sides = (sprites.wall_side(self.C.index.image(s)),)
                role = "wall" if o["flags"] & MAIN_WALL else "attached"
                for side in sides:                 # a corner piece: one object per side (each cut on its own)
                    self.add_edge(o, s, side, role, "front")
                self.counts["wall" if role == "wall" else "attached"] += 1
            elif kind == "model" and self.flat_model_side(o):
                self.add_edge(o, s, self.flat_model_side(o), "attached", "front")
                self.counts["attached"] += 1
            elif kind == "plant":
                rot = Matrix.Rotation(math.radians(trees.rotation_deg(o["x"], o["y"])), 4, 'Z')
                self.place("plant", s, o, rot, meta={"pz_kind": "plant", "pz_key": f"area:plant:{s}"})
                self.counts["plant"] += 1
            elif kind == "model":
                ob = self.place("model", s, o, meta={"pz_kind": "model", "pz_key": s})
                self.models.append(ob)
                self.counts["model"] += 1
            else:
                meta = {"pz_kind": kind, "pz_key": s}
                self.place(kind, s, o, meta=meta)
                self.counts[kind] += 1
        except Exception as err:            # a piece the converter can't make: report it, keep building
            self.skip(f"could not convert ({err.__class__.__name__}: {err})"[:90], s)
            return
        for extra in extras:
            self.add_extra(extra, kind, o)

    def add_floor(self, o, sprite):
        key = (o["x"], o["y"], o["z"])
        n = self.stack.get(key, 0)
        self.place("floor", sprite, o, Matrix.Translation((0, 0, LAYER * (n + 1))),
                   meta={"pz_kind": "floor", "pz_key": f"area:floor:{sprite}"})
        self.stack[key] = n + 1

    def add_extra(self, sprite, parent_kind, o):
        if sprite not in self.C.index.sprites:
            self.skip("overlay sprite not found", sprite); return
        try:
            if parent_kind == "floor":
                self.add_floor(o, sprite)
            elif parent_kind == "edge":
                if self.outside_only and self.in_room(o["x"], o["y"], o["z"]) and overlay_kind(sprite) == "room":
                    self.counts["inside"] += 1
                    return
                for side in edge_sides(o):
                    self.add_edge(o, sprite, side, "overlay", overlay_kind(sprite), shadow=False)
            elif parent_kind == "plant":
                rot = Matrix.Rotation(math.radians(trees.rotation_deg(o["x"], o["y"])), 4, 'Z')
                self.place("plant", sprite, o, rot, meta={"pz_kind": "plant", "pz_key": f"area:plant:{sprite}"})
            elif parent_kind == "piece":
                self.place("piece", sprite, o, meta={"pz_kind": "piece", "pz_key": sprite})
            else:
                self.skip("overlay on a 3D piece (not placed)", sprite); return
            self.counts["overlay"] += 1
        except Exception as err:
            self.skip(f"could not convert ({err.__class__.__name__})", sprite)

    def add_vehicle(self, v):
        name = v["script"].split(".")[-1]
        info = service.vehicle_list().get(name)
        if not info:
            self.skip("vehicle script not found", v["script"]); return
        skins = info["skins"]
        skin = skins[v["skin"]] if 0 <= v["skin"] < len(skins) else (skins[0] if skins else "")
        key = service.vehicle_key(name, skin)
        try:
            me, base = self.mesh("model", key)
        except Exception as err:
            self.skip(f"vehicle could not be built ({err.__class__.__name__})", v["script"]); return
        z = int(math.floor(v["z"]))
        ob = bpy.data.objects.new("PZA_" + name, me)
        yaw = math.radians(VEH_TURN_SIGN * v["ay"] + VEH_TURN_OFFSET)
        ob.matrix_world = Matrix.Translation((self.ox + (v["x"] - self.x1), self.oy - (v["y"] - self.y1),
                                              self.oz + v["z"] * LEVEL_M)) @ Matrix.Rotation(yaw, 4, 'Z') @ base
        ob["pz_vehicle"] = v["script"]
        ob["pz_kind"] = "vehicle"
        ob["pz_key"] = key
        ob["pz_level"] = z
        self.coll(z).objects.link(ob)
        self.counts["vehicle"] += 1

    # ------------------------------------------------------------ run
    def run(self):
        objs = [o for o in self.d["objects"] if self.z_from <= o["z"] <= self.z_to]
        # main walls first on every tile, so the pieces after them on the same edge use the wall's crop and layers
        # every walls_ sprite first (they set each edge's crop and layer 0), then windows / door frames, then the rest:
        # a curtain on a tile's east edge must come after the wall on the next tile's west edge
        objs.sort(key=lambda o: ((0 if o["sprite"].startswith("walls_") else 1) if o["flags"] & MAIN_WALL else 2,
                                 o["z"], o["y"], o["x"]))
        total = len(objs) + len(self.d["vehicles"])
        for i, o in enumerate(objs):
            self.add_object(o)
            if i % 150 == 149:
                yield f"{i + 1} / {total} objects (floor {o['z']})"
        for v in self.d["vehicles"]:
            if self.z_from <= int(math.floor(v["z"])) <= self.z_to:
                self.add_vehicle(v)
        self.add_gables()
        self.cut_posts()
        self.pushed = self.keep_out_of_walls()
        for it in self.d["items"]:
            if self.z_from <= int(math.floor(it["z"])) <= self.z_to:
                if self.outside_only and self.in_room(int(it["x"]), int(it["y"]), int(math.floor(it["z"]))):
                    self.counts["inside"] += 1
                    continue
                self.add_item(it)
        self.add_lights()
        service.save_shape_cache()
        yield None

    # ------------------------------------------------------------ lights
    def _lamp_height(self, sprite):
        """Height of a lamp's light above its floor: near the top of what the sprite draws."""
        if sprite not in self.C.index.sprites:
            return 1.2
        img = self.C.index.image(sprite)
        H, W = img.shape[:2]
        k = W / 128.0
        y0 = sprites.bbox(img)[1]
        top = ((H - W / 2) - y0) / (78.4 * k)
        return max(0.3, min(top - 0.1, 2 * LEVEL_M))

    def _light(self, name, kind, z, loc, rgb, energy, on, size=None):
        if kind == "room":
            ld = bpy.data.lights.new(name, 'AREA')
            ld.shape = 'RECTANGLE'
            ld.size, ld.size_y = size
        else:
            ld = bpy.data.lights.new(name, 'POINT')
            ld.shadow_soft_size = 0.08
        ld.color = rgb
        ld.energy = energy
        ob = bpy.data.objects.new(name, ld)
        ob.location = loc
        ob["pz_kind"] = "light"
        ob["pz_light"] = kind
        ob["pz_energy"] = energy
        ob["pz_on"] = on
        ob["pz_level"] = z
        self.coll(z).objects.link(ob)
        self.counts["light"] += 1
        return ob

    @staticmethod
    def _rects(tiles):
        """Split a room's tiles into rectangles: runs along x, merged down rows with the same run."""
        rows = {}
        for x, y in tiles:
            rows.setdefault(y, []).append(x)
        open_, out = {}, []
        for y in sorted(rows):
            xs = sorted(rows[y])
            runs, s = [], xs[0]
            for a, b in zip(xs, xs[1:] + [None]):
                if b != a + 1:
                    runs.append((s, a)); s = b
            nxt = {}
            for r in runs:
                if r in open_ and open_[r][1] == y - 1:
                    nxt[r] = (open_[r][0], y)
                else:
                    nxt[r] = (y, y)
            for r, (y0, y1) in open_.items():
                if nxt.get(r, (None,))[0] != y0:
                    out.append((r[0], y0, r[1], y1))
            open_ = nxt
        out += [(r[0], y0, r[1], y1) for r, (y0, y1) in open_.items()]
        return out

    def add_lights(self):
        """The game's lights: each room with a light switch gets ceiling panels over its tiles; lamps, porch and
        street lights a point light where the game puts the light, in its colour, reaching its radius."""
        flags = {(o["x"], o["y"], o["z"], o["sprite"]): o["flags"] for o in self.d["objects"]}
        rooms = {}
        for L in self.d.get("lights", []):
            if not self.z_from <= L["z"] <= self.z_to:
                continue
            on = L["on"] and L["powered"]
            if L["kind"] == "room":
                r = rooms.setdefault((L["room"], L["z"]), [False])
                r[0] = r[0] or on
                continue
            x, y, z = L["lx"], L["ly"], L["lz"]
            loc = self.tile(x, y, z).translation.copy()
            if (x, y) == (L["x"], L["y"]):          # a wall lamp hangs on its wall
                f = flags.get((L["x"], L["y"], L["z"], L["sprite"]), set())
                for flag, (dx, dy) in (("attachedN", (0, 0.4)), ("attachedS", (0, -0.4)), ("attachedW", (-0.4, 0)),
                                       ("attachedE", (0.4, 0))):
                    if flag in f:
                        loc.x += dx; loc.y += dy
            loc.z += self._lamp_height(L["sprite"])
            radius = max(L["radius"], 1)
            ob = self._light("PZL_" + L["sprite"], "lamp", z, loc, L["rgb"], LAMP_W * radius, on)
            ob.data.use_custom_distance = True
            ob.data.cutoff_distance = radius
        for (room, z), (on,) in rooms.items():
            tiles = [(x, y) for (x, y, zz), r in self.rooms.items() if r == room and zz == z]
            for x0, y0, x1, y1 in self._rects(tiles):
                w, h = x1 - x0 + 1, y1 - y0 + 1
                c = (self.tile(x0, y0, z).translation + self.tile(x1, y1, z).translation) / 2
                c.z += LEVEL_M - 0.05
                self._light("PZL_room_" + room.partition("@")[0], "room", z, c, ROOM_RGB, ROOM_W * w * h, on, (w, h))

    def add_item(self, it):
        """An item lying in the world, as its 3D model, where and how the game has it."""
        k = (it["item"], it["tex"])
        if k not in self.meshes:
            info = items.resolve(it["item"], it["tex"], self.C.media_roots)
            if isinstance(info, str):
                self.meshes[k] = info
            else:
                try:
                    self.meshes[k] = items.mesh(info, lambda path: convert.material(path))
                except Exception as err:
                    self.meshes[k] = f"could not build ({err.__class__.__name__})"
        me = self.meshes[k]
        if isinstance(me, str):
            self.skip("ground item: " + me, it["item"]); return
        z = int(math.floor(it["z"]))
        ob = bpy.data.objects.new("PZI_" + it["item"].split(".")[-1], me)
        ob.matrix_world = Matrix.Translation((self.ox + (it["x"] - self.x1), self.oy - (it["y"] - self.y1),
                                              self.oz + it["z"] * LEVEL_M)) @ items.turn(it["rot"])
        ob["pz_item"] = it["item"]
        ob["pz_kind"] = "item"
        ob["pz_level"] = z
        ob["pz_tile"] = f"{int(it['x'])},{int(it['y'])},{z}"
        self.coll(z).objects.link(ob)
        self.counts["item"] += 1

    def add_eave(self, o):
        s = o["sprite"]
        sides = [ATTACHED[f] for f in o["flags"] if f in ATTACHED] or ["n"]
        side = sides[0]
        dx, dy = {"n": (0, -1), "s": (0, 1), "w": (-1, 0), "e": (1, 0)}[side]
        nb = self.roof_sprite.get((o["x"] + dx, o["y"] + dy, o["z"] + 1))
        drop = roofs.rate(self.roof_table.get(nb) if nb else None, LEVEL_M)
        self.place("eave", s, o, extra=(side, round(drop, 3)), meta={"pz_kind": "roof", "pz_key": f"area:eave:{s}:{side}"})
        self.counts["trim"] += 1

    def _gable_mesh(self, art, side, hs):
        """A gable piece on a tile edge, filled up to the roof line hs = heights at the edge's start, middle, end."""
        flat = self._flat(*art)
        c = sprites.body_columns(flat)
        if c:
            flat = flat[:, c[0]:c[1] + 1]
        m = convert.material(self._tex(art[0], flat, f"_wall_{art[1]}_body"))
        ex, ey = EDGE_POS[side]
        pts = []
        for t, h in zip((0.0, 0.5, 1.0), hs):
            p = (t - 0.5, ey) if side in ("n", "s") else (ex, t - 0.5)
            pts.append((p, max(h, 0.0)))
        verts, uvs, faces = [], [], []
        for (x, y), h in pts:
            verts += [(x, y, 0.0), (x, y, h)]
        for i in range(2):
            a = 2 * i
            faces.append((a, a + 2, a + 3, a + 1))
        loops = []
        for f in faces:
            for vi in f:
                t = (vi // 2) * 0.5
                loops.append((t, verts[vi][2] / sprites.WALL_M))
        me = convert._mesh(f"PZA_gable_{art[0]}_{side}", verts, faces, [(0, 0)] * len(loops), [m])
        for li, uv in enumerate(loops):
            me.uv_layers[0].data[li].uv = uv
        return me

    def add_gables(self):
        """Close the roof's open ends: map makers leave out the gable walls the game's camera never sees. Where a roof
        edge stands above its level's floor, the tile across has no roof, no wall stands there under the roof but one
        stands below it, the edge is filled up to the roof line with the building's cladding. Where the tile across has
        a flat roof or a floor at that level (map makers' shortcut on the sides the camera can't see) nothing is added."""
        n = 0
        for (x, y, z), fn in self.roof_h.items():
            for side, (dx, dy), pts in (("n", (0, -1), ((-0.5, -0.5), (0.0, -0.5), (0.5, -0.5))),
                                        ("s", (0, 1), ((-0.5, 0.5), (0.0, 0.5), (0.5, 0.5))),
                                        ("w", (-1, 0), ((-0.5, 0.5), (-0.5, 0.0), (-0.5, -0.5))),
                                        ("e", (1, 0), ((0.5, 0.5), (0.5, 0.0), (0.5, -0.5)))):
                if (x + dx, y + dy, z) in self.roof_h or (x + dx, y + dy, z) in self.topped:
                    continue                       # the roof goes on (also as a flat roof or a floor): no open end
                edge = phys(x, y, z, side)
                below = edge[:2] + (z - 1, edge[3])
                if edge in self.walls_at or below not in self.walls_at:
                    continue
                hs = tuple(round(float(fn(u, v)), 3) for u, v in pts)
                if max(hs) < 0.05:
                    continue
                a, b = faces(below)
                room = self.rooms.get(a) or self.rooms.get(b)
                art = self._most(self.clad.get(self.building(room)), edge[3]) if room else None
                if not art and below in self.wall_sprite:
                    art = (self.wall_sprite[below], edge[3])
                if not art:
                    continue
                k = ("gable", art, side, hs)
                if k not in self.meshes:
                    self.meshes[k] = self._gable_mesh(art, side, hs)
                ob = bpy.data.objects.new("PZA_gable", self.meshes[k])
                ob.matrix_world = self.tile(x, y, z)
                ob.update_tag()
                ob["pz_kind"] = "gable"            # a wall: stays with Roofs off, goes down with the walls
                ob["pz_cut"] = self.cut_flag(edge)
                ob["pz_level"] = z
                ob["pz_tile"] = f"{x},{y},{z}"
                ob["pz_sprite"] = art[0]
                self.coll(z).objects.link(ob)
                n += 1
        self.counts["gable"] = n

    def cut_posts(self):
        """A corner post goes down in Cutaway only when every wall meeting at its corner goes down."""
        for ob in self.posts:
            x, y, z = map(int, ob["pz_tile"].split(","))
            near = [self.walls_at[e] for e in ((x, y, z, "n"), (x - 1, y, z, "n"), (x, y, z, "w"), (x, y - 1, z, "w"))
                    if e in self.walls_at]
            ob["pz_cut"] = bool(near) and all(near)

    def keep_out_of_walls(self):
        """Move 3D models that poke through a wall on their own tile's edge back into the tile. Returns the count."""
        moved = 0
        for ob in self.models:
            x, y, z = map(int, ob["pz_tile"].split(","))
            c = self.tile(x, y, z).translation
            pts = [ob.matrix_world @ Vector(b) for b in ob.bound_box]
            lo = Vector([min(p[i] for p in pts) for i in range(3)])
            hi = Vector([max(p[i] for p in pts) for i in range(3)])
            dx = dy = 0.0
            over = hi.y - (c.y + 0.5)                       # north edge
            if (x, y, z, "n") in self.walls_at and 0.005 < over < PUSH_MAX_M:
                dy -= over + LAYER
            over = (c.y - 0.5) - lo.y                       # south edge = the next tile's north
            if (x, y + 1, z, "n") in self.walls_at and 0.005 < over < PUSH_MAX_M:
                dy += over + LAYER
            over = (c.x - 0.5) - lo.x                       # west edge
            if (x, y, z, "w") in self.walls_at and 0.005 < over < PUSH_MAX_M:
                dx += over + LAYER
            over = hi.x - (c.x + 0.5)                       # east edge = the next tile's west
            if (x + 1, y, z, "w") in self.walls_at and 0.005 < over < PUSH_MAX_M:
                dx -= over + LAYER
            if dx or dy:
                ob.matrix_world = Matrix.Translation((dx, dy, 0)) @ ob.matrix_world
                ob["pz_pushed"] = round(math.hypot(dx, dy), 3)
                moved += 1
        return moved

    def summary(self):
        c = self.counts
        text = (f"{self.name}: {c['wall']} walls, {c['attached']} doors/windows/fixtures, {c['roof']} roof tiles, "
                f"{c['floor']} floor tiles, {c['model']} 3D models, {c['tree']} trees, {c['plant']} grass/plant tufts, "
                f"{c['piece']} other, {c['vehicle']} vehicles, {c['item']} ground items, {c['trim']} roof trim / eaves, "
                f"{c['gable']} gable ends added, {c['light']} lights")
        if self.outside_only:
            text += f"; outside only: {c['inside']} pieces inside rooms left out"
        n = sum(sum(v.values()) for v in self.skipped.values())
        if n:
            text += f"; {n} skipped (see the system console)"
        return text

    def report(self):
        lines = [self.summary(), "  also: " + ", ".join(f"{v} {k}" for k, v in self.counts.items())]
        if getattr(self, "pushed", 0):
            lines.append(f"  {self.pushed} 3D models poked through a wall and were moved back into their tile")
        if "lights" in self.d and not self.d["lights"] and any(o["object"] == "LightSwitch" for o in self.d["objects"]):
            lines.append("  this export has no light data (mod 0.1.1 or older): export again with mod 0.1.2 for lights")
        if not any("@" in r for r in self.rooms.values() if r):
            lines.append("  this export has old room numbers (mod 0.1.0): rooms next to each other may share wallpaper;"
                         " export again with mod 0.1.1 for exact rooms")
        for reason, sp in sorted(self.skipped.items()):
            names = sorted(sp.items(), key=lambda kv: -kv[1])
            lines.append(f"  skipped - {reason}: {sum(sp.values())} ("
                         + ", ".join(f"{k} x{v}" for k, v in names[:15]) + (" ..." if len(names) > 15 else "") + ")")
        end = self.d.get("end")
        if end and end["missing"]:
            lines.append(f"  the export says {end['missing']} tiles were not loaded in-game")
        return lines


# ---------------------------------------------------------------- tools for scenes already built

CUT_M = 0.4         # cut / lowered walls keep this much height


WALLISH = ("edge", "post", "gable")
RAYS = ("visible_camera", "visible_diffuse", "visible_glossy", "visible_transmission", "visible_volume_scatter")


def cut_mesh(full):
    """The wall piece cut off CUT_M above its foot: same art, its lower part only (not squashed). Shared, cached."""
    name = full.name + "~cut"
    me = bpy.data.meshes.get(name)
    if me and me.get("pz_src") == full.name:
        return me
    me = full.copy()
    me.name = name
    me["pz_src"] = full.name
    zs = [v.co.z for v in full.vertices]
    if not zs:
        return me
    lo = min(zs)
    top = lo + CUT_M
    for v in me.vertices:
        v.co.z = min(v.co.z, top)
    for uvl in me.uv_layers:         # every piece's art runs v = 0 at its foot, in step with the height
        for li, loop in enumerate(me.loops):
            z0 = zs[loop.vertex_index]
            if z0 > top:
                uvl.data[li].uv[1] *= (top - lo) / (z0 - lo)
    return me


def _set_cut(ob, cut):
    if cut:
        if not ob.get("pz_full"):
            ob["pz_full"] = ob.data.name
            ob.data = cut_mesh(ob.data)
    elif ob.get("pz_full"):
        full = bpy.data.meshes.get(ob["pz_full"])
        if full:
            ob.data = full
        del ob["pz_full"]


def full_mesh(ob):
    """The piece's whole mesh, also while it is cut."""
    return bpy.data.meshes.get(ob.get("pz_full", "")) or ob.data


def _set_hidden(ob, hidden, shade):
    """Hide a piece. shade: it still casts its shadow (an upper floor or roof taken off the view keeps the rooms below
    in its shade, like the game), only the camera doesn't see it."""
    ghost = hidden and shade and ob.type == 'MESH'
    ob.hide_viewport = hidden and not ghost
    ob.hide_render = hidden and not ghost
    for r in RAYS:
        if hasattr(ob, r):
            setattr(ob, r, not ghost)
    if hasattr(ob, "visible_shadow"):
        ob.visible_shadow = ob.get("pz_shadow", True)
    ob.hide_select = ghost


def apply_walls(objects, mode, show_roofs=True, top_floor=31, shade=True, lights="GAME", strength=1.0):
    """Walls FULL / CUT (only walls between the camera and a room, like the game) / DOWN (all) on the top floor in
    view (floors below keep full walls, like the game); floors above top_floor and roofs (Roofs off) taken out of
    view - with shade they still cast their shadow. Lights: GAME (on and powered in the game) / ALL / NONE.
    Works on objects the importer tagged."""
    objects = [ob for ob in objects if ob.get("pz_kind")]
    levels = [ob.get("pz_level", 0) for ob in objects if ob["pz_kind"] in WALLISH]
    top = min(top_floor, max(levels)) if levels else top_floor
    n = 0
    for ob in objects:
        kind = ob["pz_kind"]
        lvl = ob.get("pz_level", 0)
        if kind == "light":
            on = {"GAME": bool(ob.get("pz_on")), "ALL": True, "NONE": False}.get(lights, True)
            hide = lvl > top_floor or not on
            ob.hide_viewport = ob.hide_render = hide
            ob.data.energy = ob.get("pz_energy", ob.data.energy) * strength
            n += 1
            continue
        hidden = lvl > top_floor or (kind == "roof" and not show_roofs)
        cut = False
        if kind in WALLISH and lvl == top:
            if mode == "DOWN" or (mode == "CUT" and ob.get("pz_cut")):
                if ob.get("pz_role") in ("attached", "trim"):
                    hidden = True
                else:
                    cut = True
        if kind in WALLISH:
            ob.scale.z = 1.0            # scenes from before 0.6.2 squashed the walls instead of cutting them
            _set_cut(ob, cut)
        _set_hidden(ob, hidden, shade)
        n += 1
    return n


def _fixer():
    b = Builder.__new__(Builder)
    b.C, b.crops = service.ctx(), {}
    return b


def unfixed(objects):
    """sprite -> count of edge pieces imported without the wall-gap fix."""
    out = {}
    for ob in objects:
        if ob.get("pz_kind") == "edge" and not ob.get("pz_fixed"):
            out[ob["pz_sprite"]] = out.get(ob["pz_sprite"], 0) + 1
    return out


def _art(text):
    return tuple(text.split(":")) if text else None


def fix_walls(objects, sprites_to_fix, all_objects):
    """Crop the ticked sprites' panels to their edge's main-wall art and stretch it to the full metre."""
    b = _fixer()
    mains = {}
    for ob in all_objects:
        if ob.get("pz_kind") == "edge" and ob.get("pz_role") == "wall":
            x, y, z = map(int, ob["pz_tile"].split(","))
            for side in ob["pz_edge"].split(","):
                e = phys(x, y, z, side)
                if e not in mains or (ob["pz_sprite"].startswith("walls_") and not mains[e][0].startswith("walls_")):
                    mains[e] = (ob["pz_sprite"], side)
    cache, n = {}, 0
    for ob in objects:
        if ob.get("pz_kind") != "edge" or ob.get("pz_fixed") or ob["pz_sprite"] not in sprites_to_fix \
                or "," in ob["pz_edge"]:            # "," = a corner piece from an import before 0.5.0
            continue
        _set_cut(ob, False)                 # fix the whole piece; Apply walls cuts it again
        x, y, z = map(int, ob["pz_tile"].split(","))
        side = ob["pz_edge"].split(",")[0]
        main = mains.get(phys(x, y, z, side))
        crop = sprites.body_columns(b._flat(*main)) if main else None
        k = (ob["pz_sprite"], side, crop, ob.get("pz_front", ""), ob.get("pz_back", ""), bool(ob.get("pz_flip")))
        if k not in cache:
            cache[k] = b._edge_mesh(ob["pz_sprite"], side, crop, _art(k[3]), _art(k[4]), k[5])
        ob.data = cache[k]
        ob["pz_fixed"] = True
        n += 1
    return n


def two_face_material(front_path, back_path):
    """A panel showing one picture on its front face and another on its back face (cut-out by the front's alpha)."""
    import hashlib
    src = front_path + "|" + back_path
    key = "PZM2_" + os.path.basename(front_path)[:40] + "_" + hashlib.md5(src.encode()).hexdigest()[:8]
    m = bpy.data.materials.get(key)
    if m and m.get("pz_src") == src:
        return m
    m = bpy.data.materials.new(key)
    m["pz_src"] = src
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.9
    tf = nt.nodes.new("ShaderNodeTexImage"); tf.image = convert.image(front_path)
    tb = nt.nodes.new("ShaderNodeTexImage"); tb.image = convert.image(back_path)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = "RGBA"
    nt.links.new(geo.outputs["Backfacing"], mix.inputs["Factor"])
    nt.links.new(tf.outputs["Color"], mix.inputs["A"])
    nt.links.new(tb.outputs["Color"], mix.inputs["B"])
    nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
    nt.links.new(tf.outputs["Alpha"], bsdf.inputs["Alpha"])
    m.surface_render_method = "DITHERED"
    m.use_backface_culling = False
    return m


LIB_CATALOG = {"floor": "Floors", "edge": "Buildings", "roof": "Buildings", "post": "Buildings", "stairs": "Buildings",
               "tree": "Vegetation", "plant": "Vegetation"}


def library_status(objects):
    """[(key, kind, count, in_library)] for the pieces among objects."""
    L = service.lib()
    seen = {}
    for ob in objects:
        k = ob.get("pz_key")
        if k:
            e = seen.setdefault(k, [ob.get("pz_kind", ""), 0])
            e[1] += 1
    return [(k, kind, n, L.has(k)) for k, (kind, n) in sorted(seen.items())]


def add_to_library(keys, objects):
    """Save the ticked missing pieces: our own meshes (area:/tree: keys) as they are, others through the converter."""
    L = service.lib()
    by_key = {}
    for ob in objects:
        if ob.get("pz_key") in keys:
            by_key.setdefault(ob["pz_key"], ob)
    added = 0
    for k in keys:
        if L.has(k) or k not in by_key:
            continue
        src = by_key[k]
        if k.startswith(("area:", "tree:")):
            tmp = bpy.data.collections.new("pzss_libsave")
            try:
                ob = bpy.data.objects.new(k.replace(":", "_")[:60], full_mesh(src))
                tmp.objects.link(ob)
                sprite = src.get("pz_sprite", "")
                prev = convert.preview_png(service.ctx(), sprite) if sprite in service.ctx().index.sprites else None
                L.save(k, ob, LIB_CATALOG.get(src.get("pz_kind"), "Other"), src.get("pz_kind", "piece"), prev)
                bpy.data.objects.remove(ob, do_unlink=True)
            finally:
                bpy.data.collections.remove(tmp)
        else:
            service.add_to_library(k)
        added += 1
    return added
