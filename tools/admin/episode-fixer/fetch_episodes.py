#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Fetch an anime's existing ComicK episodes into data/output.txt and data/baseline.json."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))

from comick_tools.api import ApiError, comic_details, connect, list_entries, normalize_number, number_key, slug_from  # noqa: E402
from comick_tools.console import clean, err, out, plural  # noqa: E402
from comick_tools.env import SettingsError, comick_settings  # noqa: E402
from comick_tools.terms import require_terms  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"


def format_duration(seconds):
    if not isinstance(seconds, int) or seconds <= 0:
        return ""
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, help="ComicK anime slug or link")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "output.txt")
    parser.add_argument("--baseline", type=Path, default=DATA_DIR / "baseline.json")
    args = parser.parse_args()

    require_terms()
    slug = args.slug or slug_from(input("ComicK anime link or slug: ").strip())
    if not slug:
        err.fail("An anime slug or link is required.")
        return 1

    try:
        settings = comick_settings()
    except SettingsError as e:
        err.fail("Settings problem", [("Error", str(e))])
        return 1

    api = connect(settings, user_agent="comick-tools/episode-fixer")
    try:
        comic = comic_details(api, slug, anime=True)
        hid = comic["hid"]
        title = clean(comic.get("title") or slug)
        items = list_entries(api, hid, episodes=True)
    except ApiError as e:
        err.fail("Could not load episodes from ComicK", [(slug, e.message)])
        return 1

    episodes = [i for i in items if i.get("chap") not in (None, "")]
    if not episodes:
        err.fail(f"No episodes found on ComicK for {title}.")
        return 1

    episodes.sort(key=lambda i: number_key(normalize_number(i["chap"])))

    blocks = []
    baseline = {}
    for item in episodes:
        num = normalize_number(item["chap"])
        profile = item.get("anime_episode_profiles") or {}
        ep_type = (profile.get("episode_type") or "main").lower()
        if ep_type not in ("main", "recap", "filler"):
            ep_type = "main"
        ep_title = clean(item.get("title") or f"Episode {num}")
        dur = format_duration(profile.get("duration"))
        aired = str(profile.get("aired_at") or "")[:10]
        desc = clean(profile.get("synopsis") or profile.get("description") or "")

        lines = [
            f"Episode {num}: ({ep_type})",
            f"English Title: {ep_title}",
            f"Duration: {dur}",
            f"Aired: {aired}",
            f"Description: {desc}",
            f"ComicK HID: {item.get('hid') or ''}",
        ]
        blocks.append("\n".join(lines))
        baseline[num] = {
            "hid": item.get("hid"),
            "type": ep_type,
            "title": ep_title,
            "duration": profile.get("duration") if isinstance(profile.get("duration"), int) else None,
            "aired": aired,
            "description": desc,
        }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")
    args.baseline.write_text(json.dumps({"slug": slug, "hid": hid, "episodes": baseline}, indent=2), encoding="utf-8", newline="\n")
    out.step(f"Loaded {plural(len(episodes), 'episode')} from {title} ({slug}) into Review")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
