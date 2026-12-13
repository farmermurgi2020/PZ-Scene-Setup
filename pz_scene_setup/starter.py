"""The starter pack: resolved against the installed game and mods, so missing names are skipped.

For Viewpoint families one sprite per distinct piece is taken: sprites that are the same shape and colour (only turned,
shifted or raised) count once, and the one standing lowest is used.
"""
import re

from . import shapes, viewpoint

PLAN = [   # catalog, how, what, how many
    ("Fences & walls", "models", "fencing_01_", 30),
    ("Fences & walls", "sprites", ["fencing_01_56", "fencing_01_89"], 0),        # chain-link + razor-wire panels
    ("Military", "models", "location_military_generic_01_", 40),
    ("Military", "models", "location_military_tent_01_", 10),
    ("Street", "models", "street_decoration_01_", 25),
    ("Street", "models", "street_roadsigns_01_", 5),
    ("Street", "models", "trash_01_", 10),
    ("Furniture", "models", "furniture_seating_outdoor_01_", 8),
    ("Furniture", "models", "furniture_tables_low_01_", 6),
    ("Furniture", "models", "furniture_storage_01_", 8),
    ("Vegetation", "models", "vegetation_ornamental_01_", 10),
    ("Vegetation", "models", "vegetation_foliage_01_", 5),
    ("Vegetation", "prefix", "e_", 5),
    ("Floors", "prefix", "floors_exterior_street_01_", 4),
    ("Floors", "prefix", "blends_natural_01_", 6),
    ("Floors", "prefix", "floors_exterior_", 6),
    ("Vehicles", "vehicles", ["PickUpTruck_Camo", "PickUpVan_Camo", "PickUpVanLightsPolice", "CarLightsPolice",
                              "VanAmbulance", "PickUpTruck", "Van", "StepVan", "PickupBurnt", "CarNormalBurnt"], 0),
]


def _num(name):
    m = re.search(r"(\d+)$", name)
    return int(m.group(1)) if m else 0


def items(ctx, vehicles, shape_of=None):
    """[(key, catalog)] in build order."""
    out, seen = [], set()

    def add(key, cat):
        if key not in seen:
            seen.add(key)
            out.append((key, cat))
    binds = viewpoint.index(ctx.vs_dir)[0] if ctx.vs_dir else {}
    names = sorted(ctx.index.names())
    for cat, how, what, n in PLAN:
        if how == "models":
            groups = []                    # [shape info, sprite]
            for s in sorted((s for s in binds if s.startswith(what)), key=_num):
                inf = shape_of(s) if shape_of else None
                g = next((g for g in groups if inf and g[0] and shapes.same(g[0], inf)), None)
                if g is None:
                    groups.append([inf, s])
                elif inf[4] < g[0][4] - 0.01:          # keep the one standing lowest
                    g[:] = [inf, s]
            for _, s in groups[:n]:
                add(s, cat)
        elif how == "sprites":
            for s in what:
                if s in ctx.index.sprites:
                    add(s, cat)
        elif how == "prefix":
            for s in [s for s in names if s.startswith(what)][:n]:
                add(s, cat)
        elif how == "vehicles":
            for v in what:
                info = vehicles.get(v)
                if info:
                    add(f"vehicle:{v}:{info['skins'][0] if info['skins'] else ''}", cat)
    return out
