#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Replace only the episodes modified in Review compared to data/baseline.json."""

import argparse
import importlib.util
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))

from comick_tools.api import ApiError, connect, slug_from, worker_count  # noqa: E402
from comick_tools.console import err, out, plural  # noqa: E402
from comick_tools.env import SettingsError, comick_settings  # noqa: E402
from comick_tools.terms import require_terms  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"
UPLOADER_PATH = ROOT / "tools" / "public" / "crunchyroll-importer" / "upload_episodes.py"


def load_uploader():
    spec = importlib.util.spec_from_file_location("shared_uploader", UPLOADER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def confirm(question):
    if not sys.stdin.isatty() and os.environ.get("COMICK_TOOLS_FORCE_TTY") != "1":
        err.fail("No terminal for confirmation", [("Fix", "pass --yes to apply without prompting")])
        sys.exit(1)
    sys.stdout.write(f"\n  {question} [y/N] ")
    sys.stdout.flush()
    return input().strip().lower() in ("y", "yes")


def is_changed(job, base):
    if not base:
        return True
    if job["type"] != base.get("type"):
        return True
    if job["aired"] != base.get("aired"):
        return True
    if job["duration"] != base.get("duration"):
        return True
    if (job["synopsis"] or "") != (base.get("description") or ""):
        return True
    if len(job["titles"]) != 1 or job["titles"][0]["lang"] != "en" or job["titles"][0]["title"] != base.get("title"):
        return True
    if job["preview"]:
        return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, help="ComicK anime slug or link")
    parser.add_argument("-i", "--input", type=Path, default=DATA_DIR / "output.txt")
    parser.add_argument("--baseline", type=Path, default=DATA_DIR / "baseline.json")
    parser.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    args = parser.parse_args()

    require_terms()
    if not args.input.is_file() or not args.baseline.is_file():
        err.fail("Load existing episodes first before applying changes.")
        return 1

    baseline_data = json.loads(args.baseline.read_text(encoding="utf-8"))
    slug = args.slug or baseline_data.get("slug") or slug_from(input("ComicK anime link or slug: ").strip())
    if not slug:
        err.fail("An anime slug or link is required.")
        return 1

    uploader = load_uploader()
    raw_eps = uploader.parse_output(args.input.read_text(encoding="utf-8"))
    base_eps = baseline_data.get("episodes") or {}

    jobs, invalid = [], []
    for raw in raw_eps:
        job, problems = uploader.validate(raw, args.input.parent)
        num = raw["number"]
        base = base_eps.get(num)
        if not is_changed(job if job else {"type": raw["type"], "aired": "", "duration": None, "synopsis": "", "titles": [], "preview": None}, base):
            continue
        if problems:
            invalid.append((num, problems))
        else:
            jobs.append((job, base.get("hid") if base else None))

    if invalid:
        for num, probs in invalid[:10]:
            err.warn(f"Episode {num}: {'; '.join(probs)}")
        err.fail(f"{plural(len(invalid), 'edited episode')} failed validation. Fix in Review first.")
        return 1

    if not jobs:
        out.step("No episodes were modified compared to the loaded baseline.")
        return 0

    try:
        settings = comick_settings()
    except SettingsError as e:
        err.fail("Settings problem", [("Error", str(e))])
        return 1

    api = connect(settings, user_agent="comick-tools/episode-fixer")
    out.step(f"Found {plural(len(jobs), 'edited episode')} to apply to {slug}")

    # Check delete permissions for any episode that already has a ComicK HID.
    with_hid = [(job, hid) for job, hid in jobs if hid]
    allowed, refused = [], []

    def check_perm(pair):
        job, hid = pair
        try:
            perms = api.request("GET", f"/episode/{quote(hid)}/manage_permissions") or {}
            return pair, perms.get("can_delete") is True
        except ApiError:
            return pair, False

    if with_hid:
        with ThreadPoolExecutor(max_workers=worker_count(settings["per_second"], len(with_hid))) as pool:
            futures = [pool.submit(check_perm, p) for p in with_hid]
            for count, future in enumerate(as_completed(futures), start=1):
                pair, ok = future.result()
                (allowed if ok else refused).append(pair)
                out.progress(f"Checking permissions {count}/{len(with_hid)}")
        out.end_progress()

    if refused:
        out.warn(f"Your account cannot delete {plural(len(refused), 'episode')}; skipping those.")

    to_apply = allowed + [(job, None) for job, hid in jobs if not hid]
    if not to_apply:
        err.fail("No editable episodes could be modified with your account permissions.")
        return 1

    if not args.yes and not confirm(f"Replace {plural(len(to_apply), 'edited episode')} on {slug}?"):
        out.warn("Cancelled, nothing changed.")
        return 0

    done = 0
    for count, (job, hid) in enumerate(to_apply, start=1):
        try:
            if hid:
                api.request("DELETE", f"/episode/{quote(hid)}", {"reason": "Updated episode metadata/preview via Episode Fixer"})
            uploader.upload_one(api, slug, "direct", "", job)
            done += 1
        except ApiError as e:
            out.warn(f"Episode {job['number']} failed: {e.message}")
        out.progress(f"Applying {count}/{len(to_apply)}")
    out.end_progress()

    out.step(f"Updated {plural(done, 'episode')} on {slug}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
