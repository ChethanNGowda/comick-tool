"""Static provider factory allow-list. Tool JSON cannot load arbitrary modules or URLs."""

from app.connectors.comick.client import CONNECTION_ID, ComicKClient
from app.providers.comick import ComicKProviderAdapter
from app.providers.mangadex import MangaDexProviderAdapter


def provider_adapter(provider_id: str, settings, database):
    if provider_id == "mangadex":
        return MangaDexProviderAdapter()
    if provider_id != "comick":
        raise KeyError(f"Provider adapter is not registered: {provider_id}")
    connection = database["comick_connections"].find_one({"_id": CONNECTION_ID}) or {}
    scopes = set(connection.get("granted_scopes", []))
    return ComicKProviderAdapter(ComicKClient(settings, database), scopes)
