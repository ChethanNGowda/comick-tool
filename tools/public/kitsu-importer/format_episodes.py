#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Fetch seasonal anime episodes and thumbnails from Kitsu's JSON:API."""

import argparse
import html
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

API_ROOT = "https://kitsu.app/api/edge"
DATA_DIR = Path(__file__).resolve().parent / "data"
TIMEOUT = 20
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
KITSU_URL_RE = re.compile(r"/anime/([^/?#]+)")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}
CONTENT_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}


def clean(value):
    if value is None:
        return ""
    return " ".join(CONTROL_RE.sub(" ", html.unescape(str(value))).split())


def get_json(url):
    last = None
    for attempt in range(3):
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "ComicK-Tools-Kitsu-Importer/1.0", "Accept": "application/vnd.api+json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            if err.code != 429 and err.code < 500:
                raise ValueError(f"Kitsu returned HTTP {err.code}") from err
            last = err
            time.sleep(1.5 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as err:
            last = err
            time.sleep(1.5 * (attempt + 1))
    raise ValueError(f"Kitsu request failed: {last}")


def minutes_to_duration(minutes):
    if not isinstance(minutes, (int, float)) or minutes <= 0:
        return ""
    total = int(minutes * 60)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}"


def episode_date(value):
    if not value:
        return ""
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return ""


def resolve_anime(query):
    query = query.strip()
    match = KITSU_URL_RE.search(query)
    slug_or_id = match.group(1) if match else query if query.isdecimal() else None
    if slug_or_id:
        if slug_or_id.isdecimal():
            payload = get_json(f"{API_ROOT}/anime/{slug_or_id}")
            anime = payload.get("data")
        else:
            payload = get_json(f"{API_ROOT}/anime?filter[slug]={urllib.parse.quote(slug_or_id)}")
            anime = (payload.get("data") or [None])[0]
        if not isinstance(anime, dict) or not anime.get("id"):
            raise ValueError(f"Kitsu anime {slug_or_id!r} was not found")
        return anime

    payload = get_json(f"{API_ROOT}/anime?filter[text]={urllib.parse.quote(query)}&page[limit]=8")
    items = payload.get("data") or []
    if not items:
        raise ValueError(f"No Kitsu anime matched {query!r}")
    exact = [
        item for item in items
        if clean((item.get("attributes") or {}).get("canonicalTitle")).casefold() == query.casefold()
    ]
    candidates = exact or items
    if len(candidates) > 1 and not exact:
        choices = [
            f"{clean((c.get('attributes') or {}).get('canonicalTitle'))} (Kitsu ID {c.get('id')})"
            for c in candidates[:6]
        ]
        raise ValueError("Several anime matched. Re-run using the Kitsu ID or URL: " + "; ".join(choices))
    return candidates[0]


def fetch_episodes(kitsu_id):
    episodes = []
    offset = 0
    limit = 20
    while True:
        payload = get_json(f"{API_ROOT}/anime/{kitsu_id}/episodes?page[limit]={limit}&page[offset]={offset}&sort=number")
        batch = payload.get("data") or []
        episodes.extend(batch)
        if len(batch) < limit or not (payload.get("links") or {}).get("next"):
            break
        offset += limit
    return episodes


def clear_images(folder):
    if not folder.is_dir():
        return
    for path in folder.iterdir():
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS:
            path.unlink()


def download_image(url, stem, folder):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError("non-https thumbnail URL")
    req = urllib.request.Request(url, headers={"User-Agent": "ComicK-Tools-Kitsu-Importer/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        ctype = resp.headers.get_content_type().lower()
        data = resp.read(20 * 1024 * 1024 + 1)
        if len(data) > 20 * 1024 * 1024:
            raise ValueError("image over 20 MB")
    ext = CONTENT_TYPES.get(ctype) or os.path.splitext(parsed.path)[1].lower()
    if ext not in IMAGE_EXTS:
        ext = ".jpg"
    name = stem + ext
    (folder / name).write_bytes(data)
    return f"{folder.name}/{name}"


def download_all(rows, folder):
    jobs = [(i, row["preview"], f"episode-{i + 1}") for i, row in enumerate(rows) if row["preview"]]
    if not jobs:
        return {}, 0
    folder.mkdir(parents=True, exist_ok=True)
    local, failures = {}, 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(download_image, url, stem, folder): i for i, url, stem in jobs}
        for future in as_completed(futures):
            i = futures[future]
            try:
                local[i] = future.result()
            except Exception:
                failures += 1
    return local, failures


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anime", required=False, help="Kitsu ID, URL, or anime title")
    parser.add_argument("--no-images", dest="images", action="store_false", help="skip downloading thumbnails")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "output.txt")
    return parser.parse_args()


def main():
    args = parse_args()
    query = args.anime or input("Kitsu anime ID, URL, or title: ").strip()
    if not query:
        print("An anime ID, URL, or title is required.", file=sys.stderr)
        return 1

    try:
        anime = resolve_anime(query)
        attrs = anime.get("attributes") or {}
        kitsu_id = anime["id"]
        series_title = clean(attrs.get("canonicalTitle"))
        series_dur = minutes_to_duration(attrs.get("episodeLength"))
        raw_eps = fetch_episodes(kitsu_id)
        if not raw_eps:
            raise ValueError("No episodes found on Kitsu for this entry.")
    except ValueError as err:
        print(f"Kitsu import failed: {err}", file=sys.stderr)
        return 1

    rows = []
    for item in raw_eps:
        ep = item.get("attributes") or {}
        num = ep.get("relativeNumber") or ep.get("number")
        if num is None:
            continue
        titles = ep.get("titles") or {}
        en = clean(titles.get("en_us") or titles.get("en") or ep.get("canonicalTitle")) or f"Episode {num}"
        ja = clean(titles.get("ja_jp"))
        ro = clean(titles.get("en_jp"))
        dur = minutes_to_duration(ep.get("length")) or series_dur
        estimated = not minutes_to_duration(ep.get("length")) and bool(series_dur)
        thumb = (ep.get("thumbnail") or {}).get("original") or ""
        rows.append({
            "number": str(num),
            "en": en,
            "ja": ja,
            "ro": ro,
            "duration": dur,
            "estimated": estimated,
            "aired": episode_date(ep.get("airdate")),
            "description": clean(ep.get("synopsis")),
            "preview": thumb,
            "id": item.get("id"),
        })

    images_dir = args.output.parent / "images"
    local_previews, failures = {}, 0
    if args.images:
        clear_images(images_dir)
        local_previews, failures = download_all(rows, images_dir)

    blocks = []
    for i, row in enumerate(rows):
        preview = local_previews.get(i) or row["preview"]
        lines = [f"Episode {row['number']}: (main)", f"English Title: {row['en']}"]
        if row["ja"]:
            lines.append(f"Japanese Title: {row['ja']}")
        if row["ro"]:
            lines.append(f"Romaji Title: {row['ro']}")
        lines.append(f"Duration: {row['duration']}")
        if row["estimated"]:
            lines.append("Runtime Source: Kitsu series episodeLength estimate - verify before upload")
        lines.append(f"Aired: {row['aired']}")
        lines.append(f"Description: {row['description']}")
        if preview:
            lines.append(f"Preview: {preview}")
        lines.append(f"Series: {series_title}")
        lines.append(f"Kitsu ID: {kitsu_id}")
        lines.append(f"Source: https://kitsu.app/anime/{kitsu_id}")
        blocks.append("\n".join(lines))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")
    print(f"Formatted {len(rows)} Kitsu episodes for {series_title} (Kitsu {kitsu_id}).")
    if args.images:
        print(f"Downloaded {len(local_previews)} thumbnail(s) to {images_dir}.")
        if failures:
            print(f"Note: {failures} thumbnail(s) failed to download and kept their remote URL.")
    print(f"Output: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
