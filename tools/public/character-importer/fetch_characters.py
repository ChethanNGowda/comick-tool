#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Fetch character metadata and portraits from Shikimori, Bangumi, TVmaze, or local IMDb JSON."""

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))
from comick_tools.api import ApiError, comic_details, connect, slug_from  # noqa: E402
from comick_tools.console import clean, err, out, plural  # noqa: E402
from comick_tools.env import SettingsError, comick_settings  # noqa: E402
from comick_tools.terms import require_terms  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"
TIMEOUT = 20
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"}
CONTENT_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}


def http_json(url, method="GET", body=None):
    headers = {"User-Agent": "ComicK-Tools-Character-Importer/1.0", "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _norm_title(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", clean(text or "").casefold())).strip()


def title_matches(query, *candidates):
    """Return True when at least one candidate title reasonably matches query."""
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


def fetch_shikimori(query, media_type):
    kind = "animes" if media_type == "ANIME" else "mangas"
    sid = None
    if m := re.search(r"shikimori\.one/(animes|mangas)/[a-z]?(\d+)", query, re.I):
        kind = m.group(1).lower()
        sid = m.group(2)
    elif query.isdecimal():
        sid = query

    if not sid:
        results = http_json(f"https://shikimori.one/api/{kind}?search={urllib.parse.quote(query)}&limit=5")
        matching = [r for r in (results or []) if title_matches(query, r.get("name"), r.get("russian"))]
        if not matching:
            raise ValueError(f"No Shikimori {kind[:-1]} matched {query!r}")
        exact = [r for r in matching if _norm_title(r.get("name")) == _norm_title(query)]
        item = (exact or matching)[0]
        sid = str(item["id"])
        series_title = clean(item.get("name"))
    else:
        item = http_json(f"https://shikimori.one/api/{kind}/{sid}")
        series_title = clean(item.get("name"))

    roles = http_json(f"https://shikimori.one/api/{kind}/{sid}/roles")
    chars = []
    for entry in roles:
        c = entry.get("character")
        if not isinstance(c, dict) or not c.get("name"):
            continue
        img = (c.get("image") or {}).get("original") or (c.get("image") or {}).get("preview") or ""
        if img.startswith("/"):
            img = "https://shikimori.one" + img
        if "missing_" in img:
            img = ""
        role_list = entry.get("roles") or ["Supporting"]
        role = "main" if any(r.lower() == "main" for r in role_list) else "supporting"
        url = c.get("url") or ""
        if url.startswith("/"):
            url = "https://shikimori.one" + url
        chars.append({
            "name": clean(c.get("name")),
            "native": clean(c.get("russian") or ""),
            "role": role,
            "image_url": img,
            "source": url,
        })
    return series_title, f"Shikimori {kind[:-1]} {sid}", chars


def fetch_bangumi(query, media_type):
    type_id = 2 if media_type == "ANIME" else 1
    sid = None
    series_title = query
    if m := re.search(r"(?:bgm\.tv|bangumi\.tv)/subject/(\d+)", query, re.I):
        sid = m.group(1)
    elif query.isdecimal():
        sid = query

    candidates = []
    if sid:
        subj = http_json(f"https://api.bgm.tv/v0/subjects/{sid}")
        candidates = [subj]
    else:
        res = http_json(
            "https://api.bgm.tv/v0/search/subjects",
            method="POST",
            body={"keyword": query, "filter": {"type": [type_id]}},
        )
        candidates = (res.get("data") or [])[:5]
        if not candidates:
            raise ValueError(f"No Bangumi subject matched {query!r}")

    chosen = None
    raw_chars = []
    for cand in candidates:
        cid = cand.get("id")
        if not cid:
            continue
        if not sid and not title_matches(query, cand.get("name"), cand.get("name_cn")):
            continue
        batch = http_json(f"https://api.bgm.tv/v0/subjects/{cid}/characters")
        if batch:
            chosen = cand
            raw_chars = batch
            break
    if not chosen:
        raise ValueError(f"Bangumi had no matching characters for {query!r}")

    series_title = clean(chosen.get("name_cn") or chosen.get("name"))
    chars = []
    for c in raw_chars:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        imgs = c.get("images") or {}
        img = imgs.get("large") or imgs.get("medium") or imgs.get("grid") or ""
        rel = clean(c.get("relation") or "")
        role = "main" if "主" in rel or "main" in rel.lower() else "supporting"
        chars.append({
            "name": clean(c.get("name")),
            "native": "",
            "role": role,
            "image_url": img,
            "source": f"https://bgm.tv/character/{c['id']}" if c.get("id") else "",
        })
    return series_title, f"Bangumi {chosen['id']}", chars


def fetch_tvmaze(query):
    sid = None
    if m := re.search(r"tvmaze\.com/shows/(\d+)", query, re.I):
        sid = m.group(1)
    elif query.isdecimal():
        sid = query

    if sid:
        show = http_json(f"https://api.tvmaze.com/shows/{sid}?embed=cast")
    else:
        show = http_json(f"https://api.tvmaze.com/singlesearch/shows?q={urllib.parse.quote(query)}&embed=cast")
    if not isinstance(show, dict) or not show.get("id"):
        raise ValueError(f"No TVmaze show matched {query!r}")

    series_title = clean(show.get("name"))
    cast = ((show.get("_embedded") or {}).get("cast")) or []
    if not cast:
        raise ValueError(f"TVmaze had no cast/characters for {series_title}")

    chars = []
    seen = set()
    for entry in cast:
        ch = entry.get("character") or {}
        person = entry.get("person") or {}
        name = clean(ch.get("name"))
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        img = (ch.get("image") or {}).get("original") or (ch.get("image") or {}).get("medium") or ""
        va = clean(person.get("name"))
        chars.append({
            "name": name,
            "native": f"Voice: {va}" if va else "",
            "role": "main" if len(chars) < 5 else "supporting",
            "image_url": img,
            "source": ch.get("url") or "",
        })
    return series_title, f"TVmaze {show['id']}", chars


def fetch_imdb_local(input_path):
    if not input_path.is_file():
        raise ValueError(f"Paste an IMDb pageProps JSON into {input_path} first.")
    payload = json.loads(input_path.read_text(encoding="utf-8-sig"))
    page = payload.get("pageProps") or {}
    content = page.get("contentData") or {}
    entity = content.get("entityMetadata") or (content.get("data") or {}).get("title") or {}
    series_title = clean((entity.get("titleText") or {}).get("text") or "IMDb Title")
    cast_groups = entity.get("castV2") or []
    chars = []
    for group in cast_groups:
        for credit in (group.get("credits") or []):
            name_obj = credit.get("name") or {}
            actor = clean((name_obj.get("nameText") or {}).get("text"))
            credited_chars = [clean(c.get("name")) for c in (credit.get("characters") or []) if clean(c.get("name"))]
            label = ", ".join(credited_chars) if credited_chars else actor
            if not label:
                continue
            chars.append({
                "name": label,
                "native": f"Actor: {actor}" if credited_chars and actor else "",
                "role": "main" if len(chars) < 5 else "supporting",
                "image_url": ((name_obj.get("primaryImage") or {}).get("url")) or "",
                "source": f"https://www.imdb.com/name/{name_obj['id']}/" if name_obj.get("id") else "",
            })
    if not chars:
        raise ValueError("No cast/character entries found in IMDb JSON (entityMetadata.castV2).")
    return series_title, "IMDb JSON", chars


def clear_images(folder):
    if not folder.is_dir():
        return
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            p.unlink()


def download_image(url, stem, folder):
    req = urllib.request.Request(url, headers={"User-Agent": "ComicK-Tools-Character-Importer/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        ctype = resp.headers.get_content_type().lower()
        data = resp.read(15 * 1024 * 1024 + 1)
    ext = CONTENT_TYPES.get(ctype) or os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if ext not in IMAGE_EXTS:
        ext = ".jpg"
    name = stem + ext
    (folder / name).write_bytes(data)
    return f"{folder.name}/{name}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, default="", help="ComicK comic/anime link or slug")
    parser.add_argument("--source", choices=("auto", "shikimori", "bangumi", "tvmaze", "imdb"), default="auto")
    parser.add_argument("--no-images", dest="images", action="store_false")
    parser.add_argument("--input", type=Path, default=DATA_DIR / "input.json")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "characters.txt")
    args = parser.parse_args()

    source = args.source
    if source == "imdb":
        try:
            series_title, source_tag, characters = fetch_imdb_local(args.input)
        except Exception as e:
            err.fail("IMDb local character import failed", [("Error", str(e))])
            return 1
    else:
        require_terms()
        slug = args.slug or slug_from(input("ComicK comic/anime link or slug: ").strip())
        if not slug:
            err.fail("A ComicK link or slug is required.")
            return 1

        try:
            settings = comick_settings()
            api = connect(settings, user_agent="comick-tools/character-importer")
            comic = comic_details(api, slug)
        except SettingsError as e:
            err.fail("Settings problem", [("Error", str(e))])
            return 1
        except ApiError as e:
            err.fail("Could not look up title on ComicK", [(slug, e.message)])
            return 1

        media_type = "ANIME" if str(comic.get("media_type") or "").lower() == "anime" else "MANGA"
        md_id = str(comic.get("id") or "")
        main_title = clean(comic.get("title") or slug.replace("-", " "))
        alt_titles = []
        for t in comic.get("md_titles") or []:
            if isinstance(t, dict) and clean(t.get("title")):
                alt_titles.append(clean(t["title"]))
        queries = [main_title] + [t for t in alt_titles if t != main_title][:5]
        links = comic.get("links") or {}
        mal_id = str(links.get("mal") or "").strip() if isinstance(links, dict) else ""
        out.step(f"Resolved ComicK title: {main_title} ({media_type.lower()}, md_id={md_id})")

        if source == "auto":
            order = ["shikimori", "bangumi"] + (["tvmaze"] if media_type == "ANIME" else [])
        else:
            order = [source]

        series_title = source_tag = ""
        characters = []
        errors = []
        for provider in order:
            try:
                if provider == "shikimori":
                    for q in ([mal_id] if mal_id else []) + queries:
                        try:
                            series_title, source_tag, characters = fetch_shikimori(q, media_type)
                            if characters:
                                break
                        except Exception:
                            continue
                elif provider == "bangumi":
                    for q in queries:
                        try:
                            series_title, source_tag, characters = fetch_bangumi(q, media_type)
                            if characters:
                                break
                        except Exception:
                            continue
                elif provider == "tvmaze":
                    series_title, source_tag, characters = fetch_tvmaze(main_title)
                if characters:
                    break
            except Exception as e:
                errors.append((provider, str(e)))

        if not characters:
            err.fail(f"Could not fetch characters for {main_title!r}", errors)
            return 1

    images_dir = args.output.parent / "images"
    local_images = {}
    if args.images:
        clear_images(images_dir)
        jobs = [(i, c["image_url"], f"char-{i + 1}") for i, c in enumerate(characters) if c["image_url"]]
        if jobs:
            images_dir.mkdir(parents=True, exist_ok=True)
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = {pool.submit(download_image, url, stem, images_dir): i for i, url, stem in jobs}
                for count, future in enumerate(as_completed(futures), start=1):
                    idx = futures[future]
                    try:
                        local_images[idx] = future.result()
                    except Exception:
                        pass
                    out.progress(f"Downloading portraits {count}/{len(jobs)}")
            out.end_progress()

    blocks = [f"Series: {series_title} ({source_tag})", ""]
    for i, c in enumerate(characters):
        c["local_image"] = local_images.get(i, "")
        lines = [f"Character {i + 1}: ({c['role']})", f"Name: {c['name']}"]
        if c["native"]:
            lines.append(f"Other: {c['native']}")
        lines.append(f"Portrait: {c['local_image'] or c['image_url']}")
        if c["source"]:
            lines.append(f"Source: {c['source']}")
        blocks.append("\n".join(lines))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")
    json_path = args.output.with_suffix(".json")
    json_payload = {
        "series": series_title,
        "slug": locals().get("slug", ""),
        "md_id": locals().get("md_id", ""),
        "source": source_tag,
        "characters": characters,
    }
    json_path.write_text(json.dumps(json_payload, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")

    out.step(f"Fetched {plural(len(characters), 'character')} for {series_title} ({source_tag})")
    if args.images:
        out.step(f"Downloaded {plural(len(local_images), 'portrait')} to {images_dir}")
    out.say(f"  Saved {args.output} and {json_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
