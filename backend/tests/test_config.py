import pytest
from pydantic import ValidationError
from app.core.config import Settings

def test_valid_configuration():
    assert Settings(_env_file=None).api_prefix == "/api"

def test_local_configuration_has_project_sqlite_default():
    settings = Settings(_env_file=None)
    assert settings.catalogdesk_sqlite_path == "data/database/catalogdesk.sqlite3"

def test_invalid_log_level_fails():
    with pytest.raises(ValidationError): Settings(_env_file=None, log_level="LOUD")

def test_database_path_and_cors_are_validated(tmp_path):
    with pytest.raises(ValidationError): Settings(_env_file=None, catalogdesk_sqlite_path="")
    with pytest.raises(ValidationError): Settings(_env_file=None, cors_origins=["https://example.net"])
    with pytest.raises(ValidationError): Settings(_env_file=None, catalogdesk_sqlite_path=str(tmp_path / "outside.sqlite3"))
    with pytest.raises(ValidationError): Settings(_env_file=None, catalogdesk_data_dir="..")

def test_comick_configuration_requires_the_exact_loopback_callback():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, comick_redirect_uri="http://127.0.0.1:8000/callback")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, comick_client_id="id", comick_client_type="confidential")
