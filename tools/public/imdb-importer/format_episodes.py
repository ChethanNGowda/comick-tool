# SPDX-License-Identifier: GPL-3.0-only

"""Format a locally supplied IMDb pageProps episode response.

This script makes no network requests. It intentionally writes only the
series and episode metadata needed by the review workflow, not the original
pageProps request context, headers, cookies, or unrelated page state.
"""

import argparse
import html
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

DATA_DIR = Path(__file__).resolve().parent / "data"
TCONST_RE = re.compile(r"^tt\d+$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
IMDB_IMAGE_HOSTS = {"m.media-amazon.com", "images-na.ssl-images-amazon.com"}


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-i", "--input", type=Path, default=DATA_DIR / "input.json")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "output.txt")
    return parser.parse_args()


def record(value):
    return value if isinstance(value, dict) else {}


def text(value):
    if isinstance(value, dict):
        value = value.get("text") or value.get("plainText")
    if value is None:
        return ""
    return " ".join(CONTROL_RE.sub(" ", html.unescape(str(value))).split())


def episode_date(value):
    value = record(value)
    try:
        return date(int(value["year"]), int(value["month"]), int(value["day"])).isoformat()
    except (KeyError, TypeError, ValueError):
        return ""


def duration(value):
    if isinstance(value, dict):
        value = value.get("seconds")
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return ""
    if seconds <= 0:
        return ""
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    # Keep the three time components explicit so the editor can populate
    # Hours, Minutes and Seconds consistently (including 0:23:40).
    return f"{hours}:{minutes:02}:{seconds:02}"


def allowed_image_url(value):
    if not isinstance(value, str):
        return ""
    try:
        parsed = urlsplit(value)
        return value if (
            parsed.scheme == "https"
            and parsed.hostname in IMDB_IMAGE_HOSTS
            and not parsed.username
            and not parsed.password
            and parsed.port in (None, 443)
        ) else ""
    except ValueError:
        return ""


def extract(payload):
    page = record(record(payload).get("pageProps"))
    content = record(page.get("contentData"))
    entity = record(content.get("entityMetadata")) or record(record(content.get("data")).get("title"))
    section = record(content.get("section"))
    episodes = record(section.get("episodes")).get("items")
    series_id = text(entity.get("id")) or text(record(entity.get("meta")).get("canonicalId"))
    series_title = text(entity.get("titleText")) or text(entity.get("originalTitleText"))
    series_runtime = duration(record(entity.get("runtime")).get("seconds"))

    if not TCONST_RE.fullmatch(series_id):
        raise ValueError("series IMDb ID is missing or invalid")
    if not series_title:
        raise ValueError("series title is missing")
    if not isinstance(episodes, list) or not episodes:
        raise ValueError("no episode items found at pageProps.contentData.section.episodes.items")

    rows = []
    seen_episode_ids = set()
    for index, raw in enumerate(episodes, start=1):
        episode = record(raw)
        imdb_id = text(episode.get("id"))
        number = text(episode.get("episode"))
        title = text(episode.get("titleText"))
        if not TCONST_RE.fullmatch(imdb_id) or not number or not title:
            raise ValueError(f"episode item {index} needs an IMDb ID, episode number and title")
        if imdb_id in seen_episode_ids:
            raise ValueError(f"episode IMDb ID {imdb_id} appears more than once")
        seen_episode_ids.add(imdb_id)
        image = record(episode.get("image"))
        image_url = allowed_image_url(image.get("url"))
        episode_runtime = duration(episode.get("runtime"))
        estimated_runtime = not episode_runtime and bool(series_runtime)
        rows.append({
            "id": imdb_id,
            "number": number,
            "season": text(episode.get("season")),
            "title": title,
            "aired": episode_date(episode.get("releaseDate")),
            "duration": episode_runtime or series_runtime,
            "runtime_estimated": estimated_runtime,
            "description": text(episode.get("plot")),
            "preview": image_url,
        })
    return series_id, series_title, series_runtime, rows


def format_rows(series_id, series_title, rows):
    blocks = []
    for row in rows:
        lines = [
            f"Episode {row['number']}: (main)",
            f"English Title: {row['title']}",
            f"Duration: {row['duration']}",
            f"Runtime Source: {'IMDb series runtime estimate - verify before upload' if row['runtime_estimated'] else 'IMDb episode runtime' if row['duration'] else 'No source runtime'}",
            f"Aired: {row['aired']}",
            f"Description: {row['description']}",
        ]
        if row["preview"]:
            # Keep the supplied URL as provenance only. The uploader treats
            # remote preview URLs as optional and does not download them.
            lines.append(f"Preview: {row['preview']}")
            lines.append(f"Image Source URL: {row['preview']}")
            lines.append("Image Status: remote preview")
        else:
            lines.append("Image Status: missing URL")
        if row["season"]:
            lines.append(f"Season: {row['season']}")
        lines.extend((f"IMDb ID: {row['id']}", f"Series: {series_title}", f"Series IMDb ID: {series_id}",
                      f"Source: https://www.imdb.com/title/{row['id']}/"))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def main():
    args = parse_args()
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8-sig"))
        series_id, series_title, series_runtime, rows = extract(payload)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"IMDb input could not be formatted: {error}", file=sys.stderr)
        return 1

    output = format_rows(series_id, series_title, rows)

    # IMDb images are temporary import assets, matching the Crunchyroll
    # importer lifecycle. A valid new format run starts a fresh image set.
    # Validation above happens first, so malformed input never destroys the
    # previous review images.
    images_dir = args.output.parent / "images"
    if images_dir.exists():
        shutil.rmtree(images_dir)
    images_dir.mkdir(parents=True, exist_ok=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(output)
    missing_runtime = sum(not row["duration"] for row in rows)
    estimated_runtime = sum(row["runtime_estimated"] for row in rows)
    missing_date = sum(not row["aired"] for row in rows)
    missing_description = sum(not row["description"] for row in rows)
    print(f"Formatted {len(rows)} IMDb episodes from {series_title} ({series_id}).")
    if missing_runtime:
        print(f"Review required: {missing_runtime} episode(s) have no IMDb runtime; enter verified runtimes before upload.")
    if estimated_runtime:
        print(f"Review required: {estimated_runtime} episode(s) use the {series_runtime} series runtime as an estimate; verify before upload.")
    if missing_date:
        print(f"Review required: {missing_date} episode(s) have no valid air date.")
    if missing_description:
        print(f"Note: {missing_description} episode(s) have no description.")
    print("IMDb titleText is placed in English Title. Verify its language and wording before upload.")
    print(f"Output: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
