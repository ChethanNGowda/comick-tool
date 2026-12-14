#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Run the shared ComicK character uploader for this tool's saved characters."""

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL_DIR = Path(__file__).resolve().parent
CORE = ROOT / "tools" / "public" / "character-importer" / "upload_characters.py"
args = sys.argv[1:]

if not any(arg in ("-i", "--input") or arg.startswith("--input=") for arg in args):
    args.extend(["--input", str(TOOL_DIR / "data" / "characters.txt")])

sys.argv = [str(CORE), *args]
runpy.run_path(str(CORE), run_name="__main__")
