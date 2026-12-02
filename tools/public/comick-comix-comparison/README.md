# ComicK ↔ Comix Comparison

This read-only tool compares all chapters returned by the repository's existing ComicK API client with Comix chapter rows imported into a local JSON file. It creates `data/comparison.json` and `data/comparison.csv`; it never edits either platform.

## Comix source limitation

No supported, authorized Comix chapter-list API was verified. The tool therefore does not make direct Comix API requests or replay browser request tokens. Its importer accepts chapter rows copied from Comix's normal title page and converts them into the local JSON format.

In the UI, enter the Comix title URL or slug, copy its chapter rows, and paste them into **Import Comix chapters**. The importer accepts displayed rows such as `Ch.54 EZManga · 8 · 17h ago`, pipe-separated rows in the form `number | title | language | group | release date | chapter URL`, or JSON with a top-level `chapters` array. Displayed rows only supply chapter numbers and scanlation groups; use the pipe-separated form or chapter JSON to include other known fields. A thread/title JSON response without chapter records cannot be compared. Append each pagination page's rows to the text box before marking the source complete. Otherwise leave **I copied every Comix chapter page** unchecked. Imported data is written to `data/comix-imported.json`; any existing `data/comix.json` is preserved.

The equivalent local file shape is:

```json
{
  "source": "comix",
  "title": { "id": "", "name": "Title", "url": "", "alternate_titles": [], "authors": [] },
  "complete": false,
  "chapters": [
    { "id": "source-id", "number": "1.5", "title": "Side story", "language": "en", "group": "", "release_date": "2025-01-01", "url": "", "volume": "1", "page_count": null }
  ]
}
```

Set `complete` to `true` only when the supplied Comix data covers the full title. Otherwise, one-sided entries are labeled `incomplete_source`, never missing. Original numbering, titles, IDs, language, group, dates, links, volume, and page counts are retained. Optional `page_manifest` values should contain only page numbers; set `page_manifest_complete` only when the list is a full manifest. The tool stores page numbers, not page URLs or image data.

The results view defaults to **Comix scan groups missing on ComicK**. This filter compares exact normalized chapter numbers and scan-group names; if ComicK has a same-number record with an unknown group, that Comix row is not claimed to be missing. The visible CSV export contains only the currently filtered rows and includes source IDs, groups, and URLs. JSON export includes the full report and a `missing_scans_on_comick` list. All comparison actions remain read-only.

## Run

Search for a title by name in the UI and select the correct ComicK result; this fills the ComicK slug used by **Compare chapters**. The Comix search link opens Comix's own browse results in a new tab. Copy the chapter rows for the selected Comix title into the importer; it saves normalized rows to `data/comix-imported.json`. The tool uses the shared ComicK client, including paginated chapter retrieval, rate-limit handling, and bounded retries for transient GET failures. It scores the selected title names and available alternative titles/authors as guidance, but always requires manual title confirmation. Exact chapter-number/language matches are separated from possible numbering mismatches and lower-confidence review suggestions. Results include title/date/group/language/page-count differences, duplicate entries, scan checks only when the source provides enough data, and source coverage warnings.

The Comix search link uses Comix's public browse UI. Chapter retrieval is a copy/import step because no authorized documented Comix data API was found. Re-import the rows to refresh Comix data; its retrieval timestamp is not inferred. No chapters are uploaded, changed, deleted, or synchronized.
