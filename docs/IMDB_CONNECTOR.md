# IMDb connector

## Current terms and permitted modes

Checked against IMDb's current published materials on 1 December 2026:

- [IMDb non-commercial datasets](https://data.imdb.com/non-commercial-datasets/) describes daily UTF-8, gzipped TSV files and the supported schema.
- [IMDb's software use guidance](https://help.imdb.com/article/imdb/general-information/can-i-use-imdb-data-in-my-software/G5JTRESSHJBBHTGX) limits dataset use to personal, non-commercial use, prohibits turning data into a database except for individual personal use, and requires the attribution below.
- [IMDb Graph API documentation](https://data.imdb.com/documentation/api-documentation/) and the [AWS Marketplace listing](https://aws.amazon.com/marketplace/pp/prodview-wdqq4hg3bcbws) describe the official GraphQL API through AWS Data Exchange. Its access and use depend on an authorised subscription and that subscription's licence and pricing.

Required attribution (displayed verbatim by the source monitor):

```text
Information courtesy of
IMDb
(https://www.imdb.com).
Used with permission.
```

The bulk connector is disabled by default. Enable it only for the individual owner's private, single-owner, non-commercial personal catalog and after confirming the terms. Do not expose imported records over a public or multi-user service, redistribute the source files or records, or use the bulk mode outside that exception. The Compose ports are bound to loopback. The GraphQL API is separately disabled until the owner confirms an authorised subscription licence and supplies subscription identifiers and an IMDb API key. AWS credentials come from boto3's AWS credential provider chain; AWS account keys are not application settings.

If the intended use does not meet these conditions, leave the respective connector disabled. No IMDb page scraping, undocumented endpoint, third-party IMDb API, or provider write operation is implemented. Local image uploads are a separate owner-file feature and are not presented as IMDb-provided imagery.

## Bulk import

Download only the six files listed on IMDb's official dataset page or use the official file links under `https://datasets.imdbws.com/`. Put files in the configured `IMDB_DATASET_DIR` (default `data/imdb/`). The parser streams each gzip TSV row-by-row and uses a temporary disk-backed SQLite staging database to join rows without loading the full files into RAM. `title.ratings.tsv.gz` is processed only when `IMDB_INCLUDE_RATINGS=true`; crew and principal identifiers are included when their files are present. Monitoring records field-level coverage for those optional metadata files. Episode completeness requires the basics, episode and aliases files to parse fully with no unjoined episode rows.

Set these local `.env` values only after confirming the permitted individual use:

```dotenv
IMDB_BULK_ENABLED=true
IMDB_BULK_INDIVIDUAL_PERSONAL_USE_CONFIRMED=true
IMDB_CATALOG_PRIVATE=true
IMDB_CATALOG_SINGLE_OWNER=true
```

Then run from `backend/` with the pinned dependencies installed:

```powershell
python -m scripts.import_imdb_bulk
```

Alternatively, after the Windows app is running, queue the same local import from the Imports page. The SQLite-backed local worker repeats the licensing check and reports job/source errors without treating them as missing episodes.

Imported values go to the private `imdb_source_records` observation collection, separate from CatalogDesk's canonical episode records. Observations are timestamped and immutable by import time; each imported field includes its specific source file, IMDb identifier, and observation timestamp. Re-importing preserves earlier observations. Bulk imports emit TV series/miniseries and episode observations. Anime eligibility requires an existing AniList, MAL, or AniDB verification. IMDb animation genre alone never classifies a record as anime.

## GraphQL API

Subscribe to an IMDb API product in AWS Data Exchange, read that product's licence and pricing, and obtain its dataset, revision, asset IDs and IMDb API key using IMDb's documented process. Set `IMDB_GRAPHQL_ENABLED=true` and `IMDB_GRAPHQL_LICENSE_CONFIRMED=true` with the four subscription values. Configure AWS credentials through the standard AWS SDK provider chain for the subscribed account. In Compose, supply temporary session credentials through the shell environment when needed; they are passed only to the loopback-bound API container and are not stored in project files. The client uses the official AWS Data Exchange `SendApiAsset` operation with `POST /v1`, region `us-east-1`, the official GraphQL API key header, and IMDb's documented `title(id: ...)` field selection. Schema queries beyond IMDb's public examples must be confirmed from the subscribed product schema before being added.

## Search, provenance, and reconciliation

- `GET /api/sources` and `GET /api/sources/imdb` report enabled modes, import coverage, counts, last success/failure and the required attribution.
- `GET /api/search?source=imdb&q=...` searches local imported observations; when GraphQL is licensed it also resolves exact IMDb IDs. A source that is disabled or fails is reported under `sources_not_checked` or `errors`, never as evidence of missing content.
- `app/connectors/anime/imdb/reconciliation.py` matches only catalog entries already verified as anime by AniList, MAL or AniDB. It detects title/runtime/season differences, alternate titles, duplicates, and missing records only after successful complete checks. It returns source-backed review proposals and does not update manual data.
- `GET /api/reconciliation/imdb/{tconst}/preview` and the linked reconciliation page compare a selected IMDb episode observation against persistent catalog episodes, their parent series, external IDs and verified anime-provider IDs. The preview remains read-only: it returns missing-title/runtime/numbering/conflict proposals and never overwrites manual metadata. Incomplete or failed bulk coverage is reported as incomplete rather than evidence that an episode is missing.

## Verification status

Fixture tests cover streaming gzip TSV parsing, all six schemas, duplicate source rows, episode-parent joining, titles, runtime, ratings, crew/principals, aliases, IMDb IDs, conservative anime matching, duplicate and missing-record handling, conflicts, provenance, licence disablement, read-only reconciliation previews, and mocked AWS Data Exchange requests. No real IMDb dataset was downloaded and no live GraphQL request was made; no AWS subscription credentials were provided.
