#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Fetch anime episodes from Jikan (MyAnimeList v4 API) and write output.txt."""

import argparse
import html
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

API_HOST = "api.jikan.moe"
API_ROOT = f"https://{API_HOST}/v4"
DATA_DIR = Path(__file__).resolve().parent / "data"
TIMEOUT = 20
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
MAL_URL_RE = re.compile(r"/anime/(\d+)(?:/|$)")
DURATION_RE = re.compile(r"(?:(\d+)\s*hr)?\s*(?:(\d+)\s*min)?\s*(?:(\d+)\s*sec)?", re.IGNORECASE)


def clean(value):
    if value is None:
        return ""
    return " ".join(CONTROL_RE.sub(" ", html.unescape(str(value))).split())


def get_json(path):
    url = API_ROOT + path
    last = None
    for attempt in range(4):
        req = urllib.request.Request(url, headers={"User-Agent": "ComicK-Tools-Jikan-Importer/1.0", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            if err.code != 429 and err.code < 500:
                raise ValueError(f"Jikan returned HTTP {err.code}") from err
            last = err
            time.sleep(min(8, 1.5 * (attempt + 1)))
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as err:
            last = err
            time.sleep(1.5 * (attempt + 1))
    raise ValueError(f"Jikan request failed: {last}")


def parse_mal_duration(text):
    text = clean(text)
    if not text:
        return ""
    match = DURATION_RE.search(text)
    if not match or not any(match.groups()):
        return ""
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    total = hours * 3600 + minutes * 60 + seconds
    if total <= 0:
        return ""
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
    match = MAL_URL_RE.search(query)
    mal_id = match.group(1) if match else query if query.isdecimal() else None
    if not mal_id:
        search = get_json("/anime?q=" + urllib.parse.quote(query) + "&limit=8")
        items = search.get("data") or []
        if not items:
            raise ValueError(f"No MyAnimeList anime matched {query!r}")
        exact = [a for a in items if clean(a.get("title")).casefold() == query.casefold()
                 or clean(a.get("title_english")).casefold() == query.casefold()]
        candidates = exact or items
        if len(candidates) > 1 and not exact:
            choices = [f"{clean(a.get('title'))} ({a.get('year') or '?'}) - MAL ID {a.get('mal_id')}" for a in candidates[:6]]
            raise ValueError("Several anime matched. Re-run using the MAL ID or URL: " + "; ".join(choices))
        mal_id = str(candidates[0]["mal_id"])

    anime = (get_json(f"/anime/{mal_id}") or {}).get("data")
    if not isinstance(anime, dict) or not anime.get("mal_id"):
        raise ValueError("Jikan did not return valid anime details")
    return anime


def fetch_episodes(mal_id):
    episodes = []
    page = 1
    while True:
        payload = get_json(f"/anime/{mal_id}/episodes?page={page}") or {}
        batch = payload.get("data") or []
        episodes.extend(batch)
        pagination = payload.get("pagination") or {}
        if not pagination.get("has_next_page") or not batch:
            break
        page += 1
        time.sleep(0.4)
    return episodes


def format_episodes(anime, episodes):
    mal_id = anime["mal_id"]
    series_title = clean(anime.get("title_english") or anime.get("title"))
    duration = parse_mal_duration(anime.get("duration"))
    blocks = []
    for ep in episodes:
        number = str(ep.get("mal_id") or "").strip()
        if not number:
            continue
        ep_type = "recap" if ep.get("recap") else "filler" if ep.get("filler") else "main"
        en_title = clean(ep.get("title")) or clean(ep.get("title_romanji")) or f"Episode {number}"
        ja_title = clean(ep.get("title_japanese"))
        ro_title = clean(ep.get("title_romanji"))
        aired = episode_date(ep.get("aired"))
        lines = [f"Episode {number}: ({ep_type})", f"English Title: {en_title}"]
        if ja_title:
            lines.append(f"Japanese Title: {ja_title}")
        if ro_title:
            lines.append(f"Romaji Title: {ro_title}")
        lines.append(f"Duration: {duration}")
        if duration:
            lines.append("Runtime Source: MAL series duration estimate - verify before upload")
        lines.append(f"Aired: {aired}")
        lines.append("Description: ")
        lines.append(f"Series: {series_title}")
        lines.append(f"MAL ID: {mal_id}")
        lines.append(f"Source: {clean(ep.get('url')) or f'https://myanimelist.net/anime/{mal_id}/episode/{number}'}")
        blocks.append("\n".join(lines))
    return ("\n\n".join(blocks) + "\n") if blocks else ""


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anime", required=False, help="MAL ID, MAL URL, or anime title")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "output.txt")
    return parser.parse_args()


def main():
    args = parse_args()
    query = args.anime
    if not query:
        query = input("MyAnimeList anime ID, URL, or title: ").strip()
    if not query:
        print("An anime ID, URL, or title is required.", file=sys.stderr)
        return 1

    try:
        anime = resolve_anime(query)
        episodes = fetch_episodes(anime["mal_id"])
        if not episodes:
            raise ValueError("No episodes found on MyAnimeList for this entry.")
        output = format_episodes(anime, episodes)
    except ValueError as err:
        print(f"Jikan import failed: {err}", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(output, encoding="utf-8", newline="\n")
    fillers = sum(1 for e in episodes if e.get("filler"))
    recaps = sum(1 for e in episodes if e.get("recap"))
    print(f"Formatted {len(episodes)} MAL episodes for {clean(anime.get('title'))} (MAL {anime['mal_id']}).")
    if fillers or recaps:
        print(f"Auto-tagged {fillers} filler and {recaps} recap episode(s).")
    print(f"Output: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
