#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Scan a ComicK comic or anime for duplicate chapters/episodes and optionally delete them."""

import argparse
import os
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))

from comick_tools.api import ApiError, comic_details, connect, list_entries, normalize_number, number_key, slug_from, worker_count  # noqa: E402
from comick_tools.console import clean, err, out, plural  # noqa: E402
from comick_tools.env import SettingsError, comick_settings  # noqa: E402
from comick_tools.terms import require_terms  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, help="comic or anime slug or link")
    parser.add_argument("--type", choices=("chapter", "episode"), default="chapter")
    parser.add_argument("--lang", default="", help="language code for chapters (blank for all)")
    parser.add_argument("--keep", choices=("oldest", "newest"), default="oldest")
    parser.add_argument("--delete", action="store_true", help="delete detected duplicates")
    parser.add_argument("--reason", default="Duplicate entry cleanup", help="deletion reason")
    parser.add_argument("-y", "--yes", action="store_true", help="skip delete confirmation")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "duplicates.txt")
    return parser.parse_args()


def group_label(entry):
    groups = entry.get("group_name")
    if isinstance(groups, list) and groups:
        return ", ".join(str(g) for g in groups if g)
    if isinstance(groups, str) and groups.strip():
        return groups.strip()
    return "(no group)"


def entry_date(entry, kind):
    if kind == "episode":
        profile = entry.get("anime_episode_profiles") or {}
        return str(profile.get("aired_at") or entry.get("created_at") or "")[:10] or "-"
    return str(entry.get("created_at") or entry.get("updated_at") or "")[:10] or "-"


def format_entry(entry, kind):
    hid = entry.get("hid") or "?"
    title = clean(entry.get("title") or "(no title)")
    lang = entry.get("lang") or "-"
    group = group_label(entry)
    dt = entry_date(entry, kind)
    return f"hid={hid} | title={title!r} | group={group} | lang={lang} | date={dt}"


def confirm(question):
    if not sys.stdin.isatty() and os.environ.get("COMICK_TOOLS_FORCE_TTY") != "1":
        err.fail("No terminal for confirmation", [("Fix", "pass --yes to delete without prompting")])
        sys.exit(1)
    sys.stdout.write(f"\n  {question} [y/N] ")
    sys.stdout.flush()
    answer = input().strip().lower()
    return answer in ("y", "yes")


def main():
    args = parse_args()
    require_terms()
    slug = args.slug or slug_from(input("ComicK comic/anime link or slug: ").strip())
    if not slug:
        err.fail("A comic or anime slug is required.")
        return 1

    try:
        settings = comick_settings()
    except SettingsError as e:
        err.fail("Settings problem", [("Error", str(e))])
        return 1

    kind = args.type
    api = connect(settings, user_agent="comick-tools/duplicate-cleaner")
    try:
        comic = comic_details(api, slug, anime=(kind == "episode"))
        hid = comic["hid"]
        title = clean(comic.get("title") or slug)
        lang_filter = args.lang.strip().lower() or None if kind == "chapter" else None
        entries = list_entries(api, hid, episodes=(kind == "episode"), lang=lang_filter)
    except ApiError as e:
        err.fail("Could not load entries from ComicK", [(slug, e.message)])
        return 1

    buckets = defaultdict(list)
    for item in entries:
        num = item.get("chap")
        if num in (None, ""):
            continue
        norm = normalize_number(num)
        if kind == "episode":
            key = (norm,)
        else:
            key = ((item.get("lang") or "").lower(), group_label(item).lower(), norm)
        buckets[key].append(item)

    dup_groups = [(key, items) for key, items in buckets.items() if len(items) > 1]
    dup_groups.sort(key=lambda kv: number_key(kv[0][-1]))

    lines = [f"Duplicate {kind.title()} Report: {title} ({slug}, hid {hid})", f"Scanned {len(entries)} entries.", ""]
    to_delete = []

    if not dup_groups:
        out.step(f"No duplicate {kind}s found in {title} ({len(entries)} scanned)")
        lines.append(f"No duplicate {kind}s found.")
    else:
        out.warn(f"Found {plural(len(dup_groups), f'duplicate {kind} group')} in {title}:")
        for key, items in dup_groups:
            ordered = sorted(items, key=lambda e: str(e.get("created_at") or e.get("id") or ""))
            kept = ordered[-1] if args.keep == "newest" else ordered[0]
            dups = [e for e in ordered if e is not kept]
            num = key[-1]
            lines.append(f"=== {kind.title()} {num} ({len(items)} entries) ===")
            lines.append(f"  KEEP:   {format_entry(kept, kind)}")
            out.say(f"  {kind.title()} {num}:")
            out.say(f"    KEEP -> {format_entry(kept, kind)}")
            for dup in dups:
                lines.append(f"  DELETE: {format_entry(dup, kind)}")
                out.say(f"    DUP  -> {format_entry(dup, kind)}")
                to_delete.append(dup)
            lines.append("")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    out.step(f"Saved report to {args.output}")

    if not to_delete or not args.delete:
        if to_delete:
            out.step(f"Scan only: {plural(len(to_delete), 'duplicate')} found. Enable 'Delete duplicate chapters/episodes' to remove them.")
        return 0

    allowed, refused = [], []

    def check_perm(entry):
        ehid = entry.get("hid")
        if not ehid:
            return entry, False
        try:
            perms = api.request("GET", f"/{kind}/{quote(ehid)}/manage_permissions") or {}
            return entry, perms.get("can_delete") is True
        except ApiError:
            return entry, False

    with ThreadPoolExecutor(max_workers=worker_count(api.per_second, len(to_delete))) as pool:
        futures = [pool.submit(check_perm, e) for e in to_delete]
        for count, future in enumerate(as_completed(futures), start=1):
            entry, ok = future.result()
            (allowed if ok else refused).append(entry)
            out.progress(f"Checking permissions {count}/{len(to_delete)}")
    out.end_progress()

    if refused:
        out.warn(f"Your account cannot delete {plural(len(refused), 'duplicate')}; skipping those.")
    if not allowed:
        err.fail("No deletable duplicates for your account.")
        return 1

    if not args.yes and not confirm(f"Delete {plural(len(allowed), f'duplicate {kind}')} from {title}?"):
        out.warn("Cancelled, nothing was deleted.")
        return 0

    reason = (args.reason or "").strip() or "Duplicate entry cleanup"
    deleted = 0

    def delete_one(entry):
        try:
            api.request("DELETE", f"/{kind}/{quote(entry['hid'])}", {"reason": reason})
            return entry, None
        except ApiError as e:
            return entry, e

    with ThreadPoolExecutor(max_workers=worker_count(api.per_second, len(allowed))) as pool:
        futures = [pool.submit(delete_one, e) for e in allowed]
        for count, future in enumerate(as_completed(futures), start=1):
            entry, problem = future.result()
            if problem:
                out.warn(f"Failed to delete {entry.get('hid')}: {problem.message}")
            else:
                deleted += 1
            out.progress(f"Deleting {count}/{len(allowed)}")
    out.end_progress()

    out.step(f"Deleted {plural(deleted, f'duplicate {kind}')} from {title}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
