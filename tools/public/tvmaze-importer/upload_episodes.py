"""Run the shared ComicK uploader for reviewed TVmaze episodes."""

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = Path(__file__).resolve().parent / "data" / "output.txt"
UPLOADER = ROOT / "tools" / "public" / "crunchyroll-importer" / "upload_episodes.py"

sys.argv[1:1] = ["--input", str(OUTPUT)]
os.environ["COMICK_TOOLS_IMPORTER_ID"] = "tvmaze-importer"
os.environ["COMICK_TOOLS_IMPORTER_NOTE"] = "Episode metadata and preview image source: TVmaze (https://www.tvmaze.com/). TVmaze API data is licensed CC BY-SA."
runpy.run_path(str(UPLOADER), run_name="__main__")
