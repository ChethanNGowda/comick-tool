# Fandom Character Importer

Import manga characters and portraits from any Fandom wiki `Category:Characters` page via Fandom's MediaWiki API, review them, and submit character requests to ComicK.

## Use in ComicK Tools

1. Open **Fandom Character Importer**.
2. Paste the **ComicK manga URL** (or slug).
3. Paste the **Fandom wiki or `Category:Characters` URL** (for example, `https://the-knight-who-only-lives-today.fandom.com/wiki/Category:Characters`).
4. Run **Fetch characters** — it fetches all characters and their portraits from Fandom into `data/characters.txt` and `data/images/`.
5. Review, edit, or remove characters in **Preview and review characters** (numbered `#1`, `#2`, ...), then run **Upload characters to ComicK**.

## Command line

```powershell
python tools/public/fandom-character-importer/fetch_characters.py --title "https://comick.dev/comic/your-manga" --source-query "https://your-wiki.fandom.com/wiki/Category:Characters"
python tools/public/fandom-character-importer/upload_characters.py --yes
python tools/public/fandom-character-importer/upload_characters.py --number "12, 15" --yes
```
