#!/usr/bin/env python3
"""Fetch a TVmaze show's episode JSON and prepare a ComicK review file.

TVmaze's public API is licensed under CC BY-SA. The UI links to TVmaze, and
each episode retains its TVmaze source link in output.txt. Episode images
provided by the API are cached only inside this importer's temporary data
directory, as permitted by TVmaze's API guidance.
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
import urllib.parse
import urllib.request
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

API_HOST = "api.tvmaze.com"
IMAGE_HOST = "static.tvmaze.com"
API_ROOT = f"https://{API_HOST}"
DATA_DIR = Path(__file__).resolve().parent / "data"
MAX_IMAGE_BYTES = 20 * 1024 * 1024
TIMEOUT = 20
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
IMAGE_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def clean(value):
    if value is None:
        return ""
    value = str(value)
    parser = TextOnly()
    parser.feed(value)
    return " ".join(CONTROL_RE.sub(" ", html.unescape(" ".join(parser.parts))).split())


def safe_https_url(value, host):
    if not isinstance(value, str):
        return None
    try:
        parsed = urllib.parse.urlparse(value)
        if parsed.scheme != "https" or parsed.hostname != host or parsed.username or parsed.password or parsed.port not in (None, 443):
            return None
        return value
    except ValueError:
        return None


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, host):
        self.host = host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if safe_https_url(newurl, self.host) is None:
            raise urllib.error.URLError("redirect left the approved TVmaze host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request_bytes(url, host, max_bytes, attempts=3):
    if safe_https_url(url, host) is None:
        raise ValueError("URL is outside the approved TVmaze host")
    opener = urllib.request.build_opener(SameHostRedirect(host))
    last = None
    for attempt in range(attempts):
        request = urllib.request.Request(url, headers={"User-Agent": "ComicK-Tools-TVmaze-Importer/1.0", "Accept": "application/json, image/*"})
        try:
            with opener.open(request, timeout=TIMEOUT) as response:
                content_type = response.headers.get_content_type().lower()
                data = response.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError("response exceeds the permitted size")
                return content_type, data
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise ValueError(f"TVmaze returned HTTP {error.code}") from error
            last = error
            retry_after = error.headers.get("Retry-After") if error.code == 429 else None
            try:
                delay = min(10, max(1, int(retry_after))) if retry_after else 2 ** attempt
            except ValueError:
                delay = 2 ** attempt
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as error:
            last = error
            delay = 2 ** attempt
        if attempt + 1 < attempts:
            time.sleep(delay)
    raise ValueError(f"TVmaze request failed after retries: {last}")


def get_json(path):
    content_type, data = request_bytes(API_ROOT + path, API_HOST, 12 * 1024 * 1024)
    if content_type != "application/json":
        raise ValueError("TVmaze returned a non-JSON response")
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("TVmaze returned invalid JSON") from error


def resolve_show(query):
    query = query.strip()
    match = re.search(r"/shows/(\d+)(?:/|$)", query)
    show_id = match.group(1) if match else query if query.isdecimal() else None
    if show_id:
        show = get_json(f"/shows/{show_id}")
        if not isinstance(show, dict) or not isinstance(show.get("id"), int):
            raise ValueError("TVmaze did not return a valid show")
        return show

    results = get_json("/search/shows?q=" + urllib.parse.quote(query))
    if not isinstance(results, list) or not results:
        raise ValueError(f"No TVmaze show matched {query!r}")
    exact = [item for item in results if clean((item.get("show") or {}).get("name")).casefold() == query.casefold()]
    candidates = exact or results
    if len(candidates) > 1:
        choices = []
        for item in candidates[:8]:
            show = item.get("show") or {}
            year = (show.get("premiered") or "")[:4]
            choices.append(f"{clean(show.get('name'))} ({year or 'year unknown'}) - TVmaze ID {show.get('id')}")
        raise ValueError("Several shows matched. Re-run using the TVmaze ID or show URL: " + "; ".join(choices))
    show = candidates[0].get("show") or {}
    if not isinstance(show.get("id"), int):
        raise ValueError("TVmaze search returned an invalid show")
    return show


def duration(minutes):
    if not isinstance(minutes, (int, float)) or minutes <= 0:
        return ""
    seconds = int(minutes * 60)
    hours, rest = divmod(seconds, 3600)
    mins, secs = divmod(rest, 60)
    return f"{hours}:{mins:02}:{secs:02}" if hours else f"{mins}:{secs:02}"


def episode_date(value):
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except (ValueError, TypeError):
        return ""


def image_signature(data, content_type):
    if content_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if content_type == "image/gif":
        return data[:6] in (b"GIF87a", b"GIF89a")
    return False


def clear_old_images(folder):
    if folder.is_symlink():
        raise ValueError("TVmaze image directory is a symbolic link; refusing cleanup")
    if not folder.exists():
        return
    for item in folder.iterdir():
        if item.is_symlink():
            continue
        if item.is_file() and item.name.startswith("tvmaze-episode-") and item.suffix.lower() in IMAGE_EXTENSIONS.values():
            item.unlink()
        elif item.is_file() and item.name.startswith("tvmaze-episode-") and item.name.endswith(".part"):
            item.unlink()


def save_episode_image(url, episode_id, folder):
    if safe_https_url(url, IMAGE_HOST) is None:
        return None, "invalid URL"
    try:
        content_type, data = request_bytes(url, IMAGE_HOST, MAX_IMAGE_BYTES)
    except (ValueError, urllib.error.URLError, TimeoutError, OSError):
        return None, "failed"
    extension = IMAGE_EXTENSIONS.get(content_type)
    if not extension or not image_signature(data, content_type):
        return None, "invalid"
    target = folder / f"tvmaze-episode-{episode_id}{extension}"
    temporary = target.with_name(target.name + ".part")
    temporary.write_bytes(data)
    temporary.replace(target)
    return target.name, "downloaded"


def format_output(show, episodes, output, season=None):
    if not isinstance(episodes, list):
        raise ValueError("TVmaze returned an invalid episode list")
    # TVmaze's default episode list omits specials. Keep the defensive checks
    # as well in case a provider response includes season-zero or unnumbered
    # records despite that endpoint contract.
    episodes = [
        episode for episode in episodes
        if isinstance(episode, dict)
        and isinstance(episode.get("season"), int)
        and episode["season"] > 0
        and episode.get("number") is not None
    ]
    if season is not None:
        episodes = [episode for episode in episodes if episode.get("season") == season]
    if not isinstance(episodes, list) or not episodes:
        if season is not None:
            raise ValueError(f"TVmaze returned no episodes for season {season}")
        raise ValueError("TVmaze returned no episodes for this show")
    episode_ids = set()
    clean_episodes = []
    for item in episodes:
        if not isinstance(item, dict) or not isinstance(item.get("id"), int) or item["id"] in episode_ids:
            raise ValueError("TVmaze episode response contains a missing or duplicate episode ID")
        episode_ids.add(item["id"])
        clean_episodes.append(item)

    image_dir = output.parent / "images"
    clear_old_images(image_dir)
    image_dir.mkdir(parents=True, exist_ok=True)
    name = clean(show.get("name")) or "TV show"
    show_url = safe_https_url(show.get("url"), "www.tvmaze.com")
    blocks = []
    image_count = 0
    for index, episode in enumerate(clean_episodes, start=1):
        title = clean(episode.get("name"))
        aired = episode_date(episode.get("airdate"))
        number = episode.get("number")
        season = episode.get("season")
        source_url = safe_https_url(episode.get("url"), "www.tvmaze.com")
        image = episode.get("image") if isinstance(episode.get("image"), dict) else {}
        image_url = safe_https_url(image.get("original") or image.get("medium"), IMAGE_HOST)
        local_preview, image_status = (None, "missing")
        if image_url:
            local_preview, image_status = save_episode_image(image_url, episode["id"], image_dir)
            if local_preview:
                image_count += 1
        # ComicK uses a single overall episode number. Keep the TVmaze season
        # and per-season number as provenance so users can verify the mapping.
        block = [
            f"Episode {index}: (main)",
            f"English Title: {title}",
            f"Duration: {duration(episode.get('runtime'))}",
            f"Aired: {aired}",
            f"Description: {clean(episode.get('summary'))}",
            f"Season: {season if season is not None else ''}",
            f"TVmaze Episode Number: {number if number is not None else ''}",
            f"Image Status: {image_status}",
        ]
        if local_preview:
            block.append(f"Preview: images/{local_preview}")
        elif image_url:
            # Kept as a reference only. The shared uploader won't treat a URL
            # as an image upload; this line helps review where it came from.
            block.append(f"Preview: {image_url}")
        if source_url:
            block.append(f"Source: {source_url}")
        blocks.append("\n".join(block))

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return name, len(clean_episodes), image_count, show_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", required=True, help="TVmaze show name, numeric ID, or URL")
    parser.add_argument("--season", help="only import this season number; use 0 for specials")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "output.txt")
    args = parser.parse_args()
    try:
        season = None
        if args.season is not None:
            season_text = args.season.strip()
            if not re.fullmatch(r"[1-9]\d*", season_text):
                raise ValueError("Season must be a positive whole number, such as 1")
            season = int(season_text)
        show = resolve_show(args.show)
        print(f"TVmaze selected: {clean(show.get('name'))} (ID {show.get('id')})")
        # The documented default endpoint excludes significant and
        # insignificant specials. Do not request specials for this importer.
        episodes = get_json(f"/shows/{show['id']}/episodes")
        name, count, images, show_url = format_output(show, episodes, args.output, season)
    except (ValueError, urllib.error.URLError, TimeoutError, OSError) as error:
        print(f"TVmaze import failed: {error}", file=sys.stderr)
        return 1
    scope = f"season {season} of {name}" if season is not None else name
    print(f"Formatted {count} episodes for {scope}.")
    print(f"Cached {images} episode images locally. TVmaze's regular episode endpoint excludes specials; source links are retained for attribution.")
    print(f"Source: {show_url or 'TVmaze'}")
    print(f"Output: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
