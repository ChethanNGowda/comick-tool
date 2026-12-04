# TVmaze episode importer

This tool searches TVmaze's documented public JSON API, retrieves a show's episode list, and prepares the existing ComicK episode upload format. It stores the episode title, season and episode numbers, runtime, air date, description, TVmaze source link, and a locally cached preview image when one is available.

## Use

1. Enter a show name, TVmaze numeric ID, or TVmaze show URL in the format step.
2. Optionally enter a positive season number. Leave it blank for all regular episodes.
3. Check the selected show and season in the run output.
4. Review episode metadata, numbering, and image status.
5. Enter the matching ComicK anime slug and run the existing upload step.

The formatter uses TVmaze's default regular episode list, which excludes specials. It also filters out season-zero and unnumbered records defensively. The formatter assigns ComicK's sequential episode numbers using TVmaze's returned episode order within the selected set, and preserves TVmaze season and per-season episode numbers so numbering differences can be checked. TVmaze does not provide a dependable OVA-specific field, so episodes it classifies as regular cannot be reliably reclassified as OVAs by this importer.

Images are downloaded only from the TVmaze image host documented by the returned API data. HTTPS, redirects, MIME type, file signature, and size are checked. Image files are stored under this tool's `data/images/` directory and are reset with this tool. Missing or invalid images remain optional for the shared ComicK uploader.

## Attribution and license

TVmaze's API data is licensed under [CC BY-SA](https://creativecommons.org/licenses/by-sa/4.0/). Episode source links are preserved in the output, and the review screen identifies the license. If you publish or share adapted data, comply with the applicable attribution and ShareAlike terms. TVmaze's API documentation also describes use of its image links and caching: <https://www.tvmaze.com/api>.

TVmaze coverage and episode metadata vary by show. This importer does not guarantee a complete historical episode list or that every episode has an image. ComicK upload behavior remains provided by the existing shared uploader; successful imports should be confirmed in ComicK.
