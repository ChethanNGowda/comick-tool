#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Fetch manga character metadata from AniList or a saved Anime-Planet page."""

import argparse
from difflib import SequenceMatcher
from html.parser import HTMLParser
import json
import os
import re
import sys
import time
import urllib.error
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
    """Reject weak keyword-search results while allowing close title variants."""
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
        if len(q_tokens) < 2 or len(c_tokens) < 2:
            continue
        overlap = len(q_tokens & c_tokens)
        if overlap < 2:
            continue
        coverage = overlap / max(len(q_tokens), len(c_tokens))
        shared_ratio = overlap / min(len(q_tokens), len(c_tokens))
        if shared_ratio >= 0.9 and coverage >= 0.7:
            return True
        if SequenceMatcher(None, q_norm, c_norm).ratio() >= 0.88:
            return True
    return False


def fetch_anilist(query):
    sid = None
    if m := re.search(r"anilist\.(?:co|org)/manga/(\d+)", query, re.I):
        sid = m.group(1)
    elif query.isdecimal():
        sid = query

    def graphql(payload):
        return http_json(
            "https://graphql.anilist.co",
            method="POST",
            body=payload,
        ).get("data") or {}

    if sid:
        media_query = """
        query($id: Int!) {
          Media(id: $id, type: MANGA) {
            id
            title { romaji english native }
            characters(page: 1, perPage: 50) {
              pageInfo { hasNextPage }
              nodes {
                id
                name { full native }
                image { large }
                siteUrl
              }
            }
          }
        }
        """
        media = (graphql({"query": media_query, "variables": {"id": int(sid)}}).get("Media") or {})
    else:
        search_query = """
        query($search: String!) {
          Media(search: $search, type: MANGA) {
            id
            title { romaji english native }
            characters(page: 1, perPage: 50) {
              pageInfo { hasNextPage }
              nodes {
                id
                name { full native }
                image { large }
                siteUrl
              }
            }
          }
        }
        """
        media = (graphql({"query": search_query, "variables": {"search": query}}).get("Media") or {})
        title = media.get("title") or {}
        if not media or not title_matches(query, title.get("romaji"), title.get("english"), title.get("native")):
            raise ValueError(f"No AniList manga title matched {query!r}")

    if not media:
        raise ValueError(f"No AniList manga matched {query!r}")
    title = media.get("title") or {}
    series_title = clean(title.get("english") or title.get("romaji") or title.get("native") or query)

    chars = []
    seen_pages = set()
    page = 1
    while page <= 100:
        if page == 1:
            raw_chars = (((media.get("characters") or {}).get("nodes")) or [])
            has_next = ((media.get("characters") or {}).get("pageInfo") or {}).get("hasNextPage")
        else:
            page_query = """
            query($id: Int!, $page: Int!) {
              Media(id: $id, type: MANGA) {
                characters(page: $page, perPage: 50) {
                  pageInfo { hasNextPage }
                  nodes {
                    id
                    name { full native }
                    image { large }
                    siteUrl
                  }
                }
              }
            }
            """
            next_media = (graphql({"query": page_query, "variables": {"id": int(media["id"]), "page": page}}).get("Media") or {})
            character_data = next_media.get("characters") or {}
            raw_chars = character_data.get("nodes") or []
            has_next = (character_data.get("pageInfo") or {}).get("hasNextPage")

        for character in raw_chars:
            if not isinstance(character, dict):
                continue
            names = character.get("name") or {}
            name = clean(names.get("full"))
            native = clean(names.get("native"))
            if not name:
                continue
            fingerprint = name.casefold()
            if fingerprint in seen_pages:
                continue
            seen_pages.add(fingerprint)
            chars.append({
                "name": name,
                "native": native,
                "role": "supporting",
                "image_url": (character.get("image") or {}).get("large") or "",
                "source": clean(character.get("siteUrl")),
            })
        if not has_next:
            break
        page += 1

    if not chars:
        raise ValueError(f"AniList had no characters for {series_title}")
    return series_title, f"AniList manga {media['id']}", chars


_ROMAN_RE = re.compile(r"^(?=[MDCLXVI]+$)M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})$")


def _normalize_animeplanet_name(name):
    """Convert all-caps surname tokens like 'Aiyla TRISS' to 'Aiyla Triss', keeping Roman numerals."""
    words = []
    for word in clean(name).split():
        letters = "".join(ch for ch in word if ch.isalpha())
        if len(letters) > 1 and word.isupper() and not _ROMAN_RE.match(word):
            parts = [p[0].upper() + p[1:].lower() if p else p for p in word.split("-")]
            words.append("-".join(parts))
        else:
            words.append(word)
    return " ".join(words)


_FANDOM_TAG_KEYS = (
    "affiliation",
    "occupation",
    "species",
    "gender",
    "hair",
    "hair color",
    "eyes",
    "eye color",
    "aliases",
    "alias",
)
_FANDOM_NATIVE_KEYS = ("hangul", "korean", "japanese", "kanji", "native")


def _clean_wiki_value(raw):
    text = re.sub(r"<ref[^>]*>.*?</ref>", " ", raw, flags=re.I | re.S)
    text = re.sub(r"<ref[^>]*/?>", " ", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"'{2,}", "", text)
    items = []
    for line in text.splitlines():
        item = clean(re.sub(r"^\s*[*•-]+\s*", "", line))
        if item and item.casefold() != "spoiler":
            items.append(item)
    return items


def _parse_fandom_infobox(wikitext):
    """Extract native name and infobox trait tags from a Fandom character page's wikitext."""
    start = wikitext.find("{{")
    if start < 0:
        return "", []
    depth = 0
    end = -1
    i = start
    while i < len(wikitext) - 1:
        two = wikitext[i : i + 2]
        if two == "{{":
            depth += 1
            i += 2
            continue
        if two == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                end = i - 2
                break
            continue
        i += 1
    body = wikitext[start + 2 : end] if end > start else wikitext[start + 2 :]

    fields = {}
    parts = []
    cur = []
    tmpl_depth = link_depth = 0
    in_gallery = False
    j = 0
    while j < len(body):
        if body[j : j + 9].lower() == "<gallery>":
            in_gallery = True
        elif body[j : j + 10].lower() == "</gallery>":
            in_gallery = False
        two = body[j : j + 2]
        if two == "{{":
            tmpl_depth += 1
            cur.append(two)
            j += 2
            continue
        if two == "}}" and tmpl_depth > 0:
            tmpl_depth -= 1
            cur.append(two)
            j += 2
            continue
        if two == "[[":
            link_depth += 1
            cur.append(two)
            j += 2
            continue
        if two == "]]" and link_depth > 0:
            link_depth -= 1
            cur.append(two)
            j += 2
            continue
        if body[j] == "|" and tmpl_depth == 0 and link_depth == 0 and not in_gallery:
            parts.append("".join(cur))
            cur = []
            j += 1
            continue
        cur.append(body[j])
        j += 1
    parts.append("".join(cur))

    for part in parts[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = clean(k).casefold()
        if key:
            fields[key] = v

    native = ""
    for k in _FANDOM_NATIVE_KEYS:
        vals = _clean_wiki_value(fields.get(k, ""))
        if vals:
            native = vals[0]
            break

    tags = []
    seen = set()
    for k in _FANDOM_TAG_KEYS:
        for item in _clean_wiki_value(fields.get(k, "")):
            norm = item.casefold()
            if norm not in seen:
                seen.add(norm)
                tags.append(item)
    return native, tags


def fetch_fandom(query):
    """Fetch characters, infobox tags/aliases, and portraits from a Fandom wiki Category:Characters page via MediaWiki API."""
    parsed = urllib.parse.urlparse(query.strip())
    if not parsed.netloc or "fandom.com" not in parsed.netloc.lower():
        raise ValueError(f"Not a Fandom wiki URL: {query!r}")
    base = f"{parsed.scheme or 'https'}://{parsed.netloc}"
    cat_match = re.search(r"/wiki/(Category:[^?#]+)", parsed.path, re.I)
    category = urllib.parse.unquote(cat_match.group(1)) if cat_match else "Category:Characters"

    pages_by_id = {}
    series_title = ""
    gcmcontinue = ""
    for _ in range(30):
        params = {
            "action": "query",
            "generator": "categorymembers",
            "gcmtitle": category,
            "gcmlimit": "50",
            "gcmnamespace": "0",
            "prop": "pageimages|info|revisions",
            "inprop": "url",
            "piprop": "original|thumbnail",
            "pithumbsize": "600",
            "rvprop": "content",
            "rvslots": "main",
            "format": "json",
        }
        if not series_title:
            params["meta"] = "siteinfo"
            params["siprop"] = "general"
        if gcmcontinue:
            params["gcmcontinue"] = gcmcontinue
        url = f"{base}/api.php?{urllib.parse.urlencode(params)}"
        payload = http_json(url)
        query_data = payload.get("query") or {}
        if not series_title:
            site_name = clean((query_data.get("general") or {}).get("sitename") or "")
            series_title = re.sub(r"\s+Wiki$", "", site_name, flags=re.I) or parsed.netloc.split(".")[0]
        for pid, page in (query_data.get("pages") or {}).items():
            if isinstance(page, dict):
                pages_by_id[pid] = page
        cont = (payload.get("continue") or {}).get("gcmcontinue")
        if not cont or cont == gcmcontinue:
            break
        gcmcontinue = cont

    chars = []
    seen = set()
    for page in sorted(pages_by_id.values(), key=lambda p: clean(p.get("title") or "").casefold()):
        name = clean(page.get("title") or "")
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        img = (page.get("original") or {}).get("source") or (page.get("thumbnail") or {}).get("source") or ""
        wikitext = ""
        revs = page.get("revisions") or []
        if revs and isinstance(revs[0], dict):
            wikitext = ((revs[0].get("slots") or {}).get("main") or {}).get("*") or ""
        native, tags = _parse_fandom_infobox(wikitext)
        chars.append({
            "name": name,
            "native": native,
            "role": "supporting",
            "image_url": img,
            "source": clean(page.get("fullurl") or ""),
            "tags": tags,
        })
    if not chars:
        raise ValueError(f"Fandom had no characters in {category} on {parsed.netloc}")
    return series_title, f"Fandom {parsed.netloc}", chars


class _AnimePlanetCharacterParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.characters = []
        self.title_parts = []
        self.alt_title_parts = []
        self._title_kind = ""
        self._section = ""
        self._row = None
        self._reading_name = False
        self._reading_tags = False
        self._reading_tag = False
        self._tag_parts = []
        self.canonical_url = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "link" and "canonical" in (attrs.get("rel") or "").lower().split():
            self.canonical_url = attrs.get("href") or ""
        elif tag == "h1":
            self._title_kind = "title"
        elif tag == "h2" and "aka" in classes:
            self._title_kind = "alt_title"
        elif tag == "h3" and "sub" in classes:
            self._title_kind = "section"
            self._section = ""
        elif tag == "tr":
            self._row = {"name_parts": [], "image_url": "", "source": "", "tags": []}
        elif tag == "div" and self._row is not None and "tags" in classes:
            self._reading_tags = True
        elif tag == "a" and self._row is not None:
            href = attrs.get("href") or ""
            if self._reading_tags and re.match(r"^/characters/tags/[^/?#]+", href, re.I):
                self._reading_tag = True
                self._tag_parts = []
            elif re.match(r"^/characters/(?!tags/)[^/?#]+", href, re.I):
                self._row["source"] = urllib.parse.urljoin("https://www.anime-planet.com", href)
                self._reading_name = "name" in classes
        elif tag == "img" and self._row is not None:
            src = (attrs.get("src") or "").strip()
            lazy = (attrs.get("data-src") or attrs.get("data-original") or "").strip()
            is_placeholder = not src or src.startswith("data:image/") or bool(re.search(r"(?:^|/)(?:blank|placeholder|loading|spacer)\.", src, re.I))
            image = lazy if (is_placeholder and lazy) else (src or lazy)
            if image and not self._row["image_url"]:
                if re.match(r"^(?:https?:|//|/)", image, re.I):
                    self._row["image_url"] = urllib.parse.urljoin("https://www.anime-planet.com", image)
                else:
                    self._row["image_url"] = image
                self._row["image_alt"] = attrs.get("alt") or ""

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "h3"):
            if tag == "h3":
                section = clean(self._section).casefold()
                self._section = section
            self._title_kind = ""
        elif tag == "a":
            if self._reading_tag and self._row is not None:
                tag_name = clean(" ".join(self._tag_parts))
                if tag_name and tag_name not in self._row["tags"]:
                    self._row["tags"].append(tag_name)
            self._reading_tag = False
            self._reading_name = False
        elif tag == "div" and self._reading_tags:
            self._reading_tags = False
        elif tag == "tr" and self._row is not None:
            name = _normalize_animeplanet_name(" ".join(self._row["name_parts"])) or _normalize_animeplanet_name(self._row.get("image_alt", ""))
            if name:
                section = self._section.casefold()
                role = "main" if section.startswith("main") else "supporting"
                self.characters.append({
                    "name": name,
                    "native": "",
                    "role": role,
                    "image_url": self._row["image_url"],
                    "source": self._row["source"],
                    "tags": self._row["tags"],
                })
            self._row = None

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self._row is not None and self._reading_name:
            self._row["name_parts"].append(data)
        if self._row is not None and self._reading_tag:
            self._tag_parts.append(data)
        if self._title_kind == "title":
            self.title_parts.append(data)
        elif self._title_kind == "alt_title":
            self.alt_title_parts.append(data)
        elif self._title_kind == "section":
            self._section += data


def fetch_animeplanet_html(input_path):
    if not input_path.is_file():
        raise ValueError(f"Save the Anime-Planet characters page HTML to {input_path} first.")
    try:
        page = input_path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise ValueError(f"Could not read Anime-Planet HTML file {input_path}: {error}") from error

    parser = _AnimePlanetCharacterParser()
    parser.feed(page)
    if not parser.characters:
        raise ValueError(f"No Anime-Planet character rows found in {input_path}")

    heading = clean(" ".join(parser.title_parts))
    series_title = re.sub(r"\s*-\s*Characters\s*$", "", heading, flags=re.I)
    if not series_title:
        raise ValueError(f"Could not read manga title from Anime-Planet HTML file {input_path}")

    canonical = urllib.parse.urlparse(parser.canonical_url)
    slug_match = re.search(r"/manga/([^/]+)/characters", canonical.path, re.I)
    slug = slug_match.group(1) if slug_match else input_path.stem

    local_files = {}
    for folder in input_path.parent.iterdir():
        if folder.is_dir() and folder.name.endswith("_files"):
            for entry in folder.iterdir():
                if entry.is_file() and entry.suffix.lower() in IMAGE_EXTS:
                    local_files.setdefault(entry.name.lower(), entry)
    for character in parser.characters:
        img = character.get("image_url") or ""
        if not img:
            continue
        if not re.match(r"^https?://", img, re.I):
            candidate = (input_path.parent / urllib.parse.unquote(img)).resolve()
            if candidate.is_file() and candidate.suffix.lower() in IMAGE_EXTS:
                character["local_source_file"] = str(candidate)
                continue
        basename = os.path.basename(urllib.parse.urlparse(img).path).lower()
        if basename and basename in local_files:
            character["local_source_file"] = str(local_files[basename])

    return series_title, f"Anime-Planet HTML {slug}", parser.characters




def clear_images(folder):
    if not folder.is_dir():
        return
    for p in folder.iterdir():
        if p.is_file() and re.fullmatch(r"char-\d+\.[a-z0-9]+", p.name, re.I):
            p.unlink()


def copy_local_image(source_path, stem, folder):
    src = Path(source_path)
    ext = src.suffix.lower()
    if ext not in IMAGE_EXTS:
        ext = ".jpg"
    name = stem + ext
    (folder / name).write_bytes(src.read_bytes())
    return f"{folder.name}/{name}"


def download_image(url, stem, folder):
    headers = {"User-Agent": "ComicK-Tools-Character-Importer/1.0"}
    if "anime-planet.com" in url.lower():
        headers["Referer"] = "https://www.anime-planet.com/"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        ctype = resp.headers.get_content_type().lower()
        data = resp.read(15 * 1024 * 1024 + 1)
    if not data:
        raise ValueError("portrait download was empty")
    if len(data) > 15 * 1024 * 1024:
        raise ValueError("portrait exceeds the 15 MB download limit")
    ext = CONTENT_TYPES.get(ctype) or os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if ext not in IMAGE_EXTS:
        ext = ".jpg"
    name = stem + ext
    (folder / name).write_bytes(data)
    return f"{folder.name}/{name}"


def _title_values(item):
    values = []
    title = item.get("title")
    if isinstance(title, str):
        values.append(title)
    elif isinstance(title, dict):
        values.extend(str(value) for value in title.values() if isinstance(value, str))
    elif isinstance(title, list):
        values.extend(str(value) for value in title if isinstance(value, str))
    for candidate in item.get("md_titles") or []:
        if isinstance(candidate, dict) and candidate.get("title"):
            values.append(str(candidate["title"]))
    return [clean(value) for value in values if clean(value)]


def _search_results(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("results", "comic", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []


def resolve_comick_title(api, query):
    """Resolve a ComicK slug, link, or title query to its canonical record."""
    raw = (query or "").strip()
    if not raw:
        raise ValueError("Enter a ComicK link, slug, or title.")
    if re.search(r"(?:^|//)(?:www\.)?comick\.dev/anime(?:/|$)", raw, re.I):
        raise ValueError("Anime titles are not supported; use a ComicK manga/comic link.")
    if raw.isdecimal():
        raise ValueError("Use a ComicK link, slug, or title instead of a numeric title ID.")

    slug = slug_from(raw)
    anime_link = bool(re.search(r"(?:^|//)(?:www\.)?comick\.dev/anime/", raw, re.I))
    lookup_error = None
    if not re.search(r"\s", raw):
        try:
            comic = comic_details(api, slug, anime=anime_link)
            return slug, comic
        except ApiError as error:
            missing_record = error.status == 0 and "didn't include comic details" in error.message
            if not error.is_not_found and not missing_record:
                raise
            lookup_error = error

    payload = api.request("GET", f"/v1.0/search/?q={urllib.parse.quote(raw)}&limit=20")
    results = _search_results(payload)
    matching = [
        item for item in results
        if isinstance(item, dict) and title_matches(raw, *_title_values(item), item.get("slug"))
    ]
    if not matching:
        if lookup_error:
            raise ValueError(f"No ComicK title matched {raw!r} (slug lookup: {lookup_error.message})")
        raise ValueError(f"No ComicK title matched {raw!r}")

    exact = [
        item for item in matching
        if _norm_title(raw) in {_norm_title(value) for value in _title_values(item)}
    ]
    for item in exact + [candidate for candidate in matching if candidate not in exact]:
        candidate_slug = clean(item.get("slug") or "")
        if not candidate_slug:
            continue
        try:
            is_anime = str(item.get("media_type") or "").lower() == "anime"
            comic = comic_details(api, candidate_slug, anime=is_anime)
        except ApiError:
            continue
        return candidate_slug, comic
    raise ValueError(f"ComicK search matched {raw!r}, but none of the results included a usable title record.")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", "--slug", "--comick-url", dest="title", default="", help="ComicK manga link, slug, or title query")
    parser.add_argument("--source", choices=("anilist", "fandom", "animeplanet-html"), default="anilist")
    parser.add_argument("--source-query", "--source-url", dest="source_query", default="", help="Optional AniList manga URL or Fandom wiki URL")
    parser.add_argument("--source-file", type=Path, default=DATA_DIR / "source.html", help="Saved Anime-Planet characters page HTML")
    parser.add_argument("--images", dest="images", action="store_true", default=None, help="download portrait images")
    parser.add_argument("--no-images", dest="images", action="store_false", help="keep portrait URLs instead of downloading images")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "characters.txt")
    args = parser.parse_args()
    if args.images is None:
        args.images = args.source != "animeplanet-html"
    return args


def main():
    args = parse_args()

    require_terms()
    query = args.title or input("ComicK link, slug, or title: ").strip()
    if not query:
        err.fail("A ComicK link, slug, or title is required.")
        return 1
    bundle_links = re.findall(r"https?://[^\s]+", query)
    comick_links = [link.rstrip(",;") for link in bundle_links if re.search(r"comick\.dev/", link, re.I)]
    source_links = [
        link.rstrip(",;")
        for link in bundle_links
        if re.search(r"anilist\.(?:co|org)/manga/|fandom\.com/", link, re.I)
    ]
    if comick_links:
        query = comick_links[0]
    if not clean(getattr(args, "source_query", "")) and source_links:
        args.source_query = source_links[0]

    try:
        settings = comick_settings()
        api = connect(settings, user_agent="comick-tools/character-importer")
        slug, comic = resolve_comick_title(api, query)
    except SettingsError as e:
        err.fail("Settings problem", [("Error", str(e))])
        return 1
    except (ApiError, ValueError) as e:
        err.fail("Could not resolve ComicK title", [("Input", query), ("Error", getattr(e, "message", str(e)))])
        return 1

    media_type = "ANIME" if str(comic.get("media_type") or "").lower() == "anime" else "MANGA"
    md_id = str(comic.get("md_id") or comic.get("id") or "")
    main_title = clean(comic.get("title") or slug.replace("-", " "))
    if media_type == "ANIME":
        err.fail(
            "Anime titles are not supported by Character Importer",
            [("Title", main_title), ("Use", "Use a ComicK manga/comic link instead.")],
        )
        return 1
    if not md_id:
        err.fail("ComicK title is missing its md_id", [(main_title, "Cannot safely upload characters without a title id.")])
        return 1

    alt_titles = []
    for title in comic.get("md_titles") or []:
        if isinstance(title, dict) and clean(title.get("title")):
            alt_titles.append(clean(title["title"]))
    queries = list(dict.fromkeys([main_title] + alt_titles))
    links = comic.get("links") or {}
    links = links if isinstance(links, dict) else {}
    anilist_link = str(links.get("anilist") or links.get("anilist_id") or "").strip()
    out.step(f"Resolved ComicK title: {main_title} ({media_type.lower()}, md_id={md_id})")

    source = args.source
    source_query = clean(getattr(args, "source_query", ""))
    source_file = Path(getattr(args, "source_file", DATA_DIR / "source.html"))
    if source == "animeplanet-html":
        order = ["animeplanet_html"]
    elif source == "fandom" or re.search(r"fandom\.com/", source_query, re.I):
        order = ["fandom"]
    else:
        order = ["anilist"]

    series_title = source_tag = ""
    characters = []
    failures = {}
    primary_failures = {}
    for provider in order:
        if provider == "animeplanet_html":
            provider_queries = [str(source_file)]
        elif provider == "fandom":
            provider_queries = [source_query] if source_query else []
        else:
            provider_queries = []
        explicit_provider_query = False
        if provider == "anilist" and source_query:
            if re.search(r"anilist\.(?:co|org)/manga/", source_query, re.I):
                provider_queries.append(source_query)
                explicit_provider_query = True
        if provider == "anilist" and not explicit_provider_query and anilist_link:
            provider_queries.append(anilist_link)
        if provider == "anilist" and not explicit_provider_query:
            provider_queries.extend(queries)
        for provider_query in dict.fromkeys(provider_queries):
            try:
                if provider == "anilist":
                    series_title, source_tag, characters = fetch_anilist(provider_query)
                elif provider == "fandom":
                    series_title, source_tag, characters = fetch_fandom(provider_query)
                else:
                    series_title, source_tag, characters = fetch_animeplanet_html(Path(provider_query))
                if characters:
                    break
                message = f"No characters found for {provider_query!r}"
                failures.setdefault(provider, []).append(message)
                if provider_query == main_title:
                    primary_failures[provider] = message
            except Exception as error:
                message = f"{provider_query}: {error}"
                failures.setdefault(provider, []).append(message)
                if provider_query == main_title:
                    primary_failures[provider] = message
        if characters:
            break

    if not characters:
        summary = []
        for provider in order:
            attempts = failures.get(provider, [])
            if attempts:
                detail = primary_failures.get(provider) or attempts[0]
                alternates = max(0, len(attempts) - 1)
                if alternates:
                    detail += f" ({alternates} additional source queries checked)"
                summary.append((provider, detail))
        err.fail(
            f"Could not fetch characters for {main_title!r}",
            summary or [("Sources", "No configured source returned characters.")],
        )
        return 1

    images_dir = args.output.parent / "images"
    local_images = {}
    image_errors = []
    local_sources = [(i, c.pop("local_source_file", ""), f"char-{i + 1}") for i, c in enumerate(characters)]
    if any(src for _, src, _ in local_sources):
        clear_images(images_dir)
        images_dir.mkdir(parents=True, exist_ok=True)
        for i, src, stem in local_sources:
            if src:
                try:
                    local_images[i] = copy_local_image(src, stem, images_dir)
                except Exception as error:
                    image_errors.append((characters[i]["name"], str(error)))
    if args.images:
        if not local_images:
            clear_images(images_dir)
        jobs = [
            (i, c["image_url"], f"char-{i + 1}")
            for i, c in enumerate(characters)
            if i not in local_images and re.match(r"^https?://", c["image_url"] or "", re.I)
        ]
        if jobs:
            images_dir.mkdir(parents=True, exist_ok=True)
            is_animeplanet = any("anime-planet.com" in url.lower() for _, url, _ in jobs)
            if is_animeplanet:
                for count, (idx, url, stem) in enumerate(jobs, start=1):
                    try:
                        local_images[idx] = download_image(url, stem, images_dir)
                    except urllib.error.HTTPError as error:
                        image_errors.append((characters[idx]["name"], str(error)))
                        if error.code in (403, 429):
                            out.end_progress()
                            out.warn(
                                f"Stopped portrait downloads after HTTP {error.code} from Anime-Planet; "
                                "use Match local portraits in Step 3 from a browser Ctrl+S (Webpage, Complete) save."
                            )
                            break
                    except Exception as error:
                        image_errors.append((characters[idx]["name"], str(error)))
                    out.progress(f"Downloading portraits {count}/{len(jobs)}")
                    if count < len(jobs):
                        time.sleep(0.35)
                else:
                    out.end_progress()
            else:
                with ThreadPoolExecutor(max_workers=8) as pool:
                    futures = {pool.submit(download_image, url, stem, images_dir): i for i, url, stem in jobs}
                    for count, future in enumerate(as_completed(futures), start=1):
                        idx = futures[future]
                        try:
                            local_images[idx] = future.result()
                        except Exception as error:
                            image_errors.append((characters[idx]["name"], str(error)))
                        out.progress(f"Downloading portraits {count}/{len(jobs)}")
                out.end_progress()
        for name, message in image_errors:
            out.warn(f"Could not download portrait for {name}: {message}")

    blocks = [f"Series: {series_title} ({source_tag})", ""]
    for i, c in enumerate(characters):
        c["local_image"] = local_images.get(i, "")
        c["description"] = clean(c.get("description") or "") or c["role"].capitalize() + " character"
        lines = [f"Character {i + 1}: ({c['role']})", f"Name: {c['name']}"]
        lines.append(f"Description: {c['description']}")
        if c["native"]:
            lines.append(f"Other: {c['native']}")
        if c.get("tags"):
            lines.append(f"Tags: {', '.join(c['tags'])}")
        lines.append(f"Portrait: {c['local_image'] or c['image_url']}")
        if c["source"]:
            lines.append(f"Source: {c['source']}")
        blocks.append("\n".join(lines))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")
    json_path = args.output.with_suffix(".json")
    json_payload = {
        "series": series_title,
        "comic_title": main_title,
        "media_type": media_type.lower(),
        "slug": slug,
        "md_id": md_id,
        "source": source_tag,
        "characters": characters,
    }
    json_path.write_text(json.dumps(json_payload, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")

    out.step(f"Fetched {plural(len(characters), 'character')} for {series_title} ({source_tag})")
    if args.images or local_images:
        out.step(f"Saved {plural(len(local_images), 'portrait')} to {images_dir}")
    else:
        out.step("Kept remote portrait URLs; no image files were downloaded.")
    out.say(f"  Saved {args.output} and {json_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
