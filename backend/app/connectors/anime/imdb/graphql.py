"""IMDb's documented GraphQL API delivered through AWS Data Exchange."""

from __future__ import annotations

import json
from typing import Any

import boto3

from app.connectors.anime.imdb.licensing import graphql_mode_ready
from app.core.config import Settings

def title_by_id_query(tconst: str) -> str:
    validate_tconst(tconst)
    # This field selection follows IMDb's published Graph API example verbatim.
    return f'{{ title(id: "{tconst}") {{ titleText {{ text }} ratingsSummary {{ aggregateRating voteCount }} }} }}'


class IMDbGraphQLConnector:
    """Authenticated client; AWS credentials come from boto3's standard provider chain."""

    def __init__(self, settings: Settings, client: Any | None = None):
        ready, reason = graphql_mode_ready(settings)
        if not ready:
            raise PermissionError(reason or "IMDb GraphQL connector is not authorised")
        self.settings = settings
        if client is None:
            session = boto3.Session()
            if session.get_credentials() is None:
                raise PermissionError("AWS credentials for the subscribed account are unavailable via the AWS credential provider chain")
            client = session.client("dataexchange", region_name="us-east-1")
        self.client = client

    def execute(self, query: str, variables: dict | None = None) -> dict:
        if not query.strip():
            raise ValueError("GraphQL query cannot be empty")
        body = json.dumps({"query": query, "variables": variables or {}})
        result = self.client.send_api_asset(
            AssetId=self.settings.imdb_asset_id,
            Body=body,
            DataSetId=self.settings.imdb_data_set_id,
            Method="POST",
            Path="/v1",
            RequestHeaders={"x-api-key": self.settings.imdb_api_key, "Content-Type": "application/json"},
            RevisionId=self.settings.imdb_revision_id,
        )
        raw = result.get("Body", b"")
        payload = json.loads(raw.read() if hasattr(raw, "read") else raw)
        if payload.get("errors"):
            raise RuntimeError("IMDb GraphQL returned errors: " + json.dumps(payload["errors"]))
        return payload

    def get_title_by_id(self, tconst: str) -> dict | None:
        payload = self.execute(title_by_id_query(tconst))
        return (payload.get("data") or {}).get("title")


def validate_tconst(value: str) -> str:
    import re

    if not re.fullmatch(r"tt\d+", value):
        raise ValueError("IMDb title IDs must have the form tt followed by digits")
    return value
