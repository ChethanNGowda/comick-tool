#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Check airing anime on AniList or TVmaze against ComicK."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))

from comick_tools.api import ApiError, comic_details, connect, list_entries, normalize_number, slug_from  # noqa: E402
from comick_tools.console import clean, err, out, plural  # noqa: E402
from comick_tools.env import SettingsError, comick_settings  # noqa: E402
from comick_tools.terms import require_terms  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"
TIMEOUT = 15

ANILIST_AIRING_QUERY = """
query ($id: Int) {
  Media(id: $id, type: ANIME) {
    id
    status
    episodes
    duration
    title { romaji english }
    nextAiringEpisode { episode airingAt }
    airingSchedule(notYetAired: false, perPage: 50) {
      nodes { episode airingAt }
    }
  }
}
"""


ANILIST_SEARCH_QUERY = """
query ($search: String) {
  Media(search: $search, type: ANIME) {
    id
    title { romaji english native }
  }
}
"""


def _norm_title(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", clean(text or "").casefold())).strip()


def title_matches(query, *candidates):
    q_norm = _norm_title(query)
    if not q_norm:
        return False
    q_tokens = set(q_norm.split())
    for cand in candidates:
        c_norm = _norm_title(cand)
        if not c_norm:
            continue
        if q_norm == c_norm:
            return True
        c_tokens = set(c_norm.split())
        if not q_tokens or not c_tokens:
            continue
        overlap = len(q_tokens & c_tokens)
        if not overlap:
            continue
        if q_tokens <= c_tokens and overlap / len(c_tokens) >= 0.5:
            return True
        if overlap / len(q_tokens | c_tokens) >= 0.7:
            return True
    return False


def http_json(url, method="GET", body=None):
    headers = {"User-Agent": "ComicK-Tools-Airing-Watcher/1.0", "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_source(raw):
    raw = raw.strip()
    if m := re.search(r"anilist\.co/anime/(\d+)", raw, re.I):
        return "anilist", m.group(1)
    if m := re.search(r"tvmaze\.com/shows/(\d+)", raw, re.I):
        return "tvmaze", m.group(1)
    if m := re.match(r"^(anilist|tvmaze):(\d+)$", raw, re.I):
        return m.group(1).lower(), m.group(2)
    raise ValueError(f"Unrecognized source {raw!r}. Use anilist:ID, tvmaze:ID, or an AniList/TVmaze URL.")


def resolve_source_from_comic(comic):
    links = comic.get("links") or {}
    if isinstance(links, dict):
        al = str(links.get("anilist") or links.get("anilist_id") or "").strip()
        if al:
            if m := re.search(r"(\d+)", al):
                return "anilist", m.group(1)

    queries = []
    main_title = clean(comic.get("title") or "")
    if main_title:
        queries.append(main_title)
    for alt in comic.get("md_titles") or []:
        if isinstance(alt, dict) and clean(alt.get("title")):
            queries.append(clean(alt["title"]))
    queries = list(dict.fromkeys(queries))

    for q in queries:
        try:
            res = http_json("https://graphql.anilist.co", method="POST", body={"query": ANILIST_SEARCH_QUERY, "variables": {"search": q}})
            media = (res.get("data") or {}).get("Media") or {}
            titles = media.get("title") or {}
            if media.get("id") and title_matches(q, titles.get("romaji"), titles.get("english"), titles.get("native")):
                return "anilist", str(media["id"])
        except Exception:
            pass

    for q in queries:
        try:
            results = http_json(f"https://api.tvmaze.com/search/shows?q={urllib.parse.quote(q)}")
            for entry in results or []:
                show = entry.get("show") if isinstance(entry, dict) else None
                if isinstance(show, dict) and show.get("id") and title_matches(q, show.get("name")):
                    return "tvmaze", str(show["id"])
        except Exception:
            pass

    raise ValueError(f"Could not find a matching AniList or TVmaze entry for {main_title or 'this anime'!r}; pass --source to set it manually.")


def _minutes_to_duration(minutes):
    if not isinstance(minutes, (int, float)) or minutes <= 0:
        return ""
    total = int(minutes * 60)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}"


def anilist_schedule(aid):
    res = http_json("https://graphql.anilist.co", method="POST", body={"query": ANILIST_AIRING_QUERY, "variables": {"id": int(aid)}})
    media = (res.get("data") or {}).get("Media")
    if not media:
        raise ValueError(f"AniList anime {aid} not found")
    now = datetime.now(timezone.utc).timestamp()
    aired = []
    ep_dates = {}
    for node in (media.get("airingSchedule") or {}).get("nodes") or []:
        if node.get("airingAt") and node["airingAt"] <= now and node.get("episode"):
            ep_num = str(node["episode"])
            aired.append(ep_num)
            ep_dates[normalize_number(ep_num)] = datetime.fromtimestamp(node["airingAt"], tz=timezone.utc).strftime("%Y-%m-%d")
    next_ep = media.get("nextAiringEpisode")
    if not aired and next_ep and next_ep.get("episode"):
        aired = [str(n) for n in range(1, int(next_ep["episode"]))]
    elif not aired and media.get("status") == "FINISHED" and media.get("episodes"):
        aired = [str(n) for n in range(1, int(media["episodes"]) + 1)]
    next_info = None
    if next_ep and next_ep.get("episode") and next_ep.get("airingAt"):
        dt = datetime.fromtimestamp(next_ep["airingAt"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        next_info = f"Ep {next_ep['episode']} airs {dt}"
    default_duration = _minutes_to_duration(media.get("duration"))
    return aired, next_info, ep_dates, default_duration


def aired_from_anilist(aid):
    aired, next_info, _, _ = anilist_schedule(aid)
    return aired, next_info


def aired_from_tvmaze(show_id):
    now = datetime.now(timezone.utc)
    eps = http_json(f"https://api.tvmaze.com/shows/{show_id}/episodes")
    aired = []
    for ep in eps:
        stamp = ep.get("airstamp") or ep.get("airdate")
        if not stamp or ep.get("number") is None:
            continue
        try:
            dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt <= now:
                aired.append(str(ep["number"]))
        except ValueError:
            pass
    return aired, None


def load_watchlist(path):
    entries = []
    if not path.is_file():
        return entries
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "|" not in line:
            continue
        slug_part, source_part = [p.strip() for p in line.split("|", 1)]
        if slug_part and source_part:
            entries.append((slug_from(slug_part), source_part))
    return entries


def save_watchlist(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Watchlist format: comick-slug | anilist:ID (or tvmaze:ID)"]
    lines.extend(f"{slug} | {src}" for slug, src in entries)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def filter_missing_episodes(output_path, missing_numbers, ep_dates=None, default_duration=""):
    text = output_path.read_text(encoding="utf-8")
    wanted = {normalize_number(n) for n in missing_numbers}
    ep_dates = ep_dates or {}
    kept = []
    found_nums = []
    for block in re.split(r"\r?\n(?=\s*Episode\s+[^:\r\n]+:)", text):
        m = re.match(r"^\s*Episode\s+([^:\r\n]+):", block)
        if not m:
            continue
        num = normalize_number(m.group(1).strip())
        if num in wanted:
            lines = block.strip().splitlines()
            if ep_dates.get(num):
                lines = [
                    f"Aired: {ep_dates[num]}" if re.match(r"^Aired:\s*$", line, re.I) else line
                    for line in lines
                ]
            if default_duration:
                lines = [
                    f"Duration: {default_duration}" if re.match(r"^Duration:\s*$", line, re.I) else line
                    for line in lines
                ]
            kept.append("\n".join(lines))
            found_nums.append(num)
    if not kept:
        return []
    output_path.write_text("\n\n".join(kept) + "\n", encoding="utf-8", newline="\n")
    return found_nums


def _find_tvmaze_show_id(queries):
    for q in queries:
        try:
            results = http_json(f"https://api.tvmaze.com/search/shows?q={urllib.parse.quote(q)}")
            for entry in results or []:
                show = entry.get("show") if isinstance(entry, dict) else None
                if isinstance(show, dict) and show.get("id") and title_matches(q, show.get("name")):
                    return str(show["id"])
        except Exception:
            pass
    return None


def _series_matches(output_path, queries):
    for line in output_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("Series:"):
            series = line.split(":", 1)[1].strip()
            return any(title_matches(q, series) for q in queries)
    return False


def format_missing_episodes(slug, comic, kind, sid, missing, ep_dates=None, default_duration="", auto_upload=False):
    title = clean(comic.get("title") or slug)
    queries = [title]
    for alt in comic.get("md_titles") or []:
        if isinstance(alt, dict) and clean(alt.get("title")):
            queries.append(clean(alt["title"]))
    queries = list(dict.fromkeys(q for q in queries if q))

    stage_dir = DATA_DIR / "import" / slug
    if stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)
    stage_dir.mkdir(parents=True, exist_ok=True)
    staged_output = stage_dir / "output.txt"

    jikan_fmt = ROOT / "tools" / "public" / "jikan-importer" / "format_episodes.py"
    tvmaze_fmt = ROOT / "tools" / "public" / "tvmaze-importer" / "format_episodes.py"
    uploader = ROOT / "tools" / "public" / "crunchyroll-importer" / "upload_episodes.py"
    final_output = DATA_DIR / "output.txt"
    final_images = DATA_DIR / "images"

    tvmaze_id = sid if kind == "tvmaze" else _find_tvmaze_show_id(queries)
    providers = []
    if tvmaze_id:
        providers.append(("tvmaze", [tvmaze_id]))
    providers.append(("jikan", queries))

    for provider, provider_queries in providers:
        for query in provider_queries:
            if staged_output.exists():
                staged_output.unlink()
            cmd = (
                [sys.executable, str(tvmaze_fmt), "--show", query, "--output", str(staged_output)]
                if provider == "tvmaze"
                else [sys.executable, str(jikan_fmt), "--anime", query, "--output", str(staged_output)]
            )
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0 or not staged_output.is_file():
                continue
            if provider == "jikan" and not _series_matches(staged_output, queries):
                continue
            found = filter_missing_episodes(staged_output, missing, ep_dates=ep_dates, default_duration=default_duration)
            if not found:
                continue

            # Copy formatted output.txt and cached preview images into data/ so Step 2 (episode-list) and Step 3 (upload) work like every other importer.
            final_output.parent.mkdir(parents=True, exist_ok=True)
            final_output.write_text(staged_output.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
            if final_images.exists():
                shutil.rmtree(final_images, ignore_errors=True)
            staged_images = stage_dir / "images"
            if staged_images.is_dir():
                shutil.copytree(staged_images, final_images)

            out.step(f"Formatted episode(s) {', '.join(found)} from {provider.title()} ({query}) into {final_output}")
            if not auto_upload:
                return provider, found, False

            env = os.environ.copy()
            env["COMICK_TOOLS_IMPORTER_ID"] = f"{provider}-importer"
            env["COMICK_TOOLS_IMPORTER_NOTE"] = (
                "Episode metadata source: TVmaze (https://www.tvmaze.com/)."
                if provider == "tvmaze"
                else "Episode metadata source: MyAnimeList via Jikan (https://jikan.moe/)."
            )
            up = subprocess.run(
                [sys.executable, str(uploader), "--input", str(final_output), "--slug", slug, "--yes"],
                env=env,
            )
            if up.returncode == 0:
                return provider, found, True
            out.warn(f"Upload via {provider.title()} failed for {slug} (exit {up.returncode}); trying next source...")
            break
    return None, [], False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, default="", help="ComicK anime link or slug to add/check")
    parser.add_argument("--source", default="", help="Optional anilist:ID, tvmaze:ID, or URL override")
    parser.add_argument("--import-missing", action="store_true", help="Import newly aired missing episodes from Kitsu or TVmaze")
    parser.add_argument("--watchlist", type=Path, default=DATA_DIR / "watchlist.txt")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "status.txt")
    args = parser.parse_args()

    require_terms()
    if args.source and not args.slug:
        err.fail("ComicK anime link or slug is required when --source is set.")
        return 1

    try:
        settings = comick_settings()
    except SettingsError as e:
        err.fail("Settings problem", [("Error", str(e))])
        return 1

    api = connect(settings, user_agent="comick-tools/airing-watcher")
    watchlist = load_watchlist(args.watchlist)
    prefetched_comics = {}

    if args.slug:
        try:
            comic = comic_details(api, args.slug, anime=True)
            prefetched_comics[args.slug] = comic
            if args.source:
                kind, sid = parse_source(args.source)
            else:
                kind, sid = resolve_source_from_comic(comic)
        except (ApiError, ValueError) as e:
            err.fail("Could not add anime", [("Error", getattr(e, "message", str(e)))])
            return 1
        entry = (args.slug, f"{kind}:{sid}")
        watchlist = [w for w in watchlist if w[0] != args.slug]
        watchlist.append(entry)
        save_watchlist(args.watchlist, watchlist)
        out.step(f"Added {args.slug} ({kind}:{sid}) to watchlist")

    if not watchlist:
        err.fail("Watchlist is empty", [("Fix", "Paste a ComicK anime link/slug, or add lines to data/watchlist.txt")])
        return 1

    for slug, src in watchlist:
        try:
            kind, sid = parse_source(src)
            comic = prefetched_comics.get(slug) or comic_details(api, slug, anime=True)
            hid = comic["hid"]
            title = clean(comic.get("title") or slug)
            existing = {
                normalize_number(ep["chap"])
                for ep in list_entries(api, hid, episodes=True)
                if ep.get("chap") not in (None, "")
            }
            ep_dates = {}
            default_duration = ""
            if kind == "anilist":
                aired, next_info, ep_dates, default_duration = anilist_schedule(sid)
            else:
                aired, next_info = aired_from_tvmaze(sid)

            missing = sorted({normalize_number(n) for n in aired} - existing, key=lambda x: Decimal(x) if x.replace(".", "", 1).isdigit() else Decimal(0))
            if missing:
                out.warn(f"{title} ({slug}): {plural(len(missing), 'newly aired episode')} missing on ComicK -> {', '.join(missing)}")
                provider, formatted, uploaded = format_missing_episodes(
                    slug, comic, kind, sid, missing, ep_dates=ep_dates, default_duration=default_duration, auto_upload=args.import_missing
                )
                if uploaded:
                    out.step(f"{title} ({slug}): imported episode(s) {', '.join(formatted)} from {provider.title()}")
                elif formatted:
                    out.step(f"{title} ({slug}): ready to review and upload episode(s) {', '.join(formatted)}")
                elif provider is None:
                    out.warn(f"{title} ({slug}): no available source (TVmaze/Jikan) had episodes {', '.join(missing)} yet.")
            else:
                out.step(f"{title} ({slug}): up to date ({len(existing)} episodes on ComicK)")
            if next_info:
                out.say(f"    Next: {next_info}")
        except (ApiError, ValueError, Exception) as e:
            out.warn(f"{slug}: check failed ({e})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
