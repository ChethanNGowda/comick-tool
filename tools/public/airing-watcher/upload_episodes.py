# SPDX-License-Identifier: GPL-3.0-only

"""Run the shared ComicK uploader for formatted airing-watcher episodes."""

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = Path(__file__).resolve().parent / "data" / "output.txt"
UPLOADER = ROOT / "tools" / "public" / "crunchyroll-importer" / "upload_episodes.py"

sys.argv[1:1] = ["--input", str(OUTPUT)]
os.environ["COMICK_TOOLS_IMPORTER_ID"] = "airing-watcher"
os.environ["COMICK_TOOLS_IMPORTER_NOTE"] = "Episode metadata source: AniList / TVmaze / Jikan."
runpy.run_path(str(UPLOADER), run_name="__main__")
