#!/usr/bin/env python3
"""Refresh the catalog index or print a link to a published repository."""

import argparse
import ast
import hashlib
import json
from pathlib import Path
from urllib.parse import urlencode, urlsplit


ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "extera-plugins.json"
METADATA_FIELDS = (
    "id", "name", "version", "description", "author", "icon",
    "app_version", "sdk_version", "requirements", "category",
)


def plugin_entry(relative_path):
    path = ROOT / relative_path
    data = path.read_bytes()
    assignments = {
        node.targets[0].id: node.value
        for node in ast.parse(data, filename=str(path)).body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
    }
    entry = {
        field: ast.literal_eval(assignments[f"__{field}__"])
        for field in METADATA_FIELDS
        if f"__{field}__" in assignments
    }
    for field in ("id", "name", "version"):
        if not isinstance(entry.get(field), str) or not entry[field]:
            raise SystemExit(f"{relative_path}: missing or invalid __{field}__")
    return dict(entry, file=relative_path, sha256=hashlib.sha256(data).hexdigest(), size=len(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Fail if the index differs from the plugin")
    mode.add_argument("--link", metavar="HTTPS_URL", help="Print the link for a published repository or index")
    args = parser.parse_args()

    if args.link:
        url = urlsplit(args.link)
        if url.scheme != "https" or not url.hostname or url.username is not None:
            parser.error("provide an HTTPS repository URL without credentials")
        print("https://t.me/exteraPluginRepo?" + urlencode({"git": args.link}))
        return

    original = INDEX.read_text(encoding="utf-8")
    index = json.loads(original)
    index["plugins"] = [plugin_entry(plugin["file"]) for plugin in index["plugins"]]
    updated = json.dumps(index, ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if updated != original:
            raise SystemExit("extera-plugins.json is stale. Run tools/plugin_repository.py without --check.")
    else:
        INDEX.write_text(updated, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
