from app.database.sqlite import SQLiteDatabase
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import router
from app.core.config import Settings
from app.core.security import LocalRequestSecurityMiddleware, SecurityHeadersMiddleware
from app.database.catalog import ensure_catalog_indexes


class LocalDatabase:
    def __init__(self, folder):
        self.database = SQLiteDatabase(":memory:")
        self.database.connect()
        ensure_catalog_indexes(self.database)


def make_client(folder):
    app = FastAPI()
    app.state.database = LocalDatabase(folder).database
    app.state.settings = Settings(_env_file=None, app_env="test", catalogdesk_data_dir=str(folder))
    app.include_router(router, prefix="/api")
    app.add_middleware(LocalRequestSecurityMiddleware, api_prefix="/api")
    app.add_middleware(SecurityHeadersMiddleware)
    client = TestClient(app)
    return client


def test_upload_metadata_and_file_are_persisted_and_served(tmp_path):
    client = make_client(tmp_path)
    token = client.get("/api/security/csrf").json()["csrf_token"]
    content = b"\x89PNG\r\n\x1a\n" + b"png-body"
    response = client.post("/api/media/assets", data={"category": "screenshots", "source": "local capture"},
                           files={"file": ("screen.png", content, "image/png")},
                           headers={"X-CSRF-Token": token})
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["size_bytes"] == len(content)
    assert row["sha256"]
    assert (tmp_path / row["relative_path"]).read_bytes() == content
    listed = client.get("/api/media/assets?category=screenshots").json()
    assert listed["total"] == 1
    served = client.get(listed["items"][0]["url"])
    assert served.content == content


def test_media_rejects_unknown_categories_and_mismatched_image_contents(tmp_path):
    client = make_client(tmp_path)
    token = client.get("/api/security/csrf").json()["csrf_token"]
    wrong_category = client.post("/api/media/assets", data={"category": "../outside"},
                                 files={"file": ("x.png", b"not png", "image/png")},
                                 headers={"X-CSRF-Token": token})
    assert wrong_category.status_code == 422
    wrong_content = client.post("/api/media/assets", data={"category": "covers"},
                                files={"file": ("x.png", b"not png", "image/png")},
                                headers={"X-CSRF-Token": token})
    assert wrong_content.status_code == 415
    assert client.get("/api/media/assets/not-found/content").status_code == 404
