#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Upload fetched manga characters from data/characters.txt to ComicK."""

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
        header = re.match(r"^Character\s+\d+:\s*(?:\(([^)]+)\))?", line)
        if header:
            current = {
                "name": "",
                "native_name": "",
                "description": "",
                "portrait": "",
                "source": "",
                "role": clean(header.group(1) or "supporting").lower(),
                "tags": [],
                "aliases": [],
            }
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
            elif key == "other":
                current["native_name"] = val
            elif key == "portrait":
                current["portrait"] = val
            elif key == "source":
                current["source"] = val
            elif key == "role":
                current["role"] = val.lower()
            elif key == "tags":
                current["tags"] = [clean(tag.strip()) for tag in val.split(",") if tag.strip()]
            elif key == "alias":
                if clean(val):
                    current["aliases"].append(clean(val))
            elif key == "aliases":
                current["aliases"].extend(clean(a.strip()) for a in val.split(",") if a.strip())
    return [c for c in items if c["name"]]


def matching_attributes(tags, options):
    by_name = {}
    for option in options:
        if not isinstance(option, dict):
            continue
        slug = clean(option.get("slug") or "")
        if not slug:
            continue
        by_name[slug.casefold()] = slug
        label = clean(option.get("label") or "")
        if label:
            by_name[label.casefold()] = slug
    matched = []
    for tag in tags:
        slug = by_name.get(clean(tag).casefold())
        if slug and slug not in matched:
            matched.append(slug)
    return matched


def select_characters(characters, name="", limit="", number=""):
    name = clean(name).strip()
    limit = clean(limit).strip()
    number = clean(number).strip()
    if sum(bool(value) for value in (name, limit, number)) > 1:
        raise ValueError("--character, --number, and --limit cannot be combined.")
    if number:
        tokens = [token.lstrip("#").strip() for token in re.split(r"[\s,]+", number) if token.strip()]
        if not tokens or any(not token.isdigit() or int(token) < 1 for token in tokens):
            raise ValueError(f"Invalid character number {number!r}; use a positive number like 54.")
        selected = []
        seen = set()
        for token in tokens:
            pos = int(token)
            if pos > len(characters):
                raise ValueError(f"Character #{pos} does not exist (only {len(characters)} characters).")
            if pos not in seen:
                seen.add(pos)
                selected.append(characters[pos - 1])
        return selected
    if name:
        matches = [
            character
            for character in characters
            if clean(character["name"]).strip().casefold() == name.casefold()
        ]
        if not matches:
            raise ValueError(f"No character named {name!r} was found.")
        if len(matches) > 1:
            raise ValueError(f"More than one character is named {name!r}; use a unique name.")
        return matches
    if limit.isdigit() and int(limit) > 0:
        return characters[:int(limit)]
    return characters


def character_payload(character, md_id, image_url="", portrait_upload="", attributes=None, source="", source_url=""):
    role = "Main" if clean(character.get("role") or "").casefold() == "main" else "Supporting"
    biography = clean(character.get("description") or "")
    if biography.casefold() == f"{role} character".casefold():
        biography = ""
    tags = [clean(tag) for tag in character.get("tags", []) if clean(tag)]
    aliases = list(dict.fromkeys([clean(a) for a in character.get("aliases", []) if clean(a)] + tags))
    explanation = f"Imported from {clean(source)}." if clean(source) else "Imported character request."

    proposal = {
        "action": "new",
        "comicId": int(md_id),
        "name": clean(character["name"]),
        "nativeName": clean(character.get("native_name") or ""),
        "aliases": aliases,
        "biography": biography,
        "role": role,
    }
    if image_url:
        proposal["image"] = image_url
    if portrait_upload:
        proposal["portraitUpload"] = portrait_upload
    if attributes:
        proposal["attributes"] = list(attributes)
    return {
        "kind": "character",
        "operation": "cast",
        "proposal": proposal,
        "explanation": explanation,
        "sourceUrl": clean(source_url),
    }


def accepted_reference(response):
    """Return a short request identifier when ComicK includes one."""
    if not isinstance(response, dict):
        return ""
    for key in ("request_id", "id"):
        value = response.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    for key in ("request", "data", "entity"):
        reference = accepted_reference(response.get(key))
        if reference:
            return reference
    return ""


def confirm(question):
    if not sys.stdin.isatty() and os.environ.get("COMICK_TOOLS_FORCE_TTY") != "1":
        err.fail("No terminal for confirmation", [("Fix", "pass --yes to upload without prompting")])
        sys.exit(1)
    sys.stdout.write(f"\n  {question} [y/N] ")
    sys.stdout.flush()
    return input().strip().lower() in ("y", "yes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, default="", help="ComicK comic slug or link")
    parser.add_argument("--limit", default="", help="Max number of characters to upload")
    parser.add_argument("--number", default="", help="Upload character(s) by 1-based number (e.g. 54 or 54,59)")
    parser.add_argument("--character", default="", help="Upload one character by exact name")
    parser.add_argument("-i", "--input", type=Path, default=DATA_DIR / "characters.txt")
    parser.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    args = parser.parse_args()

    require_terms()
    if not args.input.is_file():
        err.fail("No characters.txt found. Run Fetch characters first.")
        return 1

    all_chars = parse_characters(args.input.read_text(encoding="utf-8"))
    if not all_chars:
        err.fail("No characters found in characters.txt.")
        return 1
    for pos, item in enumerate(all_chars, start=1):
        item["_num"] = pos

    try:
        chars = select_characters(all_chars, args.character, args.limit, args.number)
    except ValueError as e:
        err.fail("Invalid character selection", [(args.number or args.character or args.limit, str(e))])
        return 1

    meta = {}
    json_path = args.input.with_suffix(".json")
    if json_path.is_file():
        try:
            meta = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            err.fail("Could not read character metadata", [(str(json_path), str(e))])
            return 1
        if not isinstance(meta, dict):
            err.fail("Invalid character metadata", [(str(json_path), "Expected a JSON object.")])
            return 1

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
            slug = slug_from(input("ComicK comic link or slug: ").strip())
        if not slug:
            err.fail("A ComicK comic slug is required.")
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
    try:
        comic_id = int(md_id)
        if comic_id < 1:
            raise ValueError("must be a positive integer")
    except (TypeError, ValueError):
        err.fail("Invalid ComicK md_id", [(str(md_id), "Expected a positive integer.")])
        return 1

    out.step(f"Ready to upload {plural(len(chars), 'character')} to {slug or f'md_id {comic_id}'} (md_id={comic_id})")
    if not args.yes and not confirm(f"Upload {plural(len(chars), 'character')} to ComicK?"):
        out.warn("Cancelled, nothing was uploaded.")
        return 0

    attribute_options = []
    if any(ch["tags"] for ch in chars):
        try:
            result = api.request("GET", "/characters/attributes") or {}
            attribute_options = result.get("options") if isinstance(result, dict) else None
            if not isinstance(attribute_options, list):
                raise ApiError(0, "ComicK returned invalid character attribute options")
        except ApiError as e:
            err.fail("Could not load ComicK character attributes", [(f"HTTP {e.status}" if e.status else "Error", e.message)])
            return 1

    shared = load_shared_uploader()
    base_dir = args.input.parent

    def upload_one(idx, ch):
        image_url = ""
        portrait_upload = ""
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
                portrait_upload = urls[0].split("?", 1)[0]

        attributes = matching_attributes(ch["tags"], attribute_options)
        payload = character_payload(
            ch,
            comic_id,
            image_url=image_url,
            portrait_upload=portrait_upload,
            attributes=attributes,
            source=meta.get("source") or "",
            source_url=ch.get("source") or "",
        )
        return api.request("POST", "/catalog-entity-requests", payload)

    done = failed = 0
    accepted = []
    failed_items = []
    with ThreadPoolExecutor(max_workers=worker_count(settings["per_second"], len(chars))) as pool:
        futures = {pool.submit(upload_one, i, ch): ch for i, ch in enumerate(chars)}
        for count, future in enumerate(as_completed(futures), start=1):
            ch = futures[future]
            label = f"#{ch.get('_num', '?')} {ch['name']}"
            try:
                response = future.result()
                if isinstance(response, dict) and (response.get("success") is False or response.get("error")):
                    failed += 1
                    message = response.get("error") or response.get("message") or "ComicK did not accept the request"
                    failed_items.append((label, message))
                    out.warn(f"{label}: {message}")
                else:
                    done += 1
                    accepted.append((label, accepted_reference(response)))
            except ApiError as e:
                failed += 1
                status = f" (HTTP {e.status})" if e.status else ""
                reason = f"{e.message}{status}"
                failed_items.append((label, reason))
                out.warn(f"{label}: {reason}")
            except Exception as e:
                failed += 1
                failed_items.append((label, str(e)))
                out.warn(f"{label}: {e}")
            out.progress(f"Uploading {count}/{len(chars)}")
    out.end_progress()

    out.step(f"Accepted {plural(done, 'character')}" + (f" ({failed} failed)" if failed else ""))
    for name, reason in failed_items:
        out.warn(f"Missed: {name} ({reason})")
    for name, reference in accepted:
        suffix = f" (request {reference})" if reference else ""
        out.say(f"  Accepted: {name}{suffix}")
    return 0 if done or not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
