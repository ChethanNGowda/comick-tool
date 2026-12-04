#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only

"""Analyze a ComicK comic's chapter coverage by language and scanlation group."""

import argparse
import sys
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))

from comick_tools.api import ApiError, comic_details, connect, list_entries, normalize_number, number_key, slug_from  # noqa: E402
from comick_tools.console import clean, err, out, plural  # noqa: E402
from comick_tools.env import SettingsError, comick_settings  # noqa: E402
from comick_tools.terms import require_terms  # noqa: E402

DATA_DIR = Path(__file__).resolve().parent / "data"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", type=slug_from, help="comic slug or ComicK link")
    parser.add_argument("--lang", default="", help="language code (optional, blank for all)")
    parser.add_argument("-o", "--output", type=Path, default=DATA_DIR / "report.txt")
    return parser.parse_args()


def whole_number(chap_str):
    try:
        d = Decimal(str(chap_str))
        if d.is_finite() and d == d.to_integral_value() and d >= 1:
            return int(d)
    except InvalidOperation:
        pass
    return None


def compress_numbers(nums):
    if not nums:
        return "none"
    nums = sorted(set(nums))
    ranges = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
        else:
            ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
            start = prev = n
    ranges.append(f"{start}" if start == prev else f"{start}-{prev}")
    return ", ".join(ranges[:20]) + (f" ... (+{len(ranges) - 20} more)" if len(ranges) > 20 else "")


def main():
    args = parse_args()
    require_terms()
    slug = args.slug or slug_from(input("ComicK comic link or slug: ").strip())
    if not slug:
        err.fail("A comic slug or link is required.")
        return 1

    try:
        settings = comick_settings(ROOT / ".env")
    except SettingsError as e:
        err.fail("Settings problem", [("Error", str(e))])
        return 1

    api = connect(settings, user_agent="comick-tools/scanlation-coverage")
    try:
        comic = comic_details(api, slug, anime=False)
        hid = comic["hid"]
        title = clean(comic.get("title") or slug)
        lang_filter = args.lang.strip().lower() or None
        chapters = list_entries(api, hid, episodes=False, lang=lang_filter)
    except ApiError as e:
        err.fail("Could not load comic chapters", [(slug, e.message)])
        return 1

    if not chapters:
        out.warn(f"No chapters found for {title}" + (f" ({lang_filter})" if lang_filter else ""))
        return 0

    by_lang = defaultdict(lambda: defaultdict(set))
    all_by_lang = defaultdict(set)
    for ch in chapters:
        num = ch.get("chap")
        if num in (None, ""):
            continue
        norm = normalize_number(num)
        lang = (ch.get("lang") or "unknown").lower()
        groups = ch.get("group_name")
        if isinstance(groups, list) and groups:
            gname = ", ".join(str(g) for g in groups if g)
        elif isinstance(groups, str) and groups.strip():
            gname = groups.strip()
        else:
            gname = "(no group)"
        by_lang[lang][gname].add(norm)
        all_by_lang[lang].add(norm)

    lines = [f"Scanlation Coverage Report: {title} ({slug}, hid {hid})", f"Total chapter entries: {len(chapters)}", ""]
    out.step(f"{title}: {plural(len(chapters), 'chapter entry')} across {plural(len(by_lang), 'language')}")

    for lang in sorted(by_lang):
        union_wholes = {w for n in all_by_lang[lang] if (w := whole_number(n)) is not None}
        max_union = max(union_wholes) if union_wholes else None
        min_union = min(union_wholes) if union_wholes else None
        overall_missing = sorted(set(range(1, max_union + 1)) - union_wholes) if max_union else []

        lines.append(f"=== Language: {lang} ({len(all_by_lang[lang])} unique chapters) ===")
        if overall_missing:
            lines.append(f"  Overall missing in 1..{max_union}: {compress_numbers(overall_missing)}")
        else:
            lines.append(f"  Overall coverage 1..{max_union or '?'}: complete (no integer gaps)")

        groups = by_lang[lang]
        # Sort groups by furthest chapter reached, then count.
        ranked = sorted(
            groups.items(),
            key=lambda kv: (max((whole_number(n) or 0) for n in kv[1]), len(kv[1])),
            reverse=True,
        )
        furthest_group, furthest_nums = ranked[0]
        furthest_max = max((whole_number(n) or 0) for n in furthest_nums)
        out.step(f"[{lang}] {plural(len(groups), 'group')}, furthest ahead: {furthest_group} (up to ch. {furthest_max})")
        if overall_missing:
            out.warn(f"[{lang}] Missing across all groups (1..{max_union}): {compress_numbers(overall_missing)}")

        for gname, nums in ranked:
            wholes = sorted(w for n in nums if (w := whole_number(n)) is not None)
            g_min = wholes[0] if wholes else "?"
            g_max = wholes[-1] if wholes else "?"
            missing_own = sorted(set(range(wholes[0], wholes[-1] + 1)) - set(wholes)) if wholes else []
            missing_vs_lang = sorted(union_wholes - set(wholes)) if union_wholes else []
            lines.append(f"  - {gname}: {len(nums)} chapters (range {g_min}..{g_max})")
            lines.append(f"      Missing inside own range ({g_min}..{g_max}): {compress_numbers(missing_own)}")
            lines.append(f"      Missing compared to [{lang}] total: {compress_numbers(missing_vs_lang)}")

        # Overlaps: chapters covered by 2+ groups
        chap_groups = defaultdict(list)
        for gname, nums in groups.items():
            for n in nums:
                chap_groups[n].append(gname)
        overlaps = sorted((n, gs) for n, gs in chap_groups.items() if len(gs) > 1)
        if overlaps:
            sample = ", ".join(f"{n} ({' / '.join(gs)})" for n, gs in overlaps[:10])
            lines.append(f"  Overlaps ({len(overlaps)} chapters): {sample}" + (" ..." if len(overlaps) > 10 else ""))
        lines.append("")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    out.step(f"Saved full report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
