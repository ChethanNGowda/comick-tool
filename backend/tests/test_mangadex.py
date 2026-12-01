from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.connectors.manga.mangadex.client as client_module
from app.api.routes import router
from app.connectors.manga.mangadex.client import MangaDexAPIError, MangaDexClient
from app.connectors.manga.mangadex.normalize import normalize_chapter, normalize_manga
from app.core.config import Settings
from app.database.catalog import ensure_catalog_indexes, create_record
from app.database.sqlite import SQLiteDatabase

MANGA_ID = "a1c7c817-4e59-43b7-9365-09675a149a6f"


def manga_record():
    return {
        "id": MANGA_ID,
        "type": "manga",
        "attributes": {
            "title": {"en": "English Title", "ja-ro": "Original Romanized"},
            "altTitles": [{"ja": "日本語題"}, {"fr": "Titre français"}],
            "description": {"en": "A source description."},
            "originalLanguage": "ja", "year": 2020, "status": "ongoing",
            "tags": [{"attributes": {"group": "genre", "name": {"en": "Action"}}}],
        },
        "relationships": [
            {"id": "author-id", "type": "author", "attributes": {"name": "Author"}},
            {"id": "artist-id", "type": "artist", "attributes": {"name": "Artist"}},
            {"id": "cover-id", "type": "cover_art", "attributes": {"fileName": "cover.jpg"}},
        ],
    }


def chapter_record(chapter_id, number, title, *, language="en", pages=20, volume="1"):
    return {
        "id": chapter_id, "type": "chapter", "attributes": {
            "chapter": number, "volume": volume, "title": title,
            "translatedLanguage": language, "pages": pages,
            "publishAt": "2024-04-02T12:00:00+00:00",
        },
        "relationships": [{"id": "group-id", "type": "scanlation_group", "attributes": {"name": "Group"}}],
    }


class FakeMangaDex:
    def __init__(self, *, error=None):
        self.error = error

    def search_titles(self, query, media_type="manga", limit=20):
        if self.error:
            raise self.error
        return [manga_record()]

    def title(self, manga_id):
        if self.error:
            raise self.error
        return manga_record()

    def chapters(self, manga_id, language="en"):
        if self.error:
            raise self.error
        rows = [chapter_record("ch-1", "0", "Beginning"),
                chapter_record("ch-1-alt", "0", "Prologue"),
                chapter_record("ch-2", "1.5", None),
                chapter_record("ch-special", None, "Bonus", volume=None)]
        for row in rows:
            row["attributes"]["translatedLanguage"] = language
        return {"items": rows, "total": 4, "returned": 4, "pages": 1, "complete": True,
                "language": language, "pagination_status": "complete", "coverage_status": "complete",
                "filters": {"translated_language": language}}


def make_api():
    db = SQLiteDatabase(":memory:")
    db.connect()
    ensure_catalog_indexes(db)
    app = FastAPI()
    app.state.database = db
    app.state.settings = Settings()
    app.include_router(router, prefix="/api")
    return TestClient(app), db


def test_mangadex_manga_normalization_preserves_title_variants_and_provenance():
    values, raw = normalize_manga(manga_record(), "manga")
    assert values["title"] == "English Title"
    assert values["original_title"] == "Original Romanized"
    assert values["english_title"] == "English Title"
    assert {alias["title"] for alias in values["aliases"]} >= {"日本語題", "Titre français", "Original Romanized"}
    assert values["author"] == ["Author"]
    assert values["artist"] == ["Artist"]
    assert values["genres"] == ["Action"]
    assert values["external_ids"] == [{"provider": "mangadex", "external_id": MANGA_ID}]
    assert raw["cover_art_metadata"]["fileName"] == "cover.jpg"


def test_mangadex_chapter_normalization_keeps_decimal_special_and_group_metadata():
    regular = normalize_chapter(chapter_record("ch-decimal", "1.5", "Interlude"))
    special = normalize_chapter(chapter_record("ch-special", None, "Bonus"))
    assert regular["number"] == "1.5"
    assert regular["scanlation_group"] == "Group"
    assert regular["page_count"] == 20
    assert regular["publication_date"] == "2024-04-02"
    assert special["number"] == "un-numbered:ch-special"
    assert special["chapter_type"] == "un-numbered"


def test_mangadex_chapter_pagination_marks_a_capped_response_incomplete(monkeypatch):
    monkeypatch.setattr(client_module, "MAX_FEED_PAGE_SIZE", 2)
    monkeypatch.setattr(client_module, "MAX_FEED_ITEMS", 3)
    calls = []
    client = MangaDexClient(pace=False)

    def page(path, params):
        calls.append(dict(params))
        offset = int(dict(params)["offset"])
        rows = [chapter_record(f"id-{offset + i}", str(offset + i), f"Title {offset + i}")
                for i in range(min(2, 4 - offset))]
        return {"result": "ok", "total": 4, "data": rows}

    monkeypatch.setattr(client, "_get", page)
    result = client.chapters(MANGA_ID, "en")
    assert [call["offset"] for call in calls] == [0, 2]
    assert result["returned"] == 3
    assert result["total"] == 4
    assert result["complete"] is False
    assert result["pagination_status"] == "incomplete"


def test_mangadex_live_client_shapes_and_bounds_search(monkeypatch):
    seen = {}

    class Response:
        status_code = 200
        headers = {}

        @staticmethod
        def json():
            return {"result": "ok", "total": 1, "data": [manga_record()]}

    class Client:
        def __init__(self, **kwargs):
            seen["client"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def get(self, url, **kwargs):
            seen["url"] = url
            seen["request"] = kwargs
            return Response()

    monkeypatch.setattr(client_module.httpx, "Client", Client)
    rows = MangaDexClient(pace=False).search_titles("Test Manga", 50)
    assert rows[0]["id"] == MANGA_ID
    assert seen["url"].startswith("https://api.mangadex.org/manga")
    assert seen["client"]["trust_env"] is False
    assert seen["client"]["follow_redirects"] is False
    assert seen["request"]["headers"]["User-Agent"].startswith("CatalogDesk/")
    assert "Cookie" not in seen["request"]["headers"]
    assert ("limit", 20) in seen["request"]["params"]


def test_mangadex_search_import_and_chapter_import_are_catalog_backed(monkeypatch):
    api, db = make_api()
    import app.providers.registry as registry
    monkeypatch.setattr(registry, "provider_adapter", lambda *_args: FakeMangaDex())

    search = api.get("/api/search", params={"q": "English Title", "source": "mangadex", "media_type": "manga"})
    assert search.status_code == 200
    result = search.json()["results"][0]
    assert search.json()["sources_checked"] == ["mangadex"]
    assert result["provider_record_id"] == MANGA_ID
    assert result["author"] == ["Author"]
    assert db.source_status.find_one({"source_id": "mangadex", "mode": "title_search"})["status"] == "success"

    imported = api.post(f"/api/discovery/mangadex/{MANGA_ID}/import", json={"content_kind": "manga"})
    assert imported.status_code == 201, imported.text
    series_id = imported.json()["item"]["id"]
    assert imported.json()["imported"] is True
    assert db.external_ids.find_one({"provider": "mangadex", "external_id": MANGA_ID, "record_type": "series"})
    assert db.metadata_sources.find_one({"provider": "mangadex", "record_id": series_id})

    preview = api.get(f"/api/discovery/mangadex/{MANGA_ID}/chapters", params={"language": "en"})
    assert preview.status_code == 200
    assert preview.json()["complete"] is True
    assert preview.json()["items"][0]["scanlation_group"] == "Group"
    assert api.post(f"/api/discovery/mangadex/{MANGA_ID}/chapters/import", json={"language": "en"}).status_code == 200
    assert db.chapters.count_documents({"series_id": series_id}) == 3
    assert db.external_ids.count_documents({"provider": "mangadex", "record_type": "chapters"}) == 4
    assert db.metadata_sources.count_documents({"provider": "mangadex", "record_type": "chapters"}) == 4
    first = db.chapters.find_one({"series_id": series_id, "number": "0", "language": "en"})
    assert first["title"] == "Beginning"
    assert db.aliases.find_one({"record_id": first["_id"], "title": "Prologue"})

    again = api.post(f"/api/discovery/mangadex/{MANGA_ID}/import", json={"content_kind": "manga"})
    assert again.status_code == 201
    assert again.json()["imported"] is False
    reimport = api.post(f"/api/discovery/mangadex/{MANGA_ID}/chapters/import", json={"language": "en"})
    assert reimport.status_code == 200
    assert db.chapters.count_documents({"series_id": series_id}) == 3


def test_mangadex_import_does_not_overwrite_verified_chapter_and_failed_checks_do_not_write(monkeypatch):
    api, db = make_api()
    import app.providers.registry as registry
    provider = FakeMangaDex()
    monkeypatch.setattr(registry, "provider_adapter", lambda *_args: provider)
    imported = api.post(f"/api/discovery/mangadex/{MANGA_ID}/import", json={"content_kind": "manga"}).json()
    series_id = imported["item"]["id"]
    manual = create_record(db, "chapters", {"series_id": series_id, "number": "0", "language": "en",
        "title": "Owner verified", "verified_fields": ["title"], "external_ids": [], "provenance": {"source": "manual"}})
    result = api.post(f"/api/discovery/mangadex/{MANGA_ID}/chapters/import", json={"language": "en"})
    assert result.status_code == 200
    saved = db.chapters.find_one({"_id": manual["id"]})
    assert saved["title"] == "Owner verified"
    assert "title" in saved["verified_fields"]

    prior = db.chapters.count_documents({"series_id": series_id})
    provider.error = MangaDexAPIError(503, "MangaDex metadata request failed.")
    failed = api.post(f"/api/discovery/mangadex/{MANGA_ID}/chapters/import", json={"language": "en"})
    assert failed.status_code == 502
    assert db.chapters.count_documents({"series_id": series_id}) == prior
    assert db.source_status.find_one({"source_id": "mangadex", "mode": "chapter_import"})["status"] == "failed"


def test_mangadex_import_requires_linked_title_and_valid_identifiers(monkeypatch):
    api, db = make_api()
    assert api.post(f"/api/discovery/mangadex/{MANGA_ID}/chapters/import", json={"language": "en"}).status_code == 404
    bad = api.get("/api/discovery/mangadex/not-a-uuid/chapters")
    assert bad.status_code == 422
    assert db.chapters.count_documents({}) == 0
