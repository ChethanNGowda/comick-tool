# Airing Episode Watcher

Checks airing anime on **AniList** or **TVmaze** against ComicK's existing episodes, formats any newly aired missing episodes into `data/output.txt` (with cached preview images) just like TVmaze/Jikan/Crunchyroll importers, and lets you review and upload them to ComicK.

## How to use

1. **Step 1 (Check & format missing episodes):** Paste a **ComicK anime link** (`comick.dev/anime/...`) or slug — the watcher resolves AniList/TVmaze automatically, adds it to `data/watchlist.txt`, and formats any missing episodes into `data/output.txt` using TVmaze or Jikan (filling missing air dates and durations from AniList).
2. **Step 2 (Review episodes before upload):** Preview and edit the formatted episodes in the episode list view, just like every other importer.
3. **Step 3 (Confirm and upload to ComicK):** Upload the reviewed episodes to ComicK (or enable **Auto-upload missing episodes immediately** in Step 1).

## Command line

```powershell
python tools/public/airing-watcher/watch_airing.py --slug "https://comick.dev/anime/your-anime"
python tools/public/airing-watcher/upload_episodes.py --slug "your-anime" --yes
python tools/public/airing-watcher/watch_airing.py --import-missing
```
