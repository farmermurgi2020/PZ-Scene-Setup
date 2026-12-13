"""Build an area export in Blender: one collection per floor, 1 tile = 1 m, floors 2.47 m apart, PZ y (south) = -Y,
the area's north-west corner on the 3D cursor.

Per object (first that applies):
  Viewpoint 3D model             -> the library piece (placed exactly as the game places that sprite)
  roof                           -> skipped for now (batch 2: sloped roofs)
  floor / floor overlay          -> flat tile, overlays stacked a few mm higher
  wall edge (N, W or NW corner)  -> upright panel(s) on that tile edge, from the tile flags the game exported
  anything else                  -> the library piece (box, card, crossed cards for plants)
Overlay sprites (grime, wall detail, blends) go on the same surface as their object, a little in front.
Identical pieces share one mesh. build() is a generator: it yields a status line every few hundred objects.
"""
import math
import os

import bpy
from mathutils import Matrix

from . import convert, service, sprites, viewpoint

LEVEL_M = sprites.WALL_M
ROOF_TYPES = {"WestRoofB", "WestRoofM", "WestRoofT"}
FLOOR_FLAGS = {"solidfloor", "FloorOverlay"}
N_FLAGS = {"WallN", "WallNTrans", "DoorWallN", "doorN", "windowN", "WindowN", "HoppableN", "TallHoppableN",
           "attachedN", "climbSheetN"}
W_FLAGS = {"WallW", "WallWTrans", "DoorWallW", "doorW", "windowW", "WindowW", "HoppableW", "TallHoppableW",
           "attachedW", "climbSheetW"}
LAYER = 0.004        # floors stacked this much apart, wall overlays this much in front
VEH_TURN_SIGN, VEH_TURN_OFFSET = -1.0, 0.0     # vehicle yaw = sign * angleY + offset (degrees); check in test


def classify(C, o):
    s, F = o["sprite"], o["flags"]
    if C.vs_dir and viewpoint.has(C.vs_dir, s):
        return "model"
    if o["type"] in ROOF_TYPES or s.startswith("roofs_"):
        return "roof"
    if s not in C.index.sprites:
        return "missing"
    if F & FLOOR_FLAGS or s.startswith(("floors_", "blends_")):
        return "floor"
    if "WallNW" in F:
        return "wall_nw"
    if F & N_FLAGS:
        return "wall_n"
    if F & W_FLAGS:
        return "wall_w"
    return "piece"


class Builder:
    def __init__(self, data, name, origin, z_from, z_to, log):
        self.d, self.name, self.log = data, name, log
        self.ox, self.oy, self.oz = origin
        self.x1, self.y1 = data["header"]["area"][0], data["header"]["area"][1]
        self.z_from, self.z_to = z_from, z_to
        self.C = service.ctx(log=log)
        self.meshes = {}          # (kind, sprite) -> (mesh, base matrix)
        self.stack = {}           # (x, y, z) -> floors placed so far
        self.colls = {}
        self.counts = {"model": 0, "floor": 0, "wall": 0, "piece": 0, "vehicle": 0}
        self.skipped = {}         # reason -> {sprite: count}
        self.root = bpy.data.collections.new("AREA_" + name)
        bpy.context.scene.collection.children.link(self.root)

    # ------------------------------------------------------------ helpers
    def coll(self, z):
        if z not in self.colls:
            c = bpy.data.collections.new(f"{self.name} Floor {z}")
            self.root.children.link(c)
            self.colls[z] = c
        return self.colls[z]

    def tile(self, x, y, z):
        """Matrix to the tile centre on that floor."""
        return Matrix.Translation((self.ox + (x - self.x1) + 0.5, self.oy - ((y - self.y1) + 0.5), self.oz + z * LEVEL_M))

    def skip(self, reason, sprite):
        self.skipped.setdefault(reason, {})
        self.skipped[reason][sprite] = self.skipped[reason].get(sprite, 0) + 1

    def _tex(self, sprite, arr, suffix):
        path = os.path.join(self.C.tex_dir, f"{sprite}{suffix}.png")
        return path if os.path.isfile(path) else convert.save_png(arr, path)

    def _floor_mesh(self, sprite):
        m = convert.material(self._tex(sprite, sprites.floor(self.C.index.image(sprite)), ""), clip=True)
        return convert._mesh("PZA_" + sprite, [(-.5, -.5, 0), (.5, -.5, 0), (.5, .5, 0), (-.5, .5, 0)], [(0, 1, 2, 3)],
                             [(0, 0), (1, 0), (1, 1), (0, 1)], [m])

    def _wall_mesh(self, sprite, sides):
        """Panels on the tile's north edge (y = +0.5, west -> east) and/or west edge (x = -0.5, south -> north)."""
        full = self.C.index.image(sprite)
        h = sprites.WALL_M
        verts, faces, uvs, mats, fm = [], [], [], [], []
        for side in sides:
            flat, _ = sprites.wall(full, side)
            mats.append(convert.material(self._tex(sprite, flat, "_wall_" + side)))
            b = len(verts)
            if side == "n":
                verts += [(-.5, .5, 0), (.5, .5, 0), (.5, .5, h), (-.5, .5, h)]
            else:
                verts += [(-.5, -.5, 0), (-.5, .5, 0), (-.5, .5, h), (-.5, -.5, h)]
            faces.append((b, b + 1, b + 2, b + 3))
            uvs += [(0, 0), (1, 0), (1, 1), (0, 1)]
            fm.append(len(mats) - 1)
        return convert._mesh("PZA_" + sprite + "_" + "".join(sides), verts, faces, uvs, mats, face_mat=fm)

    def _library(self, key):
        """(mesh, matrix) of a library piece, placed as the game places it."""
        tmp = bpy.data.collections.new("pzss_area_tmp")
        try:
            ob = service.piece(key, tmp, exact=True)
            res = (ob.data, ob.matrix_world.copy())
            bpy.data.objects.remove(ob, do_unlink=True)
        finally:
            bpy.data.collections.remove(tmp)
        res[0].use_fake_user = False
        return res

    def mesh(self, kind, sprite):
        k = (kind, sprite)
        if k not in self.meshes:
            if kind in ("model", "piece"):
                self.meshes[k] = self._library(sprite)
            elif kind == "floor":
                self.meshes[k] = (self._floor_mesh(sprite), Matrix())
            else:
                sides = {"wall_n": ("n",), "wall_w": ("w",), "wall_nw": ("n", "w")}[kind]
                self.meshes[k] = (self._wall_mesh(sprite, sides), Matrix())
        return self.meshes[k]

    def place(self, kind, sprite, o, nudge=Matrix()):
        me, base = self.mesh(kind, sprite)
        ob = bpy.data.objects.new("PZA_" + sprite, me)
        ob.matrix_world = self.tile(o["x"], o["y"], o["z"]) @ nudge @ base
        ob["pz_sprite"] = sprite
        self.coll(o["z"]).objects.link(ob)
        return ob

    # ------------------------------------------------------------ objects
    def add_object(self, o):
        kind = classify(self.C, o)
        if kind == "roof":
            self.skip("roof (comes in batch 2)", o["sprite"]); return
        if kind == "missing":
            self.skip("sprite not found in the game or mod tile packs", o["sprite"]); return
        key = (o["x"], o["y"], o["z"])
        if kind == "floor":
            n = self.stack.get(key, 0)
            self.place("floor", o["sprite"], o, Matrix.Translation((0, 0, LAYER * (n + 1))))
            self.stack[key] = n + 1
            self.counts["floor"] += 1
        else:
            try:
                self.place(kind, o["sprite"], o)
            except Exception as err:            # a piece the converter can't make: skip it, keep building
                self.skip(f"could not convert ({err.__class__.__name__})", o["sprite"]); return
            self.counts["wall" if kind.startswith("wall") else kind] += 1
        for i, extra in enumerate(o["extras"], 1):
            self.add_extra(extra, kind, o, i)

    def add_extra(self, sprite, parent_kind, o, i):
        if sprite not in self.C.index.sprites:
            self.skip("overlay sprite not found", sprite); return
        try:
            if parent_kind == "floor":
                key = (o["x"], o["y"], o["z"])
                n = self.stack.get(key, 0)
                self.place("floor", sprite, o, Matrix.Translation((0, 0, LAYER * (n + 1))))
                self.stack[key] = n + 1
            elif parent_kind.startswith("wall"):
                d = LAYER * i
                nudge = {"wall_n": (0, -d, 0), "wall_w": (d, 0, 0), "wall_nw": (d, -d, 0)}[parent_kind]
                self.place(parent_kind, sprite, o, Matrix.Translation(nudge))
            else:
                self.skip("overlay on a 3D piece (not placed)", sprite)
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
        self.coll(z).objects.link(ob)
        self.counts["vehicle"] += 1

    # ------------------------------------------------------------ run
    def run(self):
        objs = [o for o in self.d["objects"] if self.z_from <= o["z"] <= self.z_to]
        total = len(objs) + len(self.d["vehicles"])
        for i, o in enumerate(objs):
            self.add_object(o)
            if i % 150 == 149:
                yield f"{i + 1} / {total} objects (floor {o['z']})"
        for v in self.d["vehicles"]:
            if self.z_from <= int(math.floor(v["z"])) <= self.z_to:
                self.add_vehicle(v)
        if self.d["items"]:
            self.skip("ground items (not placed yet)", f"{len(self.d['items'])} items")
        service.save_shape_cache()
        yield None

    def summary(self):
        c = self.counts
        text = (f"{self.name}: {c['model']} 3D models, {c['floor']} floor tiles, {c['wall']} wall panels, "
                f"{c['piece']} other pieces, {c['vehicle']} vehicles")
        n = sum(sum(v.values()) for v in self.skipped.values())
        if n:
            text += f"; {n} skipped (see the system console)"
        return text

    def report(self):
        lines = [self.summary()]
        for reason, sp in sorted(self.skipped.items()):
            names = sorted(sp.items(), key=lambda kv: -kv[1])
            lines.append(f"  skipped - {reason}: {sum(sp.values())} ("
                         + ", ".join(f"{k} x{v}" for k, v in names[:15]) + (" ..." if len(names) > 15 else "") + ")")
        end = self.d.get("end")
        if end and end["missing"]:
            lines.append(f"  the export says {end['missing']} tiles were not loaded in-game")
        return lines
