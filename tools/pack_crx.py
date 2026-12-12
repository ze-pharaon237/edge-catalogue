#!/usr/bin/env python3
"""Empaquette un dossier d'extension en CRX3 signé (RSA-SHA256).

Usage : pack_crx.py DOSSIER CLE.pem SORTIE.crx [--exclude "motif1<retour ligne>motif2"]

Toujours exclus : les entrées du dossier dont le nom commence par « . », et les *.pem.
Un motif (fnmatch) exclut un fichier s'il correspond à son chemin ou à l'un de ses
dossiers parents, ex. « pets/*/src » ou « README.md ».

Affiche les journaux sur stderr et l'ID de l'extension sur stdout.
Dépendance : la commande openssl.
"""
import argparse
import fnmatch
import hashlib
import io
import struct
import subprocess
import sys
import zipfile
from pathlib import Path


def excluded(rel, patterns):
    parts = rel.split("/")
    if parts[0].startswith(".") or rel.endswith(".pem"):
        return True
    prefixes = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    return any(fnmatch.fnmatch(p, pat) for p in prefixes for pat in patterns)


def make_zip(src, patterns):
    buf, files = io.BytesIO(), []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(src.rglob("*")):
            rel = path.relative_to(src).as_posix()
            if path.is_file() and not excluded(rel, patterns):
                zf.write(path, rel)
                files.append(rel)
    return buf.getvalue(), files


def varint(n):
    out = bytearray()
    while True:
        byte, n = n & 0x7F, n >> 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def field(number, data):
    """Champ protobuf de type « bytes »."""
    return varint(number << 3 | 2) + varint(len(data)) + data


def openssl(*args, data=None):
    return subprocess.run(["openssl", *args], input=data, check=True, capture_output=True).stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("key", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--exclude", default="")
    args = parser.parse_args()

    if not (args.directory / "manifest.json").is_file():
        sys.exit(f"{args.directory}/manifest.json introuvable")
    patterns = [p.strip() for p in args.exclude.splitlines() if p.strip()]
    archive, files = make_zip(args.directory, patterns)

    public_key = openssl("pkey", "-in", str(args.key), "-pubout", "-outform", "DER")
    crx_id = hashlib.sha256(public_key).digest()[:16]
    signed_data = field(1, crx_id)
    signature = openssl(
        "dgst", "-sha256", "-sign", str(args.key),
        data=b"CRX3 SignedData\x00" + struct.pack("<I", len(signed_data)) + signed_data + archive,
    )
    header = field(2, field(1, public_key) + field(2, signature)) + field(10000, signed_data)
    args.output.write_bytes(b"Cr24" + struct.pack("<II", 3, len(header)) + header + archive)

    ext_id = "".join("abcdefghijklmnop"[int(c, 16)] for c in crx_id.hex())
    print("\n".join(f"  {f}" for f in files), file=sys.stderr)
    print(f"{args.output} : {len(files)} fichiers, {args.output.stat().st_size} octets, ID {ext_id}", file=sys.stderr)
    print(ext_id)


if __name__ == "__main__":
    main()
