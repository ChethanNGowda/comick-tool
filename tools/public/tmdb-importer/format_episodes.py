#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Fetch TV/anime episodes and high-res stills from TMDB API v3."""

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

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))
from comick_tools.env import load_env  # noqa: E402

API_ROOT = "https://api.themoviedb.org/3"
IMAGE_ROOT = "https://image.tmdb.org/t/p/original"
DATA_DIR = Path(__file__).resolve().parent / "data"
TIMEOUT = 20
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
TMDB_URL_RE = re.compile(r"/tv/(\d+)")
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


def get_json(path, api_key):
    sep = "&" if "?" in path else "?"
    is_bearer = api_key.startswith("eyJ")
    url = API_ROOT + path + ("" if is_bearer else f"{sep}api_key={urllib.parse.quote(api_key)}")
    headers = {"User-Agent": "ComicK-Tools-TMDB-Importer/1.0", "Accept": "application/json"}
    if is_bearer:
        headers["Authorization"] = f"Bearer {api_key}"
    last = None
    for attempt in range(3):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            if err.code == 401:
                raise ValueError("TMDB rejected the API key (HTTP 401). Check TMDB_API_KEY.") from err
            if err.code != 429 and err.code < 500:
                raise ValueError(f"TMDB returned HTTP {err.code}") from err
            last = err
            time.sleep(1.5 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as err:
            last = err
            time.sleep(1.5 * (attempt + 1))
    raise ValueError(f"TMDB request failed: {last}")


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


def resolve_show(query, api_key, language):
    query = query.strip()
    match = TMDB_URL_RE.search(query)
    tv_id = match.group(1) if match else query if query.isdecimal() else None
    if not tv_id:
        res = get_json(f"/search/tv?query={urllib.parse.quote(query)}&language={urllib.parse.quote(language)}", api_key)
        items = res.get("results") or []
        if not items:
            raise ValueError(f"No TMDB TV show matched {query!r}")
        exact = [i for i in items if clean(i.get("name")).casefold() == query.casefold()]
        candidates = exact or items
        if len(candidates) > 1 and not exact:
            choices = [f"{clean(c.get('name'))} ({str(c.get('first_air_date') or '')[:4] or '?'}) - TMDB ID {c.get('id')}" for c in candidates[:6]]
            raise ValueError("Several shows matched. Re-run using the TMDB ID or URL: " + "; ".join(choices))
        tv_id = str(candidates[0]["id"])
    show = get_json(f"/tv/{tv_id}?language={urllib.parse.quote(language)}", api_key)
    if not isinstance(show, dict) or not show.get("id"):
        raise ValueError("TMDB did not return valid show details")
    return show


def clear_images(folder):
    if not folder.is_dir():
        return
    for path in folder.iterdir():
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS:
            path.unlink()


def download_image(url, stem, folder):
    req = urllib.request.Request(url, headers={"User-Agent": "ComicK-Tools-TMDB-Importer/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        ctype = resp.headers.get_content_type().lower()
        data = resp.read(20 * 1024 * 1024 + 1)
        if len(data) > 20 * 1024 * 1024:
            raise ValueError("image over 20 MB")
    ext = CONTENT_TYPES.get(ctype) or os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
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
    parser.add_argument("--show", required=False, help="TMDB TV ID, URL, or show title")
    parser.add_argument("--season", default="1", help="Season number, or 'all'")
    parser.add_argument("--language", default="en-US", help="TMDB language code (default en-US)")
    parser.add_argument("--api-key", default="", help="TMDB API key (or set TMDB_API_KEY in .env)")
    parser.add_argument("--no-images", dest="images", action="store_false", help="skip downloading stills")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "output.txt")
    return parser.parse_args()


def main():
    args = parse_args()
    env = load_env(ROOT / ".env")
    api_key = (args.api_key or os.environ.get("TMDB_API_KEY") or env.get("TMDB_API_KEY") or "").strip()
    if not api_key:
        print("TMDB API key is required. Pass --api-key or set TMDB_API_KEY in .env.", file=sys.stderr)
        return 1
    query = args.show or input("TMDB TV ID, URL, or title: ").strip()
    if not query:
        print("A show ID, URL, or title is required.", file=sys.stderr)
        return 1

    try:
        show = resolve_show(query, api_key, args.language)
        tv_id = show["id"]
        series_title = clean(show.get("name"))
        runtimes = show.get("episode_run_time") or []
        series_dur = minutes_to_duration(runtimes[0]) if runtimes else ""
        season_arg = (args.season or "1").strip().lower()
        if season_arg == "all":
            seasons = [s["season_number"] for s in (show.get("seasons") or []) if (s.get("season_number") or 0) > 0]
        else:
            seasons = [int(season_arg)]

        raw_eps = []
        for snum in seasons:
            sdata = get_json(f"/tv/{tv_id}/season/{snum}?language={urllib.parse.quote(args.language)}", api_key)
            for ep in sdata.get("episodes") or []:
                ep["_season"] = snum
                raw_eps.append(ep)
        if not raw_eps:
            raise ValueError("No episodes found on TMDB for the selected season(s).")
    except (ValueError, KeyError) as err:
        print(f"TMDB import failed: {err}", file=sys.stderr)
        return 1

    rows = []
    for ep in raw_eps:
        num = ep.get("episode_number")
        if num is None:
            continue
        dur = minutes_to_duration(ep.get("runtime")) or series_dur
        estimated = not minutes_to_duration(ep.get("runtime")) and bool(series_dur)
        still = ep.get("still_path")
        rows.append({
            "number": str(num),
            "season": ep.get("_season"),
            "title": clean(ep.get("name")) or f"Episode {num}",
            "duration": dur,
            "estimated": estimated,
            "aired": episode_date(ep.get("air_date")),
            "description": clean(ep.get("overview")),
            "preview": f"{IMAGE_ROOT}{still}" if still else "",
        })

    images_dir = args.output.parent / "images"
    local_previews, failures = {}, 0
    if args.images:
        clear_images(images_dir)
        local_previews, failures = download_all(rows, images_dir)

    blocks = []
    for i, row in enumerate(rows):
        preview = local_previews.get(i) or row["preview"]
        lines = [f"Episode {row['number']}: (main)", f"English Title: {row['title']}", f"Duration: {row['duration']}"]
        if row["estimated"]:
            lines.append("Runtime Source: TMDB series runtime estimate - verify before upload")
        lines.append(f"Aired: {row['aired']}")
        lines.append(f"Description: {row['description']}")
        if preview:
            lines.append(f"Preview: {preview}")
        lines.append(f"Season: {row['season']}")
        lines.append(f"Series: {series_title}")
        lines.append(f"TMDB ID: {tv_id}")
        lines.append(f"Source: https://www.themoviedb.org/tv/{tv_id}/season/{row['season']}/episode/{row['number']}")
        blocks.append("\n".join(lines))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")
    print(f"Formatted {len(rows)} TMDB episodes for {series_title} (TMDB {tv_id}).")
    if args.images:
        print(f"Downloaded {len(local_previews)} episode still(s) to {images_dir}.")
        if failures:
            print(f"Note: {failures} still(s) failed to download and kept their remote URL.")
    print(f"Output: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
