# IMDb Importer

This tool accepts a locally supplied IMDb series `pageProps` JSON response. It does not connect to or scrape IMDb. Before saving the response, the UI keeps only the series identifier/title and episode fields used by the importer; cookies, request headers, and unrelated page context are discarded.

## Workflow

1. Paste the JSON into the input step and save the sanitized response.
2. Format the episode list.
3. Review the generated episode records. If an episode has no runtime, the series-level runtime is used as a clearly labeled estimate when available. Verify each estimate before upload. Check that `titleText` is appropriate as an English title.
4. Choose the matching ComicK anime and review the upload confirmation. The existing ComicK uploader handles validation, duplicates, permissions, and confirmation.

The formatter makes no network requests. It decodes HTML entities in episode descriptions and records approved IMDb image URLs as remote previews. The Review step can download an episode image server-side only from the allowlisted IMDb image CDN, then validates HTTPS, redirects, MIME type, image signature and a 20 MB limit before saving it in `data/images/episodes/` with the episode's IMDb ID. The source URL, local path and image status remain in that episode's `output.txt` block. Upload validation still requires a local image for every episode.

IMDb's [Conditions of Use](https://www.imdb.com/conditions/) restrict downloading without express written consent, and IMDb says most displayed photos and videos are licensed for IMDb's own use only ([image-use guidance](https://help.imdb.com/article/imdb/general-information/can-i-use-a-photo-or-video-from-your-site-for-my-web-site-or-publication/G7V6PHXKDLLK7AS6)). Permission to view a preview does not itself establish permission to download or upload it elsewhere. Image downloads are disabled by default. Set `COMICK_TOOLS_IMDB_IMAGES_LICENSED=true` in the project `.env` only when your specific license or permission allows both operations. Otherwise choose a local image you are authorized to upload using **Choose local image**. The upload step remains blocked until every episode has a validated local image.

## Input shape

The importer expects episode entries at `pageProps.contentData.section.episodes.items`, with IMDb `tt` identifiers, `season`, `episode`, `titleText`, and any available `releaseDate`, `runtime`, `plot`, and `image.url` fields.

IMDb page responses may include request context or cookies. Those fields are not needed and are never written to the saved input file by the UI.
