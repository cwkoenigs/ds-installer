"""Build a portable release from a reviewed commit. No local Git history or secrets."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def git(*cmd):
    return subprocess.check_output(["git", "-C", str(ROOT), *cmd])


def bundle(destination, ref="HEAD"):
    revision = git("rev-parse", "--verify", ref + "^{commit}").decode().strip()
    entries = {}
    for row in git("ls-tree", "-rz", revision).split(b"\0"):
        if not row:
            continue
        meta, raw_name = row.split(b"\t", 1)
        mode, kind, oid = meta.decode().split()
        name = raw_name.decode()
        if (
            mode not in ("100644", "100755")
            or kind != "blob"
            or name.startswith(
                (
                    "public/",
                    ".runtime/",
                    ".sites/",
                    ".sources/",
                    ".venv/",
                    "dist/",
                    ".env",
                    ".vercel/",
                    "work-documents/",
                    "work-draft/",
                )
            )
            or name == "seed.toml"
            or name.endswith((".key", ".pem", ".zip", ".pyc"))
        ):
            raise ValueError("Unexpected release path: " + name)
        entries[name] = (git("cat-file", "blob", oid), mode == "100755")
    manifest = {
        "version": 1,
        "revision": revision,
        "files": {k: hashlib.sha256(v[0]).hexdigest() for k, v in entries.items()},
    }
    entries["PACKAGE.json"] = (json.dumps(manifest, indent=2, sort_keys=True).encode() + b"\n", False)
    destination.parent.mkdir(exist_ok=True, parents=True)
    temp = destination.with_suffix(".zip.tmp")
    with ZipFile(temp, "w") as archive:
        for name, (data, executable) in sorted(entries.items()):
            item = ZipInfo("team-knowledge/" + name)
            item.create_system = 3
            item.external_attr = (0o100755 if executable else 0o100644) << 16
            archive.writestr(item, data, compress_type=ZIP_DEFLATED)
    os.replace(temp, destination)
    print(hashlib.sha256(destination.read_bytes()).hexdigest(), destination.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--ref", default="HEAD")
    args = parser.parse_args()
    bundle(args.output, args.ref)
