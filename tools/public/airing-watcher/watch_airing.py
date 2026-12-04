#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Check airing anime on AniList, Jikan (MAL), or TVmaze against ComicK."""

import argparse
import json
import re
import sys
import urllib.request
from datetime import date, datetime, timezone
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
    title { romaji english }
    nextAiringEpisode { episode airingAt }
    airingSchedule(notYetAired: false, perPage: 50) {
      nodes { episode airingAt }
    }
  }
}
"""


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
    if m := re.search(r"anilist\.co/anime/(\d+)", raw):
        return "anilist", m.group(1)
    if m := re.search(r"myanimelist\.net/anime/(\d+)", raw):
        return "mal", m.group(1)
    if m := re.search(r"tvmaze\.com/shows/(\d+)", raw):
        return "tvmaze", m.group(1)
    if m := re.match(r"^(anilist|mal|jikan|tvmaze):(\d+)$", raw, re.I):
        kind = m.group(1).lower()
        return ("mal" if kind == "jikan" else kind), m.group(2)
    raise ValueError(f"Unrecognized source {raw!r}. Use anilist:ID, mal:ID, tvmaze:ID, or a URL.")


def aired_from_anilist(aid):
    res = http_json("https://graphql.anilist.co", method="POST", body={"query": ANILIST_AIRING_QUERY, "variables": {"id": int(aid)}})
    media = (res.get("data") or {}).get("Media")
    if not media:
        raise ValueError(f"AniList anime {aid} not found")
    now = datetime.now(timezone.utc).timestamp()
    aired = []
    for node in (media.get("airingSchedule") or {}).get("nodes") or []:
        if node.get("airingAt") and node["airingAt"] <= now and node.get("episode"):
            aired.append(str(node["episode"]))
    next_ep = media.get("nextAiringEpisode")
    if not aired and next_ep and next_ep.get("episode"):
        aired = [str(n) for n in range(1, int(next_ep["episode"]))]
    elif not aired and media.get("status") == "FINISHED" and media.get("episodes"):
        aired = [str(n) for n in range(1, int(media["episodes"]) + 1)]
    next_info = None
    if next_ep and next_ep.get("episode") and next_ep.get("airingAt"):
        dt = datetime.fromtimestamp(next_ep["airingAt"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        next_info = f"Ep {next_ep['episode']} airs {dt}"
    return aired, next_info


def aired_from_mal(mal_id):
    today = date.today().isoformat()
    aired, page = [], 1
    while True:
        payload = http_json(f"https://api.jikan.moe/v4/anime/{mal_id}/episodes?page={page}")
        batch = payload.get("data") or []
        for ep in batch:
            ad = str(ep.get("aired") or "")[:10]
            if ad and ad <= today and ep.get("mal_id"):
                aired.append(str(ep["mal_id"]))
        if not (payload.get("pagination") or {}).get("has_next_page") or not batch:
            break
        page += 1
    return aired, None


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
    lines = ["# Watchlist format: comick-slug | anilist:ID (or mal:ID / tvmaze:ID)"]
    lines.extend(f"{slug} | {src}" for slug, src in entries)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, default="", help="ComicK anime slug to add/check")
    parser.add_argument("--source", default="", help="anilist:ID, mal:ID, tvmaze:ID, or URL")
    parser.add_argument("--watchlist", type=Path, default=DATA_DIR / "watchlist.txt")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "status.txt")
    args = parser.parse_args()

    require_terms()
    watchlist = load_watchlist(args.watchlist)
    if args.slug and args.source:
        try:
            kind, sid = parse_source(args.source)
        except ValueError as e:
            err.fail("Invalid source", [("Error", str(e))])
            return 1
        entry = (args.slug, f"{kind}:{sid}")
        watchlist = [w for w in watchlist if w[0] != args.slug]
        watchlist.append(entry)
        save_watchlist(args.watchlist, watchlist)
        out.step(f"Added {args.slug} ({kind}:{sid}) to watchlist")
    elif args.slug or args.source:
        err.fail("Both --slug and --source are needed when adding an anime.")
        return 1

    if not watchlist:
        err.fail("Watchlist is empty", [("Fix", "Pass --slug and --source, or add lines to data/watchlist.txt")])
        return 1

    try:
        settings = comick_settings(ROOT / ".env")
    except SettingsError as e:
        err.fail("Settings problem", [("Error", str(e))])
        return 1

    api = connect(settings, user_agent="comick-tools/airing-watcher")
    report_lines = [f"Airing Watcher Report ({datetime.now().strftime('%Y-%m-%d %H:%M')})", ""]

    for slug, src in watchlist:
        try:
            kind, sid = parse_source(src)
            comic = comic_details(api, slug, anime=True)
            hid = comic["hid"]
            title = clean(comic.get("title") or slug)
            existing = {
                normalize_number(ep["chap"])
                for ep in list_entries(api, hid, episodes=True)
                if ep.get("chap") not in (None, "")
            }
            if kind == "anilist":
                aired, next_info = aired_from_anilist(sid)
            elif kind == "mal":
                aired, next_info = aired_from_mal(sid)
            else:
                aired, next_info = aired_from_tvmaze(sid)

            missing = sorted({normalize_number(n) for n in aired} - existing, key=lambda x: Decimal(x) if x.replace(".", "", 1).isdigit() else Decimal(0))
            if missing:
                out.warn(f"{title} ({slug}): {plural(len(missing), 'newly aired episode')} missing on ComicK -> {', '.join(missing)}")
            else:
                out.step(f"{title} ({slug}): up to date ({len(existing)} episodes on ComicK)")
            if next_info:
                out.say(f"    Next: {next_info}")

            report_lines.append(f"{title} ({slug}) [{kind}:{sid}]")
            report_lines.append(f"  On ComicK: {len(existing)} episode(s)")
            report_lines.append(f"  Missing aired episode(s): {', '.join(missing) if missing else 'none (up to date)'}")
            if next_info:
                report_lines.append(f"  {next_info}")
            report_lines.append("")
        except (ApiError, ValueError, Exception) as e:
            out.warn(f"{slug}: check failed ({e})")
            report_lines.append(f"{slug} [{src}]: ERROR - {e}")
            report_lines.append("")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(report_lines), encoding="utf-8", newline="\n")
    out.step(f"Saved airing report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
