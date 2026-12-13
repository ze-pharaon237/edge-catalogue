#!/usr/bin/env python3
"""Contrôle de version d'une PR d'extension (appelé par check-version.yml).

Usage : check_version.py FICHIER --base BASE.json --latest X.Y.Z [--no-release]

- FICHIER : le fichier qui porte la version (manifest.json, src/manifest.json, package.json).
- --base : le même fichier sur la branche cible (main) ; absent ou vide si le fichier n'y existe pas.
- --latest : la plus haute release publiée (vide s'il n'y en a pas).
- --no-release : la PR a le label « sans-release ».

Règles :
- la version est valide pour Edge (1 à 4 entiers de 0 à 65535, sans zéro en tête) ;
- avec package.json, package-lock.json porte la même version ;
- sans le label : version > celle de main et > la dernière release ;
- avec le label : version inchangée par rapport à main.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

LABEL = "sans-release"
PART = r"(0|[1-9][0-9]{0,4})"
VALID = re.compile(rf"^{PART}(\.{PART}){{0,3}}$")


def parse(v):
    t = [int(x) for x in v.split(".")]
    return tuple(t + [0] * (4 - len(t)))


def read_version(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    v = data.get("version") if isinstance(data, dict) else None
    return v if isinstance(v, str) else None


def check(file, base_file, latest, no_release):
    """Renvoie (erreurs, message de succès)."""
    errors = []
    version = read_version(file)
    if version is None:
        return [f"Pas de champ \"version\" lisible dans {file}."], ""
    if not VALID.match(version) or any(int(x) > 65535 for x in version.split(".")):
        errors.append(f"Version « {version} » invalide pour Edge : 1 à 4 nombres de 0 à 65535 séparés par des points.")
        return errors, ""

    lock = Path(file).parent / "package-lock.json"
    if Path(file).name == "package.json" and lock.exists():
        data = json.loads(lock.read_text(encoding="utf-8"))
        lv = {data.get("version"), data.get("packages", {}).get("", {}).get("version")}
        if lv != {version}:
            errors.append(
                f"package-lock.json ({', '.join(sorted(str(x) for x in lv))}) ne suit pas package.json ({version}). "
                "Utiliser `npm version X.Y.Z --no-git-tag-version`, qui met les deux à jour."
            )

    base = read_version(base_file) if base_file else None
    if no_release:
        if base is not None and version != base:
            errors.append(
                f"Label « {LABEL} » mais la version change ({base} → {version}). "
                f"Retirer le label pour publier, ou remettre la version à {base}."
            )
        return errors, f"PR sans release : version inchangée ({version})."

    if base is not None and parse(version) <= parse(base):
        errors.append(
            f"La version ({version}) doit dépasser celle de main ({base}). "
            f"L'augmenter (voir VERSIONING.md), ou mettre le label « {LABEL} » si la PR ne doit rien publier."
        )
    if latest and parse(version) <= parse(latest):
        errors.append(f"La version ({version}) doit dépasser la dernière release ({latest}).")
    return errors, f"Nouvelle version : {base or 'aucune'} → {version} (dernière release : {latest or 'aucune'}). Le merge la publiera."


def main():
    p = argparse.ArgumentParser()
    p.add_argument("file")
    p.add_argument("--base", default="")
    p.add_argument("--latest", default="")
    p.add_argument("--no-release", action="store_true")
    a = p.parse_args()
    errors, ok = check(a.file, a.base, a.latest.strip().removeprefix("v"), a.no_release)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    lines = [f"- ❌ {e}" for e in errors] or [f"- ✅ {ok}"]
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### Contrôle de version\n" + "\n".join(lines) + "\n")
    for e in errors:
        print(f"::error::{e}")
    if not errors:
        print(f"::notice::{ok}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
