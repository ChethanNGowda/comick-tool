#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Run the shared character importer using a saved Anime-Planet HTML page."""

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL_DIR = Path(__file__).resolve().parent
CORE = ROOT / "tools" / "public" / "character-importer" / "fetch_characters.py"
args = sys.argv[1:]

if not any(arg == "-o" or arg == "--output" or arg.startswith("--output=") for arg in args):
    args.append(f"--output={TOOL_DIR / 'data' / 'characters.txt'}")
source_arg = next((arg for arg in args if arg.startswith("--source-file=")), None)
if source_arg:
    source_path = Path(source_arg.split("=", 1)[1])
    if not source_path.is_absolute():
        args[args.index(source_arg)] = f"--source-file={TOOL_DIR / source_path}"
elif "--source-file" in args:
    index = args.index("--source-file")
    source_path = Path(args[index + 1])
    if not source_path.is_absolute():
        args[index + 1] = str(TOOL_DIR / source_path)
else:
    args.append(f"--source-file={TOOL_DIR / 'data' / 'source.html'}")

sys.argv = [str(CORE), *args, "--source=animeplanet-html"]
runpy.run_path(str(CORE), run_name="__main__")
