# SPDX-License-Identifier: GPL-3.0-only

"""Format a locally supplied IMDb pageProps episode response.

Reads the pasted pageProps JSON, extracts series and episode metadata, and
downloads episode preview images next to output.txt unless --no-images is
passed. Request context, headers, cookies, and unrelated page state are not
retained.
"""

import argparse
import html
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

DATA_DIR = Path(__file__).resolve().parent / "data"
TCONST_RE = re.compile(r"^tt\d+$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")

IMDB_IMAGE_HOSTS = {"m.media-amazon.com", "images-na.ssl-images-amazon.com"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}
CONTENT_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}
DOWNLOAD_WORKERS = 8
DOWNLOAD_TIMEOUT = 20
DOWNLOAD_RETRIES = 2
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-i", "--input", type=Path, default=DATA_DIR / "input.json")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "output.txt")
    parser.add_argument(
        "--no-images",
        dest="images",
        action="store_false",
        help="skip downloading previews and keep IMDb URLs instead",
    )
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


def imdb_image_url(value):
    """Return value if it is an https URL on an approved IMDb image CDN."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value:
        return ""
    try:
        parsed = urlparse(value)
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or host not in IMDB_IMAGE_HOSTS:
        return ""
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        return ""
    return value


class _ImdbRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not imdb_image_url(newurl):
            raise urllib.error.URLError("redirect left the approved IMDb image hosts")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


IMAGE_OPENER = urllib.request.build_opener(_ImdbRedirectHandler())


def clear_images(folder):
    """Delete image files from the previous run directly inside folder."""
    if not folder.is_dir():
        return 0
    removed = 0
    for path in folder.iterdir():
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS:
            path.unlink()
            removed += 1
    return removed


def fetch(url):
    if not imdb_image_url(url):
        raise ValueError("not an IMDb https image link, skipped")
    request = urllib.request.Request(url, headers={"User-Agent": "comick-tools/imdb-importer"})
    last_error = None
    for attempt in range(DOWNLOAD_RETRIES + 1):
        try:
            with IMAGE_OPENER.open(request, timeout=DOWNLOAD_TIMEOUT) as response:
                content_type = response.headers.get_content_type().lower()
                if not content_type.startswith("image/"):
                    raise ValueError(f"got {content_type} instead of an image")
                data = response.read(MAX_IMAGE_BYTES + 1)
                if len(data) > MAX_IMAGE_BYTES:
                    raise ValueError("image is over 20 MB")
                return data, content_type
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise
            last_error = e
        except (urllib.error.URLError, OSError) as e:
            last_error = e
        time.sleep(0.5 * (attempt + 1))
    raise last_error


def download(url, stem, folder):
    data, content_type = fetch(url)
    ext = CONTENT_TYPES.get(content_type) or os.path.splitext(urlparse(url).path)[1].lower()
    if ext not in IMAGE_EXTS:
        ext = ".png"
    name = stem + ext
    (folder / name).write_bytes(data)
    return name, len(data)


def describe_error(e):
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    reason = e.reason if isinstance(e, urllib.error.URLError) else e
    if isinstance(reason, socket.gaierror):
        return "host not found"
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return "timed out"
    return str(reason) or type(reason).__name__


def download_all(rows, folder):
    """Fetch available preview images in parallel.

    Returns ({index: relative_path}, failures, total_bytes). Any failed image
    falls back to its remote URL instead of failing the whole run.
    """
    jobs = [(i, row["preview"], f"episode-{i + 1}") for i, row in enumerate(rows) if row.get("preview")]
    if not jobs:
        return {}, [], 0

    folder.mkdir(parents=True, exist_ok=True)
    local, failures, total = {}, [], 0
    with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as pool:
        futures = {pool.submit(download, url, stem, folder): (i, url) for i, url, stem in jobs}
        for future in as_completed(futures):
            i, url = futures[future]
            try:
                name, size = future.result()
                local[i] = f"{folder.name}/{name}"
                total += size
            except Exception as e:
                failures.append((rows[i]["number"], describe_error(e), url))
    return local, failures, total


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
        episode_runtime = duration(episode.get("runtime"))
        estimated_runtime = not episode_runtime and bool(series_runtime)
        preview = imdb_image_url(record(episode.get("image")).get("url"))
        rows.append({
            "id": imdb_id,
            "number": number,
            "season": text(episode.get("season")),
            "title": title,
            "aired": episode_date(episode.get("releaseDate")),
            "duration": episode_runtime or series_runtime,
            "runtime_estimated": estimated_runtime,
            "description": text(episode.get("plot")),
            "preview": preview,
        })
    return series_id, series_title, series_runtime, rows


def format_rows(series_id, series_title, rows, local_previews=None):
    local_previews = local_previews or {}
    blocks = []
    for i, row in enumerate(rows):
        preview = local_previews.get(i) or row.get("preview", "")
        lines = [
            f"Episode {row['number']}: (main)",
            f"English Title: {row['title']}",
            f"Duration: {row['duration']}",
            f"Runtime Source: {'IMDb series runtime estimate - verify before upload' if row['runtime_estimated'] else 'IMDb episode runtime' if row['duration'] else 'No source runtime'}",
            f"Aired: {row['aired']}",
            f"Description: {row['description']}",
        ]
        if row["season"]:
            lines.append(f"Season: {row['season']}")
        if preview:
            lines.append(f"Preview: {preview}")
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

    images_dir = args.output.parent / "images"
    local_previews, failures = {}, []
    if args.images:
        clear_images(images_dir)
        local_previews, failures, _ = download_all(rows, images_dir)

    output = format_rows(series_id, series_title, rows, local_previews=local_previews)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(output)
    missing_runtime = sum(not row["duration"] for row in rows)
    estimated_runtime = sum(row["runtime_estimated"] for row in rows)
    missing_date = sum(not row["aired"] for row in rows)
    missing_description = sum(not row["description"] for row in rows)
    print(f"Formatted {len(rows)} IMDb episodes from {series_title} ({series_id}).")
    if args.images:
        print(f"Downloaded {len(local_previews)} episode preview image(s) to {images_dir}.")
        if failures:
            print(f"Note: {len(failures)} preview image(s) failed to download and kept their remote URL.")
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
