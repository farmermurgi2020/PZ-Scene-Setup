"""Read character looks from a PZ Build 42 server players.db (read-only).

Usage:  py -3 read_looks.py <players.db> <out_dir> [username ...]
Writes one <username>.json look recipe per player plus looks_summary.txt.
Works on server saves (networkPlayers, by username) and single-player saves (localPlayers, keyed by character name).

Layout (from the game's own load code, worldversion 251):
  SurvivorDesc  -> HumanVisual (body: colours, skin, hair, beard)
  -> inventory ItemContainer (length-prefixed items; clothing carries an ItemVisual)
  -> ... -> IsoPlayer worn list: byte count, then (location string, short index into saved items).
"""
import json
import os
import re
import sqlite3
import struct
import sys


class Buf:
    def __init__(self, data, pos=0):
        self.d, self.p = data, pos

    def u8(self):
        v = self.d[self.p]; self.p += 1; return v

    def i8(self):
        v = struct.unpack_from(">b", self.d, self.p)[0]; self.p += 1; return v

    def i16(self):
        v = struct.unpack_from(">h", self.d, self.p)[0]; self.p += 2; return v

    def i32(self):
        v = struct.unpack_from(">i", self.d, self.p)[0]; self.p += 4; return v

    def f32(self):
        v = struct.unpack_from(">f", self.d, self.p)[0]; self.p += 4; return v

    def s(self):
        n = self.i16()
        if n <= 0:
            return None if n < 0 else ""
        v = self.d[self.p:self.p + n].decode("utf-8", "replace"); self.p += n; return v

    def rgb(self):
        return "#%02x%02x%02x" % (self.u8(), self.u8(), self.u8())


def read_desc(b):
    d = {"id": b.i32(), "forename": b.s(), "surname": b.s(), "torso": b.s()}
    d["female"] = b.i32() == 1
    d["profession"] = b.s()
    if b.i32() == 1:
        d["traits"] = [b.s() for _ in range(b.i32())]
    perks = b.i32()
    for _ in range(perks):
        b.s(); b.i32()          # perk name, xp boost
    d["voice"] = b.s(); d["voicePitch"] = round(b.f32(), 3); d["voiceType"] = b.i32()
    return d


def read_human_visual(b):
    v = {}
    f = b.u8()
    if f & 4: v["hairColor"] = b.rgb()
    if f & 2: v["beardColor"] = b.rgb()
    if f & 8: v["skinColor"] = b.rgb()
    v["bodyHair"] = b.i8(); v["skinTexture"] = b.i8(); b.i8()  # zombieRotStage
    if f & 64: v["skinTextureName"] = b.s()
    if f & 16: v["beardModel"] = b.s()
    if f & 32: v["hairModel"] = b.s()
    for _ in range(3):  # blood, dirt, holes on the body
        n = b.u8()
        b.p += n
    body_visuals = [read_item_visual(b) for _ in range(b.u8())]
    if body_visuals: v["bodyVisuals"] = body_visuals
    v["nonAttachedHair"] = b.s()
    f2 = b.u8()
    if f2 & 4: v["naturalHairColor"] = b.rgb()
    if f2 & 2: v["naturalBeardColor"] = b.rgb()
    return v


def read_item_visual(b):
    f = b.u8()
    v = {"fullType": b.s(), "alternateModel": b.s(), "clothingItem": b.s()}
    if f & 1: v["tint"] = b.rgb()
    if f & 2: v["baseTexture"] = b.i8()
    if f & 4: v["textureChoice"] = b.i8()
    if f & 8: v["hue"] = round(b.f32(), 3)
    if f & 16: v["decal"] = b.s()
    wear = {}
    for name in ("blood", "dirt", "holes", "basicPatches", "denimPatches", "leatherPatches"):
        vals = list(b.d[b.p + 1:b.p + 1 + b.d[b.p]]); b.p += 1 + len(vals)
        if any(vals): wear[name] = sum(1 for x in vals if x)
    if wear: v["wearPartsAffected"] = wear
    return {k: x for k, x in v.items() if x not in (None, "")}


TYPE_RE = re.compile(rb"([A-Za-z0-9_]{1,40}\.[A-Za-z0-9_]{1,80})")


def find_visual(chunk, full_type):
    """Locate this item's ItemVisual inside its own bytes: flags byte + ReadString(fullType)."""
    enc = full_type.encode()
    key = struct.pack(">h", len(enc)) + enc
    i = chunk.find(key)
    while i > 0:
        try:
            b = Buf(chunk, i - 1)
            if b.d[b.p] < 32:
                v = read_item_visual(b)
                if v.get("fullType") == full_type:
                    return v
        except Exception:
            pass
        i = chunk.find(key, i + 1)
    return None


def read_inventory(b):
    b.s(); b.u8()                      # container type, explored
    items = []
    for _ in range(b.i16()):
        count = b.i32()
        length = b.i32()
        if not (1 <= count <= 5000 and 0 < length <= len(b.d) - b.p):
            raise ValueError(f"bad item group at byte {b.p - 8}")
        chunk = b.d[b.p:b.p + length]
        b.p += length
        m = TYPE_RE.search(chunk)
        full_type = m.group(1).decode() if m else "?"
        item = {"type": full_type}
        vis = find_visual(chunk, full_type) if m else None
        if vis:
            item["visual"] = vis
        for _ in range(count):
            items.append(item)
        b.p += 4 * (count - 1)         # ids of the identical copies
    return items


LOC_RE = re.compile(r"^[a-z0-9_]+:[A-Za-z0-9_]+$")


def find_worn(data, start, n_items):
    """Scan for the worn list: count byte, then (location string, short index) * count."""
    best = None
    for p in range(start, len(data) - 4):
        n = data[p]
        if not 1 <= n <= 40:
            continue
        try:
            b = Buf(data, p + 1)
            out = []
            for _ in range(n):
                loc = b.s()
                if not loc or not LOC_RE.match(loc):
                    raise ValueError
                idx = b.i16()
                if idx >= n_items:
                    raise ValueError
                if idx >= 0:            # -1 = empty slot (e.g. no bandage); the game skips it
                    out.append((loc, idx))
            if best is None or len(out) > len(best):
                best = out
            if len(out) >= 3:
                return out
        except Exception:
            continue
    return best or []


def _find_desc(data, forename):
    key = struct.pack(">h", len(forename)) + forename
    pos = data.find(key)
    while pos >= 4:
        try:
            b = Buf(data, pos - 4)
            desc = read_desc(b)
            if desc["voice"] and desc["voice"].startswith("Voice"):
                return desc, b
        except Exception:
            pass
        pos = data.find(key, pos + 1)
    return None


def parse_player(data, char_name):
    """The descriptor is found by the forename. A forename can hold spaces ("Farm Er" + "Murgi", 2026-12-13), so every
    split of the full name is tried, longest forename first."""
    words = char_name.strip().split(" ")
    for k in range(len(words), 0, -1):
        hit = _find_desc(data, " ".join(words[:k]).encode())
        if hit:
            desc, b = hit
            break
    else:
        raise ValueError("descriptor not found")
    visual = read_human_visual(b)
    items = read_inventory(b)
    worn = []
    for loc, idx in find_worn(data, b.p, len(items)):
        it = items[idx]
        worn.append({"location": loc, "item": it["type"], **({"visual": it["visual"]} if "visual" in it else {})})
    return desc, visual, worn, len(items)


def char_key(name):
    """File-safe key for a single-player character (SP saves have no username)."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name.strip()).strip("_") or "Player"


def player_rows(db):
    """(key, character name, dead, data) for every saved character: server players by username,
    single-player characters (localPlayers table) by their character name."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    rows = []
    if "networkPlayers" in tables:
        rows += [(char_key(u), n, d, data) for u, n, d, data in con.execute(
            "select username, name, isDead, data from networkPlayers order by username")]
    if "localPlayers" in tables:
        rows += [(char_key(n), n, d, data) for n, d, data in con.execute(
            "select name, isDead, data from localPlayers order by id")]
    con.close()
    # keys become file names: two names that clean to the same key get _2, _3 (in the fixed order above, so a
    # character keeps its key between fetches), and the fetch's own file names are never used as a key
    taken, out = set(RESERVED_KEYS), []
    for key, name, dead, data in rows:
        k, n = key, 1
        while k.lower() in taken:
            n += 1
            k = f"{key}_{n}"
        taken.add(k.lower())
        out.append((k, name, dead, data))
    return out


RESERVED_KEYS = {"source", "players", "roles", "looks_summary"}


def write_looks(db, out, only=()):
    """Write <key>.json for each chosen character (all if none chosen) plus looks_summary.txt; returns the summary lines."""
    os.makedirs(out, exist_ok=True)
    lines = []
    for user, name, dead, data in player_rows(db):
        if only and user not in only:
            continue
        try:
            desc, visual, worn, n_items = parse_player(data, name)
        except Exception as err:
            lines.append(f"{user}: FAILED ({err})")
            continue
        rec = {"username": user, "character": name.strip(), "dead": bool(dead),
               "female": desc["female"], "profession": desc["profession"], "voice": desc["voice"],
               "body": visual, "worn": worn, "inventoryItemCount": n_items}
        with open(os.path.join(out, f"{user}.json"), "w", encoding="utf-8") as fh:
            json.dump(rec, fh, indent=2)
        lines.append(f"== {user} ({name.strip()}){' [dead]' if dead else ''} - "
                     f"{'female' if desc['female'] else 'male'}, skin #{visual.get('skinTexture')}"
                     f"{' ' + visual['skinTextureName'] if 'skinTextureName' in visual else ''}, "
                     f"skin colour {visual.get('skinColor')}, hair {visual.get('hairModel')} {visual.get('hairColor')}, "
                     f"beard {visual.get('beardModel')} {visual.get('beardColor')}")
        for w in worn:
            v = w.get("visual", {})
            extra = " ".join(f"{k}={v[k]}" for k in ("clothingItem", "tint", "textureChoice", "baseTexture", "decal") if k in v)
            lines.append(f"   {w['location']:<28} {w['item']:<40} {extra}")
    with open(os.path.join(out, "looks_summary.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return lines


def main():
    print("\n".join(write_looks(sys.argv[1], sys.argv[2], set(sys.argv[3:]))))


if __name__ == "__main__":
    main()
