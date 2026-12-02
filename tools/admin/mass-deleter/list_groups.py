# SPDX-License-Identifier: GPL-3.0-only

"""Read the available scanlation groups for one ComicK comic as JSON."""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from comick_tools.api import ApiError, comic_hid, connect, list_entries  # noqa: E402
from comick_tools.env import SettingsError, comick_settings, terms_accepted  # noqa: E402


def group_name(entry):
    name = entry.get("group_name")
    if isinstance(name, list):
        name = ", ".join(str(item).strip() for item in name if str(item).strip())
    return str(name).strip() if name else "(no group)"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--slug", required=True)
    parser.add_argument("--lang", required=True)
    args = parser.parse_args()

    if not re.fullmatch(r"[A-Za-z0-9._~-]{1,200}", args.slug):
        print(json.dumps({"ok": False, "error": "Invalid comic slug"}))
        return 2
    if args.lang != "all" and not re.fullmatch(r"[a-z]{2,3}(?:-[a-z]{2,3})?", args.lang):
        print(json.dumps({"ok": False, "error": "Invalid language code"}))
        return 2
    if not terms_accepted():
        print(json.dumps({"ok": False, "error": "ComicK terms have not been accepted"}))
        return 3

    try:
        api = connect(comick_settings(), "comick-tools/mass-deleter-group-lookup")
        hid = comic_hid(api, args.slug)
        entries = list_entries(api, hid, lang=None if args.lang == "all" else args.lang)
        groups = sorted({group_name(entry) for entry in entries}, key=str.casefold)
        # ASCII escapes keep this reliable in Windows PowerShell/code pages;
        # JSON.parse in the UI restores the original Unicode group names.
        print(json.dumps({"ok": True, "groups": groups}))
        return 0
    except (ApiError, SettingsError):
        # API error text is intentionally not returned or logged here.
        print(json.dumps({"ok": False, "error": "ComicK group lookup failed"}))
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
