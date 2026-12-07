#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Fetch character metadata and portraits for manga/comics/anime from AniList."""

import argparse
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))
from comick_tools.console import clean, err, out, plural  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"
TIMEOUT = 20
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}
CONTENT_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}

ANILIST_CHAR_QUERY = """
query ($search: String, $id: Int, $type: MediaType, $page: Int) {
  Media(search: $search, id: $id, type: $type) {
    id
    type
    title { romaji english native }
    characters(sort: [ROLE, FAVOURITES_DESC], page: $page, perPage: 25) {
      pageInfo { hasNextPage }
      edges {
        role
        node {
          id
          name { full native alternative }
          description(asHtml: false)
          image { large medium }
          siteUrl
        }
      }
    }
  }
}
"""


def clean_bio(value):
    if not value:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"~!.*?!~", "[spoiler]", text, flags=re.S)
    text = re.sub(r"__([^_]+)__", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    return clean(text)


def post_anilist(variables):
    req = urllib.request.Request(
        "https://graphql.anilist.co",
        data=json.dumps({"query": ANILIST_CHAR_QUERY, "variables": variables}).encode("utf-8"),
        method="POST",
        headers={"User-Agent": "ComicK-Tools-Character-Importer/1.0", "Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_query(raw, media_type):
    raw = raw.strip()
    if m := re.search(r"anilist\.co/(manga|anime)/(\d+)", raw, re.I):
        return {"id": int(m.group(2)), "type": m.group(1).upper()}
    if raw.isdecimal():
        return {"id": int(raw), "type": media_type}
    return {"search": raw, "type": media_type}


def clear_images(folder):
    if not folder.is_dir():
        return
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            p.unlink()


def download_image(url, stem, folder):
    req = urllib.request.Request(url, headers={"User-Agent": "ComicK-Tools-Character-Importer/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        ctype = resp.headers.get_content_type().lower()
        data = resp.read(15 * 1024 * 1024 + 1)
    ext = CONTENT_TYPES.get(ctype) or os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if ext not in IMAGE_EXTS:
        ext = ".jpg"
    name = stem + ext
    (folder / name).write_bytes(data)
    return f"{folder.name}/{name}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", help="Manga/anime title or AniList URL/ID")
    parser.add_argument("--media", choices=("MANGA", "ANIME"), default="MANGA")
    parser.add_argument("--no-images", dest="images", action="store_false")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "characters.txt")
    args = parser.parse_args()

    query = (args.query or input("Manga or anime title / AniList URL: ")).strip()
    if not query:
        err.fail("A title or AniList URL is required.")
        return 1

    variables = parse_query(query, args.media)
    characters = []
    media_info = None
    page = 1

    try:
        while page <= 4:
            res = post_anilist({**variables, "page": page})
            media = (res.get("data") or {}).get("Media")
            if not media:
                break
            if media_info is None:
                media_info = media
            edges = (media.get("characters") or {}).get("edges") or []
            for edge in edges:
                node = edge.get("node") or {}
                name_obj = node.get("name") or {}
                img_obj = node.get("image") or {}
                characters.append({
                    "id": node.get("id"),
                    "role": (edge.get("role") or "SUPPORTING").lower(),
                    "name": clean(name_obj.get("full") or ""),
                    "native": clean(name_obj.get("native") or ""),
                    "alternatives": [clean(a) for a in (name_obj.get("alternative") or []) if clean(a)],
                    "description": clean_bio(node.get("description")),
                    "image_url": img_obj.get("large") or img_obj.get("medium") or "",
                    "source": node.get("siteUrl") or "",
                })
            has_next = ((media.get("characters") or {}).get("pageInfo") or {}).get("hasNextPage")
            if not has_next or not edges:
                break
            page += 1
    except Exception as e:
        err.fail("AniList character lookup failed", [("Error", str(e))])
        return 1

    if not media_info or not characters:
        err.fail(f"No characters found on AniList for {query!r} ({args.media}).")
        return 1

    titles = media_info.get("title") or {}
    series_title = clean(titles.get("english") or titles.get("romaji") or titles.get("native"))

    images_dir = args.output.parent / "images"
    local_images = {}
    if args.images:
        clear_images(images_dir)
        jobs = [(i, c["image_url"], f"char-{i + 1}") for i, c in enumerate(characters) if c["image_url"]]
        if jobs:
            images_dir.mkdir(parents=True, exist_ok=True)
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = {pool.submit(download_image, url, stem, images_dir): i for i, url, stem in jobs}
                for count, future in enumerate(as_completed(futures), start=1):
                    idx = futures[future]
                    try:
                        local_images[idx] = future.result()
                    except Exception:
                        pass
                    out.progress(f"Downloading portraits {count}/{len(jobs)}")
            out.end_progress()

    blocks = [f"Series: {series_title} (AniList {media_info['type']} {media_info['id']})", ""]
    for i, c in enumerate(characters):
        c["local_image"] = local_images.get(i, "")
        lines = [
            f"Character {i + 1}: ({c['role']})",
            f"Name: {c['name']}",
        ]
        if c["native"]:
            lines.append(f"Native Name: {c['native']}")
        if c["alternatives"]:
            lines.append(f"Aliases: {', '.join(c['alternatives'])}")
        if c["description"]:
            lines.append(f"Description: {c['description']}")
        lines.append(f"Portrait: {c['local_image'] or c['image_url']}")
        if c["source"]:
            lines.append(f"Source: {c['source']}")
        blocks.append("\n".join(lines))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")
    json_path = args.output.with_suffix(".json")
    json_path.write_text(json.dumps({"series": series_title, "anilist_id": media_info["id"], "type": media_info["type"], "characters": characters}, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")

    out.step(f"Fetched {plural(len(characters), 'character')} for {series_title}")
    if args.images:
        out.step(f"Downloaded {plural(len(local_images), 'portrait')} to {images_dir}")
    out.say(f"  Saved {args.output} and {json_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
