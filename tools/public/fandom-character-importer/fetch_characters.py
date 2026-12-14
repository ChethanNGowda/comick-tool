#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Run the shared character importer using a Fandom wiki Category:Characters page."""

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL_DIR = Path(__file__).resolve().parent
CORE = ROOT / "tools" / "public" / "character-importer" / "fetch_characters.py"
args = sys.argv[1:]

if not any(arg == "-o" or arg == "--output" or arg.startswith("--output=") for arg in args):
    args.append(f"--output={TOOL_DIR / 'data' / 'characters.txt'}")

sys.argv = [str(CORE), *args, "--source=fandom"]
runpy.run_path(str(CORE), run_name="__main__")
