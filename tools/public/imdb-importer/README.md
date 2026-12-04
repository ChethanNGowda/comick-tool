# IMDb Metadata Importer

This importer accepts a user-supplied IMDb series `pageProps` JSON response. It does not connect to or scrape IMDb. It keeps the series and episode metadata needed by the review workflow and discards images, request context, headers, cookies, and unrelated page state.

## Workflow

1. Paste the JSON into the input step and save the sanitized response.
2. Format the episode list. The formatter makes no network requests and does not write or download image files.
3. Review titles, numbering, dates, descriptions, and runtimes. If an episode runtime is absent, the series runtime may be used as an estimate and is labeled for review.
4. Choose the matching ComicK anime and upload the reviewed metadata through the existing ComicK uploader. Image previews are optional.

The importer expects entries at `pageProps.contentData.section.episodes.items`, with IMDb `tt` identifiers, `season`, `episode`, and `titleText`, plus optional `releaseDate`, `runtime`, and `plot`. Image fields are ignored.

The input is user-provided data; verify its accuracy and that your use complies with IMDb's current terms. This tool does not fetch or distribute IMDb content.
