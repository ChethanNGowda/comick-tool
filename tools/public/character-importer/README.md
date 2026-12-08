# AniList Character Importer

Find a ComicK manga title, fetch matching character names and portraits from AniList, review the saved data, and submit character requests to ComicK.

## What it supports

- ComicK `comic` links, manga title slugs, or title search queries. Anime records are rejected cleanly.
- Uses only AniList's public GraphQL API; Anime-Planet HTML import is a separate tool.
- Use `--source-query` to provide a direct AniList manga URL.
- Portraits are downloaded to `data/images/` by default. Use `--no-images` to retain remote portrait URLs without downloading files.
- The fetch step saves editable `data/characters.txt` and structured `data/characters.json`. Upload uses the reviewed text file.

Anime episode importers are separate and unchanged.

## Use in ComicK Tools

1. Paste the **ComicK manga URL** such as `https://comick.dev/comic/02-one-piece`.
2. Optionally paste the AniList manga URL to target that exact source title.
3. Review the numbered character preview (`#1`, `#2`, ...), including the resolved title, roles, portraits, tags/aliases, and source details.
   - Click **Edit character** to update fields (including **Tags / Aliases (one per line)**), or **Remove character** on its card.
   - Use **Match local portraits** to bulk-import local portrait images by filename/name, or **Choose local portrait** on an individual card.
4. Run **Upload characters to ComicK** (all characters, `--limit`, `--number`, or `--character`) and confirm the request.

The fetcher requires accepted Terms of Service and a configured ComicK session cookie, because resolving the target title uses the ComicK API. The cookie is not sent to character sources.

## Command line

```powershell
python tools/public/character-importer/fetch_characters.py --title "02-one-piece" --source anilist --no-images
python tools/public/character-importer/fetch_characters.py --title "02-one-piece" --source anilist --source-query "https://anilist.co/manga/30013/One-Piece"
python tools/public/character-importer/upload_characters.py --yes
python tools/public/character-importer/upload_characters.py --number "54, 59" --yes
python tools/public/character-importer/upload_characters.py --character "Anna" --yes
```

`--slug` remains an alias for `--title` for existing scripts. The upload step uses the saved `md_id`; `--slug` can be supplied to override its target. Use `--number` to upload or retry specific 1-based character numbers from Step 3 (e.g. `54` or `54, 59`), or `--character` to retry one exact, unique character name; neither can be combined with `--limit`. `--yes` skips the upload confirmation. Any failed uploads are listed at the end as `! Missed: #<number> <Name> (<reason>)`.

## Saved format

`characters.txt` is the review/edit file shown in the visual preview. Each block contains a role, name, optional other/native name, description, tags, portrait, and source. `characters.json` retains the ComicK title, type, slug, `md_id`, source identity, and original/local image URLs for each character. Card edits and removals update both files.

Uploads use ComicK's cast-request schema at `POST /catalog-entity-requests`, including a single-line explanation (`Imported from <source>.`) and nested character proposal. Local portraits use ComicK's presigned image flow; remote portrait URLs are passed through. Tags (and any `Alias:` lines) are submitted in `proposal.aliases`, and tags matching ComicK's available character attributes are also submitted as `attributes`.
