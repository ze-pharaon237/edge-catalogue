#!/usr/bin/env python3
"""Construit le catalogue dans _site/.

1. Liste les repos publics de OWNER qui portent le topic TOPIC.
2. Pour chacun, prend les MAX_VERSIONS dernières releases ayant un asset .crx.
3. Lit l'ID, le nom, la version et l'icône directement dans le CRX.
4. Copie site/, remplit site/index.html avec les données (titre, extensions),
   écrit update.xml et copie les CRX.

La page elle-même (HTML, CSS, JS) se modifie dans site/, pas ici.

Aucune dépendance : bibliothèque standard Python uniquement.
"""
import html
import io
import json
import os
import re
import shutil
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "_site"


# --- Configuration ----------------------------------------------------------

def load_config():
    cfg = {"TOPIC": "edge-extension", "MAX_VERSIONS": "5",
           "INCLUDE_PRERELEASES": "false", "TITLE": "Extensions Edge"}
    env_file = ROOT / "catalogue.env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                cfg[key.strip()] = value.strip().strip('"')
    for key in cfg:
        if os.environ.get(key):
            cfg[key] = os.environ[key]
    cfg["MAX_VERSIONS"] = int(cfg["MAX_VERSIONS"])
    cfg["INCLUDE_PRERELEASES"] = cfg["INCLUDE_PRERELEASES"].lower() == "true"
    cfg["OWNER"] = os.environ.get("OWNER") or os.environ.get("GITHUB_REPOSITORY_OWNER")
    if not cfg["OWNER"]:
        sys.exit("OWNER manquant (ex. OWNER=mon-compte python3 build.py)")
    cfg["SITE_URL"] = (os.environ.get("SITE_URL") or "http://localhost:8080").rstrip("/")
    return cfg


# --- GitHub -----------------------------------------------------------------

def fetch(url):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "edge-catalogue"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers)) as resp:
        return resp.read()


def api(path):
    return json.loads(fetch("https://api.github.com" + path))


def find_repos(owner, topic):
    repos, page = [], 1
    while batch := api(f"/users/{owner}/repos?per_page=100&page={page}&type=owner"):
        repos += [r for r in batch if topic in r.get("topics", []) and not r["archived"]]
        page += 1
    return sorted(repos, key=lambda r: r["name"])


def find_releases(repo, max_versions, prereleases):
    found = []
    for rel in api(f"/repos/{repo['full_name']}/releases?per_page=100"):
        if rel["draft"] or (rel["prerelease"] and not prereleases):
            continue
        asset = next((a for a in rel["assets"] if a["name"].endswith(".crx")), None)
        if asset:
            found.append((rel, asset))
        if len(found) == max_versions:
            break
    return found


# --- Lecture d'un CRX3 ------------------------------------------------------

def varint(buf, i):
    value = shift = 0
    while True:
        byte = buf[i]
        i += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, i


def proto_fields(buf):
    """Parcourt un message protobuf : (numéro de champ, valeur brute)."""
    i = 0
    while i < len(buf):
        key, i = varint(buf, i)
        kind = key & 7
        if kind == 0:
            value, i = varint(buf, i)
        elif kind == 2:
            size, i = varint(buf, i)
            value, i = buf[i:i + size], i + size
        elif kind == 1:
            value, i = buf[i:i + 8], i + 8
        elif kind == 5:
            value, i = buf[i:i + 4], i + 4
        else:
            raise ValueError("en-tête CRX illisible")
        yield key >> 3, value


def read_crx(data):
    """Renvoie (id de l'extension, manifest, zip du contenu)."""
    if data[:4] != b"Cr24" or struct.unpack("<I", data[4:8])[0] != 3:
        raise ValueError("pas un CRX3")
    size = struct.unpack("<I", data[8:12])[0]
    header = data[12:12 + size]
    signed_data = next(v for k, v in proto_fields(header) if k == 10000)
    crx_id = next(v for k, v in proto_fields(signed_data) if k == 1)
    ext_id = "".join("abcdefghijklmnop"[int(c, 16)] for c in crx_id.hex())
    zf = zipfile.ZipFile(io.BytesIO(data[12 + size:]))
    manifest = json.loads(zf.read("manifest.json").decode("utf-8-sig"))
    return ext_id, manifest, zf


def localize(text, manifest, zf):
    """Résout les textes __MSG_xxx__ via _locales/<default_locale>/messages.json."""
    match = re.fullmatch(r"__MSG_(\w+)__", text or "")
    if not match:
        return text or ""
    locale = manifest.get("default_locale", "en")
    try:
        messages = json.loads(zf.read(f"_locales/{locale}/messages.json").decode("utf-8-sig"))
    except KeyError:
        return text
    for key, entry in messages.items():
        if key.lower() == match.group(1).lower():
            return entry["message"]
    return text


def save_icon(ext_id, manifest, zf):
    icons = manifest.get("icons") or {}
    if not icons:
        return None
    path = icons[max(icons, key=int)].lstrip("/")
    name = f"{ext_id}{Path(path).suffix}"
    (OUT / "icons" / name).write_bytes(zf.read(path))
    return f"icons/{name}"


# --- Collecte ---------------------------------------------------------------

def version_key(version):
    return [int(part) for part in version.split(".")]


def collect(cfg):
    extensions, seen_ids = [], {}
    for repo in find_repos(cfg["OWNER"], cfg["TOPIC"]):
        ext = None
        for rel, asset in find_releases(repo, cfg["MAX_VERSIONS"], cfg["INCLUDE_PRERELEASES"]):
            label = f"{repo['name']} {rel['tag_name']}"
            try:
                data = fetch(asset["browser_download_url"])
                ext_id, manifest, zf = read_crx(data)
            except Exception as err:  # un CRX cassé ne doit pas bloquer tout le catalogue
                print(f"::warning::{label} : CRX ignoré ({err})")
                continue
            if ext is None:
                if ext_id in seen_ids:
                    print(f"::warning::{label} : ID {ext_id} déjà utilisé par {seen_ids[ext_id]}, repo ignoré")
                    break
                ext = {
                    "id": ext_id,
                    "repo": repo,
                    "name": localize(manifest.get("name"), manifest, zf) or repo["name"],
                    "description": localize(manifest.get("description"), manifest, zf)
                                   or repo.get("description") or "",
                    "icon": save_icon(ext_id, manifest, zf),
                    "versions": [],
                }
            elif ext_id != ext["id"]:
                print(f"::warning::{label} : ID {ext_id} ≠ {ext['id']} (clé .pem changée ?), version ignorée")
                continue
            version = manifest["version"]
            if any(v["version"] == version for v in ext["versions"]):
                continue
            filename = f"{repo['name']}-{version}.crx"
            (OUT / "crx" / filename).write_bytes(data)
            ext["versions"].append({
                "version": version,
                "date": (rel["published_at"] or rel["created_at"])[:10],
                "url": f"{cfg['SITE_URL']}/crx/{filename}",
                "notes": rel["html_url"],
            })
        if ext and ext["versions"]:
            ext["versions"].sort(key=lambda v: version_key(v["version"]), reverse=True)
            seen_ids[ext["id"]] = repo["name"]
            extensions.append(ext)
            print(f"{repo['name']} : {ext['id']} — versions {', '.join(v['version'] for v in ext['versions'])}")
    return extensions


# --- Génération -------------------------------------------------------------

def write_update_xml(extensions):
    apps = "".join(
        f"  <app appid='{e['id']}'>\n"
        f"    <updatecheck codebase='{html.escape(e['versions'][0]['url'])}' version='{e['versions'][0]['version']}' />\n"
        f"  </app>\n"
        for e in extensions
    )
    (OUT / "update.xml").write_text(
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        "<gupdate xmlns='http://www.google.com/update2/response' protocol='2.0'>\n"
        f"{apps}</gupdate>\n",
        encoding="utf-8",
    )


def write_index(cfg, extensions):
    """Remplit site/index.html : le titre et les données lues par catalogue.js."""
    data = {
        "siteUrl": cfg["SITE_URL"],
        "extensions": [
            {
                "id": e["id"],
                "name": e["name"],
                "description": e["description"],
                "icon": e["icon"],
                "repo": {"name": e["repo"]["name"], "url": e["repo"]["html_url"]},
                "versions": e["versions"],
            }
            for e in extensions
        ],
    }
    # « </ » échappé : le JSON ne peut pas fermer la balise <script> qui le contient
    payload = json.dumps(data, ensure_ascii=False, indent=2).replace("</", "<\\/")
    page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    for placeholder in ("__TITLE__", "__CATALOGUE__"):
        if placeholder not in page:
            sys.exit(f"site/index.html : {placeholder} introuvable")
    page = page.replace("__TITLE__", html.escape(cfg["TITLE"])).replace("__CATALOGUE__", payload)
    (OUT / "index.html").write_text(page, encoding="utf-8")


def main():
    cfg = load_config()
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "crx").mkdir(parents=True)
    (OUT / "icons").mkdir()
    # site/ tel quel (page, style, script) ; index.html est ensuite rempli par write_index
    shutil.copytree(ROOT / "site", OUT, dirs_exist_ok=True)
    extensions = collect(cfg)
    write_update_xml(extensions)
    write_index(cfg, extensions)
    print(f"{len(extensions)} extension(s) → {OUT}")


if __name__ == "__main__":
    main()
