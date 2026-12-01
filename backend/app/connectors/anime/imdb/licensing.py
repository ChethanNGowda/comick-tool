from dataclasses import asdict, dataclass

from app.core.config import Settings

IMDB_ATTRIBUTION = "Information courtesy of\nIMDb\n(https://www.imdb.com).\nUsed with permission."
IMDB_NONCOMMERCIAL_TERMS_URL = "https://help.imdb.com/article/imdb/general-information/can-i-use-imdb-data-in-my-software/G5JTRESSHJBBHTGX"
IMDB_DATASET_URL = "https://data.imdb.com/non-commercial-datasets/"
IMDB_GRAPHQL_DOCS_URL = "https://data.imdb.com/documentation/api-documentation/"


@dataclass(frozen=True)
class IMDBConnectorStatus:
    provider: str
    status: str
    bulk_enabled: bool
    graphql_enabled: bool
    authentication_required: bool
    authentication_details: str
    attribution: str
    reason: str | None
    capabilities: tuple[str, ...]
    last_successful_request: str | None = None
    last_failed_request: str | None = None
    pagination_status: str = "not_applicable"
    returned_record_count: int = 0
    coverage_status: str = "not_checked"
    rate_limit_policy: str = "Follow the limits and billing terms for the subscribed AWS Data Exchange product; no IMDb request rate is assumed here."

    def to_dict(self) -> dict:
        value = asdict(self)
        value["capabilities"] = list(self.capabilities)
        return value


def bulk_mode_ready(settings: Settings) -> tuple[bool, str | None]:
    if not settings.imdb_bulk_enabled:
        return False, "IMDb bulk import is disabled by configuration."
    if not settings.imdb_bulk_individual_personal_use_confirmed:
        return False, "Individual personal-use terms have not been confirmed."
    if not settings.imdb_catalog_private or not settings.imdb_catalog_single_owner:
        return False, "IMDb bulk data is restricted to an individual private, single-owner catalog."
    return True, None


def graphql_mode_ready(settings: Settings) -> tuple[bool, str | None]:
    if not settings.imdb_graphql_enabled:
        return False, "IMDb GraphQL is disabled by configuration."
    if not settings.imdb_graphql_license_confirmed:
        return False, "An authorised AWS Data Exchange subscription licence has not been confirmed."
    missing = [
        name
        for name, value in (
            ("IMDB_API_KEY", settings.imdb_api_key),
            ("IMDB_DATA_SET_ID", settings.imdb_data_set_id),
            ("IMDB_REVISION_ID", settings.imdb_revision_id),
            ("IMDB_ASSET_ID", settings.imdb_asset_id),
        )
        if not value
    ]
    if missing:
        return False, "Missing authorised subscription configuration: " + ", ".join(missing)
    return True, None


def get_imdb_status(settings: Settings) -> IMDBConnectorStatus:
    bulk_ready, bulk_reason = bulk_mode_ready(settings)
    graphql_ready, graphql_reason = graphql_mode_ready(settings)
    active = bulk_ready or graphql_ready
    reasons = [reason for ready, reason in ((bulk_ready, bulk_reason), (graphql_ready, graphql_reason)) if not ready]
    return IMDBConnectorStatus(
        provider="IMDb",
        status="enabled" if active else "disabled",
        bulk_enabled=bulk_ready,
        graphql_enabled=graphql_ready,
        authentication_required=graphql_ready,
        authentication_details="Bulk TSV: none. GraphQL: authorised AWS Data Exchange subscription, AWS SDK credentials for that account, and an IMDb API key.",
        attribution=IMDB_ATTRIBUTION,
        reason=" ".join(reasons) if reasons and not active else None,
        capabilities=("bulk_tsv_import", "episode_metadata", "title_search", "reconciliation") if active else (),
    )
