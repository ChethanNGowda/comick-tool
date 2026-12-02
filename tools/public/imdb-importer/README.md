# IMDb Importer

This tool accepts a locally supplied IMDb series `pageProps` JSON response. It does not connect to or scrape IMDb. Before saving the response, the UI keeps only the series identifier/title and episode fields used by the importer; cookies, request headers, and unrelated page context are discarded.

## Workflow

1. Paste the JSON into the input step and save the sanitized response.
2. Format the episode list.
3. Review the generated episode records. If an episode has no runtime, the series-level runtime is used as a clearly labeled estimate when available. Verify each estimate before upload. Check that `titleText` is appropriate as an English title.
4. Choose the matching ComicK anime and review the upload confirmation. The existing ComicK uploader handles validation, duplicates, permissions, and confirmation.

The formatter makes no network requests and does not download IMDb images. It decodes HTML entities in episode descriptions. IMDb image URLs are shown only as reference previews. The IMDb upload flow requires a locally selected image for every episode and sends those local files through the existing ComicK preview upload operation. Only select images you own or are authorized to upload; most images displayed by IMDb are licensed to IMDb for its own use. The importer rejects missing, remote-only, invalid, and oversized local previews before sending any episode uploads.

To add previews, open each episode in the review step and choose **Choose local image**. Images are saved under `data/images/` with episode-specific names. The upload step remains blocked until every episode has a local image.

## Input shape

The importer expects episode entries at `pageProps.contentData.section.episodes.items`, with IMDb `tt` identifiers, `season`, `episode`, `titleText`, and any available `releaseDate`, `runtime`, `plot`, and `image.url` fields.

IMDb page responses may include request context or cookies. Those fields are not needed and are never written to the saved input file by the UI.
