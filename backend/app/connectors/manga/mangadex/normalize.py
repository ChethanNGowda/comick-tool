"""Normalize MangaDex API records without discarding the raw source payload."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.schemas.catalog import SeriesCreate


def _localized(values: Any, preferred: tuple[str, ...]) -> tuple[str | None, str | None]:
    if not isinstance(values, dict):
        return None, None
    for language in preferred:
        value = values.get(language)
        if isinstance(value, str) and value.strip():
            return value.strip(), language
    for language, value in values.items():
        if isinstance(value, str) and value.strip():
            return value.strip(), str(language)
    return None, None


def normalize_manga(record: dict[str, Any], content_kind: str = "manga") -> tuple[dict[str, Any], dict[str, Any]]:
    attributes = record.get("attributes")
    if not isinstance(attributes, dict):
        raise ValueError("MangaDex title has no attributes")
    record_id = record.get("id")
    if not isinstance(record_id, str) or not record_id:
        raise ValueError("MangaDex title has no stable UUID")

    language = attributes.get("originalLanguage")
    preferred = tuple(dict.fromkeys(("en", "ja-ro", language, "ja")))
    title_map = attributes.get("title") or {}
    display_title, _ = _localized(title_map, preferred)
    if not display_title:
        raise ValueError("MangaDex title has no usable title")
    original_title = title_map.get(language) if isinstance(language, str) else None
    if not isinstance(original_title, str) or not original_title.strip():
        romanized = title_map.get(f"{language}-ro") if isinstance(language, str) else None
        original_title = romanized if isinstance(romanized, str) and romanized.strip() else None
    english_title, _ = _localized(title_map, ("en",))

    aliases: list[dict[str, str | None]] = []
    seen = {display_title.casefold()}
    for group in [title_map, *(attributes.get("altTitles") or [])]:
        if not isinstance(group, dict):
            continue
        for alias_language, alias_title in group.items():
            if not isinstance(alias_title, str) or not alias_title.strip() or alias_title.casefold() in seen:
                continue
            seen.add(alias_title.casefold())
            aliases.append({"title": alias_title.strip(), "language": str(alias_language), "kind": "alternate"})

    descriptions = attributes.get("description") or {}
    description, _ = _localized(descriptions, preferred)
    genres: list[str] = []
    for tag in attributes.get("tags") or []:
        if not isinstance(tag, dict) or not isinstance(tag.get("attributes"), dict):
            continue
        tag_attributes = tag["attributes"]
        if tag_attributes.get("group") != "genre":
            continue
        value, _ = _localized(tag_attributes.get("name"), ("en",))
        if value and value not in genres:
            genres.append(value)

    author: list[str] = []
    artist: list[str] = []
    for relation in record.get("relationships") or []:
        if not isinstance(relation, dict) or not isinstance(relation.get("attributes"), dict):
            continue
        name = relation["attributes"].get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        if relation.get("type") == "author" and name not in author:
            author.append(name)
        elif relation.get("type") == "artist" and name not in artist:
            artist.append(name)

    year = attributes.get("year")
    year = year if isinstance(year, int) and 0 <= year <= 3000 else None
    values = SeriesCreate.model_validate({
        "title": display_title,
        "original_title": original_title,
        "english_title": english_title,
        "aliases": aliases,
        "original_language": language if isinstance(language, str) else None,
        "content_kind": content_kind,
        "genres": genres,
        "description": description,
        "author": author,
        "artist": artist,
        "release_year": year,
        "status": attributes.get("status") if isinstance(attributes.get("status"), str) else None,
        "external_ids": [{"provider": "mangadex", "external_id": record_id}],
        "source_links": [f"https://mangadex.org/title/{record_id}"],
        "provenance": {"provider": "MangaDex", "provider_id": record_id,
                       "observed_at": datetime.now(UTC).isoformat()},
    }).model_dump(mode="json")
    raw = {"manga": record, "cover_art_metadata": next((rel.get("attributes") for rel in record.get("relationships", [])
          if isinstance(rel, dict) and rel.get("type") == "cover_art" and isinstance(rel.get("attributes"), dict)), None)}
    return values, raw


def normalize_chapter(record: dict[str, Any]) -> dict[str, Any]:
    attributes = record.get("attributes")
    chapter_id = record.get("id")
    if not isinstance(attributes, dict) or not isinstance(chapter_id, str):
        raise ValueError("MangaDex returned an invalid chapter record")
    raw_number = attributes.get("chapter")
    number = str(raw_number).strip() if raw_number is not None else f"un-numbered:{chapter_id}"
    raw_volume = attributes.get("volume")
    volume = str(raw_volume).strip() if raw_volume is not None else None
    raw_pages = attributes.get("pages")
    page_count = raw_pages if isinstance(raw_pages, int) and raw_pages >= 0 else None
    published = attributes.get("publishAt")
    publication_date = None
    if isinstance(published, str):
        try:
            publication_date = datetime.fromisoformat(published.replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            pass
    group = next((item for item in record.get("relationships", [])
                  if isinstance(item, dict) and item.get("type") == "scanlation_group"), None)
    group_name = group.get("attributes", {}).get("name") if isinstance(group, dict) else None
    title = attributes.get("title") if isinstance(attributes.get("title"), str) else None
    return {
        "provider_record_id": chapter_id,
        "number": number,
        "volume": volume,
        "title": title,
        "language": attributes.get("translatedLanguage") if isinstance(attributes.get("translatedLanguage"), str) else None,
        "page_count": page_count,
        "publication_date": publication_date,
        "chapter_type": "un-numbered" if raw_number is None else "regular",
        "scanlation_group": group_name if isinstance(group_name, str) else None,
        "source_url": f"https://mangadex.org/chapter/{chapter_id}",
        "source_record": record,
    }
