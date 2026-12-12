#!/usr/bin/env python3
"""Construit le catalogue dans _site/.

1. Liste les repos publics de OWNER qui portent le topic TOPIC.
2. Pour chacun, prend les MAX_VERSIONS dernières releases ayant un asset .crx.
3. Lit l'ID, le nom, la version et l'icône directement dans le CRX.
4. Génère index.html, update.xml et copie les CRX.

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


def edge_policy(cfg, extensions):
    settings = {"*": {"install_sources": [f"{cfg['SITE_URL']}/*"]}}
    for e in extensions:
        settings[e["id"]] = {"installation_mode": "allowed"}
    value = json.dumps(settings, separators=(",", ":"))
    return (
        '$k = "HKLM:\\SOFTWARE\\Policies\\Microsoft\\Edge"\n'
        "if (!(Test-Path $k)) { New-Item -Path $k -Force | Out-Null }\n"
        f"New-ItemProperty -Path $k -Name ExtensionSettings -PropertyType String -Value '{value}' -Force | Out-Null"
    )


def card(e):
    esc = html.escape
    latest, older = e["versions"][0], e["versions"][1:]
    icon = (f'<img class="icon" src="{esc(e["icon"])}" alt="">' if e["icon"]
            else '<div class="icon placeholder"></div>')
    older_html = ""
    if older:
        rows = "".join(
            f'<li><a href="{esc(v["url"])}">v{esc(v["version"])}</a>'
            f'<span>{esc(v["date"])}</span><a class="notes" href="{esc(v["notes"])}">notes</a></li>'
            for v in older
        )
        older_html = f'<details><summary>Versions précédentes ({len(older)})</summary><ul>{rows}</ul></details>'
    return f"""
    <article class="card">
      <header>
        {icon}
        <div>
          <h2>{esc(e["name"])}</h2>
          <p class="meta"><a href="{esc(e["repo"]["html_url"])}">{esc(e["repo"]["name"])}</a> · <code>{e["id"]}</code></p>
        </div>
      </header>
      <p class="desc">{esc(e["description"])}</p>
      <div class="actions">
        <a class="install" href="{esc(latest["url"])}">Installer v{esc(latest["version"])}</a>
        <span class="date">{esc(latest["date"])}</span>
        <a class="notes" href="{esc(latest["notes"])}">notes de version</a>
      </div>
      {older_html}
    </article>"""


def write_index(cfg, extensions):
    esc = html.escape
    cards = "".join(card(e) for e in extensions) or '<p class="empty">Aucune extension publiée pour le moment.</p>'
    update_url = f'"update_url": "{cfg["SITE_URL"]}/update.xml"'
    page = f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(cfg["TITLE"])}</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <main>
    <h1>{esc(cfg["TITLE"])}</h1>
    <p class="lead">Cliquer sur « Installer » depuis cette page. Une ancienne version sera remise à jour automatiquement par Edge vers la dernière.</p>
    <section class="grid">{cards}
    </section>

    <section class="setup">
      <h2>Configuration</h2>
      <h3>Stratégie Edge (PowerShell administrateur)</h3>
      <p>À relancer quand une nouvelle extension apparaît dans le catalogue.</p>
      <div class="code"><button type="button" data-copy>Copier</button><pre>{esc(edge_policy(cfg, extensions))}</pre></div>
      <h3>Dans le <code>manifest.json</code> de chaque extension</h3>
      <div class="code"><button type="button" data-copy>Copier</button><pre>{esc(update_url)}</pre></div>
    </section>
  </main>
  <script>
    for (const btn of document.querySelectorAll("[data-copy]")) {{
      btn.onclick = async () => {{
        await navigator.clipboard.writeText(btn.nextElementSibling.textContent);
        btn.textContent = "Copié";
        setTimeout(() => (btn.textContent = "Copier"), 1500);
      }};
    }}
  </script>
</body>
</html>
"""
    (OUT / "index.html").write_text(page, encoding="utf-8")


def main():
    cfg = load_config()
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "crx").mkdir(parents=True)
    (OUT / "icons").mkdir()
    shutil.copy(ROOT / "site" / "style.css", OUT / "style.css")
    extensions = collect(cfg)
    write_update_xml(extensions)
    write_index(cfg, extensions)
    print(f"{len(extensions)} extension(s) → {OUT}")


if __name__ == "__main__":
    main()
