# Anime-Planet HTML Character Importer

Import characters from a saved Anime-Planet manga characters page, review and match local portraits, and submit character requests to ComicK. This tool parses the HTML locally and does not request Anime-Planet's website during parsing.

## Use in ComicK Tools

1. Open **Anime-Planet HTML Character Importer**.
2. On Anime-Planet's characters page in your browser, save the page (`Ctrl+S` → **Webpage, Complete** to also save the `*_files` portrait folder, or copy the page HTML) and paste the HTML into **Paste Anime-Planet HTML** (`data/source.html`), then click **Save**.
   - *Tip:* If you copy the browser's saved `*_files` folder into `tools/public/animeplanet-character-importer/data/`, Step 2 will copy matching portraits into `data/images/` automatically without touching the network.
3. Enter the **ComicK manga URL** (or slug) and run **Import characters**.
   - Leave **Try downloading portrait images** unchecked for Anime-Planet (`cdn.anime-planet.com` blocks automated Python downloads with HTTP 403 / Cloudflare; if enabled, the fetcher stops on the first 403).
4. In **Preview and review characters**:
   - Every character card is numbered (`#1`, `#2`, ...) so you can quickly find any character or retry a missed upload.
   - Click **Match local portraits** and select all files (`Ctrl+A`) from your browser's saved `*_files` folder to attach all matching portraits at once, or use **Choose local portrait** on an individual card.
   - Click **Edit character** (or the character's name) to edit Name, Role, Other name, Description, **Tags / Aliases (one per line)**, Portrait, or Source, or use **Remove character**.
   - Expand **Edit the text that will be uploaded** for direct raw text edits.
5. In **Upload characters to ComicK**:
   - Leave **Only upload character #** blank to upload all characters, or enter one or more numbers (e.g. `54` or `54, 59`) to upload or retry specific characters from Step 3.
   - Tags are sent in `proposal.aliases` (and matched to ComicK attributes when available), and the private request explanation stays a single line: `Imported from Anime-Planet HTML <slug>.`.
   - Any failed requests are summarized at the bottom as `! Missed: #<number> <Name> (<reason>)`.

This tool is separate from the [AniList Character Importer](../character-importer/README.md). It never calls AniList or falls back to another source.

## Command line

```powershell
python tools/public/animeplanet-character-importer/fetch_characters.py --title "https://comick.dev/comic/your-manga" --source-file "tools/public/animeplanet-character-importer/data/source.html"
python tools/public/animeplanet-character-importer/upload_characters.py --yes
python tools/public/animeplanet-character-importer/upload_characters.py --number "54, 59" --yes
python tools/public/animeplanet-character-importer/upload_characters.py --character "Grawder" --yes
```
