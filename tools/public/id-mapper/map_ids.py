#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Resolve matching anime IDs across AniList, MAL, Kitsu, TVmaze, and TMDB."""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))
from comick_tools.env import load_env  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"
TIMEOUT = 15

ANILIST_QUERY = """
query ($search: String, $id: Int, $idMal: Int) {
  Media(search: $search, id: $id, idMal: $idMal, type: ANIME) {
    id
    idMal
    seasonYear
    episodes
    title { romaji english native }
  }
}
"""


def http_json(url, method="GET", body=None, headers=None):
    req_headers = {"User-Agent": "ComicK-Tools-ID-Mapper/1.0", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_query(raw):
    q = raw.strip()
    if m := re.search(r"anilist\.co/anime/(\d+)", q):
        return {"id": int(m.group(1))}
    if m := re.search(r"myanimelist\.net/anime/(\d+)", q):
        return {"idMal": int(m.group(1))}
    if m := re.match(r"^anilist:(\d+)$", q, re.I):
        return {"id": int(m.group(1))}
    if m := re.match(r"^mal:(\d+)$", q, re.I):
        return {"idMal": int(m.group(1))}
    return {"search": q}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", help="Title, URL, or prefixed ID (mal:123, anilist:123)")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "mappings.txt")
    args = parser.parse_args()

    query = (args.query or input("Anime title, URL, or ID: ")).strip()
    if not query:
        print("A title, URL, or ID is required.", file=sys.stderr)
        return 1

    variables = parse_query(query)
    # If a Kitsu URL was given, look up its canonical title first.
    if m := re.search(r"kitsu\.(?:app|io)/anime/([^/?#]+)", query):
        slug = m.group(1)
        try:
            kurl = f"https://kitsu.app/api/edge/anime/{slug}" if slug.isdecimal() else f"https://kitsu.app/api/edge/anime?filter[slug]={urllib.parse.quote(slug)}"
            kdata = http_json(kurl).get("data")
            item = kdata[0] if isinstance(kdata, list) else kdata
            if item:
                variables = {"search": (item.get("attributes") or {}).get("canonicalTitle") or slug}
        except Exception:
            pass

    media = None
    try:
        res = http_json("https://graphql.anilist.co", method="POST", body={"query": ANILIST_QUERY, "variables": variables})
        media = (res.get("data") or {}).get("Media")
    except Exception as err:
        print(f"AniList lookup failed: {err}", file=sys.stderr)

    if not media:
        print(f"No AniList match found for {query!r}.", file=sys.stderr)
        return 1

    titles = media.get("title") or {}
    en = titles.get("english") or ""
    ro = titles.get("romaji") or ""
    ja = titles.get("native") or ""
    search_title = en or ro or ja

    result = {
        "title": search_title,
        "romaji": ro,
        "japanese": ja,
        "year": media.get("seasonYear"),
        "episodes": media.get("episodes"),
        "anilist_id": media.get("id"),
        "anilist_url": f"https://anilist.co/anime/{media['id']}",
        "mal_id": media.get("idMal"),
        "mal_url": f"https://myanimelist.net/anime/{media['idMal']}" if media.get("idMal") else None,
        "kitsu_id": None,
        "kitsu_url": None,
        "tvmaze_id": None,
        "tvmaze_url": None,
        "tmdb_id": None,
        "tmdb_url": None,
    }

    # Try arm.haglund.dev first for exact cross-ID mapping (AniList -> Kitsu, TMDB, etc.)
    try:
        arm = http_json(f"https://arm.haglund.dev/api/v2/ids?source=anilist&id={media['id']}")
        if isinstance(arm, dict):
            if arm.get("kitsu"):
                result["kitsu_id"] = arm["kitsu"]
                result["kitsu_url"] = f"https://kitsu.app/anime/{arm['kitsu']}"
            if arm.get("themoviedb"):
                result["tmdb_id"] = arm["themoviedb"]
                result["tmdb_url"] = f"https://www.themoviedb.org/tv/{arm['themoviedb']}"
            if not result["mal_id"] and arm.get("myanimelist"):
                result["mal_id"] = arm["myanimelist"]
                result["mal_url"] = f"https://myanimelist.net/anime/{arm['myanimelist']}"
    except Exception:
        pass

    # Fallback search on Kitsu if arm didn't provide it.
    if not result["kitsu_id"] and search_title:
        try:
            kres = http_json(f"https://kitsu.app/api/edge/anime?filter[text]={urllib.parse.quote(search_title)}&page[limit]=1")
            kitem = (kres.get("data") or [None])[0]
            if kitem and kitem.get("id"):
                result["kitsu_id"] = kitem["id"]
                result["kitsu_url"] = f"https://kitsu.app/anime/{kitem['id']}"
        except Exception:
            pass

    # TVmaze single search
    if search_title:
        try:
            tv = http_json(f"https://api.tvmaze.com/singlesearch/shows?q={urllib.parse.quote(search_title)}")
            if isinstance(tv, dict) and tv.get("id"):
                result["tvmaze_id"] = tv["id"]
                result["tvmaze_url"] = tv.get("url") or f"https://www.tvmaze.com/shows/{tv['id']}"
        except Exception:
            pass

    # TMDB search if API key is available and arm didn't populate it
    env = load_env(ROOT / ".env")
    tmdb_key = (os.environ.get("TMDB_API_KEY") or env.get("TMDB_API_KEY") or "").strip()
    if not result["tmdb_id"] and tmdb_key and search_title:
        try:
            headers = {"Authorization": f"Bearer {tmdb_key}"} if tmdb_key.startswith("eyJ") else None
            url = f"https://api.themoviedb.org/3/search/tv?query={urllib.parse.quote(search_title)}" + ("" if headers else f"&api_key={urllib.parse.quote(tmdb_key)}")
            tres = http_json(url, headers=headers)
            first = (tres.get("results") or [None])[0]
            if first and first.get("id"):
                result["tmdb_id"] = first["id"]
                result["tmdb_url"] = f"https://www.themoviedb.org/tv/{first['id']}"
        except Exception:
            pass

    lines = [
        f"Title: {result['title']} ({result['year'] or '?'})",
        f"Romaji: {result['romaji']}",
        f"Japanese: {result['japanese']}",
        f"Episodes: {result['episodes'] or '?'}",
        "",
        f"AniList: {result['anilist_id']} -> {result['anilist_url']}",
        f"MyAnimeList (Jikan): {result['mal_id'] or 'not found'}" + (f" -> {result['mal_url']}" if result["mal_url"] else ""),
        f"Kitsu: {result['kitsu_id'] or 'not found'}" + (f" -> {result['kitsu_url']}" if result["kitsu_url"] else ""),
        f"TVmaze: {result['tvmaze_id'] or 'not found'}" + (f" -> {result['tvmaze_url']}" if result["tvmaze_url"] else ""),
        f"TMDB: {result['tmdb_id'] or ('not found' if tmdb_key else 'set TMDB_API_KEY or use arm')}" + (f" -> {result['tmdb_url']}" if result["tmdb_url"] else ""),
    ]
    text = "\n".join(lines) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
