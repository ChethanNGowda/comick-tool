# SPDX-License-Identifier: GPL-3.0-only

"""Use the shared ComicK episode uploader with this importer's output file."""

import runpy
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = Path(__file__).resolve().parent / "data" / "output.txt"
UPLOADER = ROOT / "tools" / "public" / "crunchyroll-importer" / "upload_episodes.py"

sys.argv[1:1] = ["--input", str(OUTPUT)]
# The shared ComicK uploader is reused for the documented upload operation,
# but its UI/console identity must reflect this importer.
os.environ["COMICK_TOOLS_IMPORTER_ID"] = "imdb-importer"
os.environ["COMICK_TOOLS_IMPORTER_NOTE"] = ""
os.environ["COMICK_TOOLS_REQUIRE_LOCAL_PREVIEWS"] = "1"
runpy.run_path(str(UPLOADER), run_name="__main__")
