"""Turn look recipes (read_looks.py output) into model + texture file paths (read-only).

Usage:  python resolve.py <cast_dir> <server Zomboid.ini | save's mods.txt> [username ...]
Writes <cast_dir>/<username>.resolved.json and prints what was found / missing.

Search order = the game's: vanilla media first, then the server's Mods= list in order (later overrides earlier).
Each mod folder uses common/ plus its highest 42.x folder (or its plain media/ if it has no version folders).
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

GAME_MEDIA = ""     # set by configure(): <game folder>/media
WORKSHOP = ""       # set by configure(): steamapps/workshop/content/108600
MODEL_EXT = (".x", ".fbx", ".glb")


def configure(game_dir, workshop_dir):
    global GAME_MEDIA, WORKSHOP
    GAME_MEDIA, WORKSHOP = os.path.join(game_dir, "media"), workshop_dir


def version_key(name):
    return tuple(int(x) for x in re.findall(r"\d+", name))


def mod_media_roots(mod_dir):
    subs = [d for d in os.listdir(mod_dir) if os.path.isdir(os.path.join(mod_dir, d))]
    versions = sorted((d for d in subs if re.fullmatch(r"\d+(\.\d+)*", d)), key=version_key)
    roots = []
    if versions or "common" in subs:
        if "common" in subs: roots.append(os.path.join(mod_dir, "common", "media"))
        if versions: roots.append(os.path.join(mod_dir, versions[-1], "media"))
    else:
        roots.append(os.path.join(mod_dir, "media"))
    return [r for r in roots if os.path.isdir(r)]


def find_mod_dirs():
    """mod id -> mod folder (the one holding mod.info at its top or in a version folder)."""
    found = {}
    for item in (os.listdir(WORKSHOP) if WORKSHOP and os.path.isdir(WORKSHOP) else []):
        mods = os.path.join(WORKSHOP, item, "mods")
        if not os.path.isdir(mods): continue
        for m in os.listdir(mods):
            md = os.path.join(mods, m)
            for cand in [md] + [os.path.join(md, d) for d in os.listdir(md) if os.path.isdir(os.path.join(md, d))]:
                info = os.path.join(cand, "mod.info")
                if os.path.isfile(info):
                    for line in open(info, encoding="utf-8", errors="replace"):
                        if line.lower().startswith("id="):
                            found.setdefault(line.split("=", 1)[1].strip(), md)
                            break
    return found


def build_index(mod_ids):
    roots = [("vanilla", GAME_MEDIA)]
    dirs = find_mod_dirs()
    missing = [m for m in mod_ids if m not in dirs]
    for m in mod_ids:
        if m in dirs:
            roots += [(m, r) for r in mod_media_roots(dirs[m])]
    index = {}
    for owner, root in roots:
        for dp, _, files in os.walk(root):
            for f in files:
                rel = os.path.relpath(os.path.join(dp, f), root).replace("\\", "/").lower()
                index[rel] = (os.path.join(dp, f), owner)
    return index, roots, missing


def norm(p):
    return p.replace("\\", "/").strip().lower().lstrip("/")


def find_model(index, path):
    p = norm(path)
    if p.startswith("media/"): p = p[6:]
    if p.startswith("models_x/"): p = p[9:]
    if p.endswith(MODEL_EXT): p = p.rsplit(".", 1)[0]
    for base in ("models_x/", ""):
        for ext in MODEL_EXT:
            hit = index.get(base + p + ext) or (index.get(base + p) if p.endswith(MODEL_EXT) else None)
            if hit: return hit
    return None


def find_texture(index, path):
    p = norm(path)
    if p.startswith("media/"): p = p[6:]
    for cand in ("textures/" + p + ".png", "textures/" + p, p + ".png", p):
        if cand in index: return index[cand]
    return None


def clothing_xml(index, name):
    hit = index.get(f"clothing/clothingitems/{name.lower()}.xml")
    return (ET.parse(hit[0]).getroot(), hit[1]) if hit else (None, None)


def texts(root, tag):
    return [e.text.strip() for e in root.findall(tag) if e.text and e.text.strip()]


def hair_table(index, roots, kind):
    """name -> (model, texture, {hatCategory: altStyle}) from every hairStyles/beardStyles.xml, later wins."""
    table = {}
    for _, root in roots:
        f = os.path.join(root, "hairStyles", f"{kind}.xml")
        if not os.path.isfile(f): continue
        try:
            tree = ET.parse(f).getroot()
        except ET.ParseError:
            continue
        for sex in ("male", "female", "style"):
            for e in tree.findall(sex):
                n = (e.findtext("name") or "").strip()
                if not n: continue
                alts = {a.get("category"): a.get("style") for a in e.findall("alternate")}
                table[(sex, n)] = ((e.findtext("model") or "").strip(), (e.findtext("texture") or "").strip(), alts)
    return table


MASK_PARTS = ["Head", "Torso", "Pelvis", "LeftArm", "LeftHand", "RightArm", "RightHand", "LeftLeg", "LeftFoot",
              "RightLeg", "RightFoot", "Dress", "Chest", "Waist", "Belt", "Crotch"]   # CharacterMask$Part order


def mask_files(index, x):
    """Body areas this item hides: m_Masks numbers -> mask PNGs in m_MasksFolder (default Body/Masks)."""
    folder = (x.findtext("m_MasksFolder") or "").strip()
    if folder.lower() == "none":
        return []
    folder = norm(folder or "media/textures/Body/Masks")
    if folder.startswith("media/"): folder = folder[6:]
    out = []
    for m in x.findall("m_Masks"):
        if m.text and m.text.strip().isdigit() and int(m.text) < len(MASK_PARTS):
            hit = index.get(f"{folder}/{MASK_PARTS[int(m.text)].lower()}.png")
            if hit: out.append(hit[0])
    return out


def decal_info(index, name):
    """clothingDecals/<name>.xml -> texture file + rectangle (in the game's 256x256 coordinate space)."""
    hit = index.get(f"clothing/clothingdecals/{name.lower()}.xml")
    if not hit:
        return None
    d = ET.parse(hit[0]).getroot()
    tex = find_texture(index, (d.findtext("texture") or "").strip())
    rect = [int((d.findtext(k) or "0").strip()) for k in ("x", "y", "width", "height")]
    return {"texture": tex and tex[0], "rect256": rect}


def resolve(rec, index, roots):
    female = rec["female"]
    sex = "female" if female else "male"
    out = {"username": rec["username"], "character": rec["character"], "female": female, "parts": [], "missing": []}

    body = find_model(index, "Skinned/FemaleBody" if female else "Skinned/MaleBody")
    skin_name = f"Body/{'FemaleBody' if female else 'MaleBody'}{rec['body']['skinTexture'] + 1:02d}"
    skin = find_texture(index, skin_name)
    out["body"] = {"model": body and body[0], "texture": skin and skin[0], "textureFrom": skin and skin[1],
                   "skinColor": rec["body"].get("skinColor")}
    if not body: out["missing"].append("body model")
    if not skin: out["missing"].append(f"skin texture {skin_name}")

    hat_cat = None
    for w in rec["worn"]:
        v = w.get("visual", {})
        name = v.get("clothingItem")
        if not name:
            out["missing"].append(f"{w['location']}: {w['item']} has no clothing visual"); continue
        x, owner = clothing_xml(index, name)
        if x is None:
            out["missing"].append(f"{w['location']}: clothing item {name} not found"); continue
        model_path = (x.findtext("m_FemaleModel" if female else "m_MaleModel") or "").strip()
        model = find_model(index, model_path) if model_path else None
        choices = texts(x, "textureChoices")
        bases = texts(x, "m_BaseTextures")
        tex_path = None
        if choices:
            tex_path = choices[min(v.get("textureChoice", 0), len(choices) - 1)]
        elif bases:
            tex_path = bases[min(v.get("baseTexture", 0), len(bases) - 1)]
        tex = find_texture(index, tex_path) if tex_path else None
        tinted = (x.findtext("m_AllowRandomTint") or "").strip().lower() == "true"
        if (x.findtext("m_HatCategory") or "").strip():
            hat_cat = x.findtext("m_HatCategory").strip()
        part = {"location": w["location"], "item": w["item"], "clothingItem": name, "from": owner,
                "static": (x.findtext("m_Static") or "").strip().lower() == "true",
                "attachBone": (x.findtext("m_AttachBone") or "").strip() or None,
                "model": model and model[0], "texture": tex and tex[0],
                "tint": v.get("tint") if tinted else None, "decal": v.get("decal"),
                "masks": [m.text for m in x.findall("m_Masks") if m.text],
                "maskFiles": mask_files(index, x)}
        if v.get("decal"):
            part["decalInfo"] = decal_info(index, v["decal"])
        if model_path and not model: out["missing"].append(f"{name}: model {model_path}")
        if tex_path and not tex: out["missing"].append(f"{name}: texture {tex_path}")
        if not model_path: part["note"] = "no model (texture-only overlay on the body)"
        out["parts"].append(part)

    for kind, key, color in (("hairStyles", "hairModel", "hairColor"), ("beardStyles", "beardModel", "beardColor")):
        name = rec["body"].get(key)
        if not name or (kind == "beardStyles" and female): continue
        table = hair_table(index, roots, kind)
        entry = table.get((sex, name)) or table.get(("style", name))
        if not entry:
            out["missing"].append(f"{kind}: {name} not found"); continue
        model_path, tex_name, alts = entry
        shown = name
        if kind == "hairStyles" and hat_cat and alts.get(hat_cat) and alts[hat_cat] != name:
            shown = alts[hat_cat]
            alt = table.get((sex, shown))
            if alt: model_path, tex_name = alt[0], alt[1]
        model = find_model(index, model_path) if model_path else None
        tex = find_texture(index, tex_name) if tex_name else None
        out[key.replace("Model", "")] = {"style": name, "shownUnderHat": shown if shown != name else None,
                                         "model": model and model[0], "texture": tex and tex[0],
                                         "color": rec["body"].get(color)}
        if model_path and not model: out["missing"].append(f"{name}: model {model_path}")
    return out


def read_mod_list(path):
    """Mod ids in load order from a server .ini (Mods=a;b) or a single-player save's mods.txt (mod = a,)."""
    mods = []
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if line.startswith("Mods="):
            mods = [m.strip().lstrip("\\") for m in line[5:].split(";") if m.strip()]
        elif re.match(r"mod\s*=", line):
            m = line.split("=", 1)[1].strip().rstrip(",").strip().lstrip("\\")
            if m:
                mods.append(m)
    return mods


def resolve_all(cast, mod_list_file, only=(), log=print):
    mods = read_mod_list(mod_list_file) if mod_list_file else []
    index, roots, missing_mods = build_index(mods)
    log(f"[resolve] {len(mods)} mods, {len(roots)} media folders, {len(index)} files indexed;"
        f" {len(missing_mods)} mod ids not found locally")
    results = {}
    for f in sorted(os.listdir(cast)):
        if not f.endswith(".json") or f.endswith(".resolved.json") or f == "source.json": continue
        rec = json.load(open(os.path.join(cast, f), encoding="utf-8"))
        if "username" not in rec or (only and rec["username"] not in only): continue
        res = resolve(rec, index, roots)
        json.dump(res, open(os.path.join(cast, rec["username"] + ".resolved.json"), "w", encoding="utf-8"), indent=2)
        log(f"== {rec['username']}: {len(res['parts'])} parts, {len(res['missing'])} missing")
        for m in res["missing"]:
            log("   missing: " + str(m))
        results[rec["username"]] = {"parts": len(res["parts"]), "missing": len(res["missing"])}
    if missing_mods:
        log("[resolve] mod ids not found locally: " + ", ".join(missing_mods[:30]))
    return results, missing_mods


def main():
    resolve_all(sys.argv[1], sys.argv[2], set(sys.argv[3:]))


if __name__ == "__main__":
    main()
