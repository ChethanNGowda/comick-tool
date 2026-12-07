#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Upload fetched characters from data/characters.txt to ComicK."""

import argparse
import importlib.util
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))
from comick_tools.api import ApiError, comic_details, connect, slug_from, worker_count  # noqa: E402
from comick_tools.console import clean, err, out, plural  # noqa: E402
from comick_tools.env import SettingsError, comick_settings  # noqa: E402
from comick_tools.terms import require_terms  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"
UPLOADER_PATH = ROOT / "tools" / "public" / "crunchyroll-importer" / "upload_episodes.py"


def load_shared_uploader():
    spec = importlib.util.spec_from_file_location("shared_uploader", UPLOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse_characters(text):
    items, current = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if re.match(r"^Character\s+\d+:", line):
            current = {"name": "", "description": "", "portrait": ""}
            items.append(current)
            continue
        if current is None or not line:
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            key = k.strip().lower()
            val = v.strip()
            if key == "name":
                current["name"] = val
            elif key == "description":
                current["description"] = val
            elif key == "other" and not current["description"]:
                current["description"] = val
            elif key == "portrait":
                current["portrait"] = val
    return [c for c in items if c["name"]]


def confirm(question):
    if not sys.stdin.isatty() and os.environ.get("COMICK_TOOLS_FORCE_TTY") != "1":
        err.fail("No terminal for confirmation", [("Fix", "pass --yes to upload without prompting")])
        sys.exit(1)
    sys.stdout.write(f"\n  {question} [y/N] ")
    sys.stdout.flush()
    return input().strip().lower() in ("y", "yes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, default="", help="ComicK comic/anime slug or link")
    parser.add_argument("--limit", default="", help="Max number of characters to upload")
    parser.add_argument("-i", "--input", type=Path, default=DATA_DIR / "characters.txt")
    parser.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    args = parser.parse_args()

    require_terms()
    if not args.input.is_file():
        err.fail("No characters.txt found. Run Fetch characters first.")
        return 1

    chars = parse_characters(args.input.read_text(encoding="utf-8"))
    if not chars:
        err.fail("No characters found in characters.txt.")
        return 1

    if args.limit.strip().isdigit() and int(args.limit.strip()) > 0:
        chars = chars[:int(args.limit.strip())]

    meta = {}
    json_path = args.input.with_suffix(".json")
    if json_path.is_file():
        try:
            meta = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    try:
        settings = comick_settings()
    except SettingsError as e:
        err.fail("Settings problem", [("Error", str(e))])
        return 1

    api = connect(settings, user_agent="comick-tools/character-importer")

    md_id = meta.get("md_id")
    slug = args.slug or meta.get("slug") or ""
    if args.slug or not md_id:
        if not slug:
            slug = slug_from(input("ComicK comic/anime link or slug: ").strip())
        if not slug:
            err.fail("A ComicK comic/anime slug is required.")
            return 1
        try:
            comic = comic_details(api, slug)
            md_id = comic.get("id")
        except ApiError as e:
            err.fail("Could not look up comic on ComicK", [(slug, e.message)])
            return 1

    if not md_id:
        err.fail("Could not determine ComicK md_id for this title.")
        return 1

    out.step(f"Ready to upload {plural(len(chars), 'character')} to {slug or f'md_id {md_id}'} (md_id={md_id})")
    if not args.yes and not confirm(f"Upload {plural(len(chars), 'character')} to ComicK?"):
        out.warn("Cancelled, nothing was uploaded.")
        return 0

    shared = load_shared_uploader()
    base_dir = args.input.parent

    def upload_one(idx, ch):
        image_url = ""
        portrait = ch["portrait"]
        if portrait:
            if re.match(r"^https?://", portrait, re.I):
                image_url = portrait
            else:
                path, problem = shared.local_preview(base_dir, portrait)
                if problem:
                    raise ApiError(0, problem)
                p = Path(path)
                ext = p.suffix.lower()
                data = p.read_bytes()
                ctype = shared.IMAGE_TYPES.get(ext, "application/octet-stream")
                urls = (api.request("POST", "/presign", {"files": [f"char-{idx + 1}{ext}"]}) or {}).get("urls") or []
                if len(urls) != 1:
                    raise ApiError(0, "presign didn't return an upload URL")
                shared.put_file(urls[0], data, ctype)
                image_url = shared.temp_url(urls[0])

        payload = {
            "kind": "character",
            "name": clean(ch["name"]),
            "description": clean(ch["description"]) or clean(ch["name"]),
            "image_url": image_url,
            "md_id": str(md_id),
            "attributes": [],
        }
        return api.request("POST", "/catalog-entity-requests", payload)

    done = failed = 0
    with ThreadPoolExecutor(max_workers=worker_count(settings["per_second"], len(chars))) as pool:
        futures = {pool.submit(upload_one, i, ch): ch for i, ch in enumerate(chars)}
        for count, future in enumerate(as_completed(futures), start=1):
            ch = futures[future]
            try:
                future.result()
                done += 1
            except ApiError as e:
                failed += 1
                out.warn(f"{ch['name']}: {e.message}")
            except Exception as e:
                failed += 1
                out.warn(f"{ch['name']}: {e}")
            out.progress(f"Uploading {count}/{len(chars)}")
    out.end_progress()

    out.step(f"Uploaded {plural(done, 'character')}" + (f" ({failed} failed)" if failed else ""))
    return 0 if done or not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
