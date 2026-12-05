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
        settings = comick_settings()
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

    out.step(f"{title}: {plural(len(chapters), 'chapter')} across {plural(len(by_lang), 'language')}")

    for lang in sorted(by_lang):
        union_wholes = {w for n in all_by_lang[lang] if (w := whole_number(n)) is not None}
        max_union = max(union_wholes) if union_wholes else None
        overall_missing = sorted(set(range(1, max_union + 1)) - union_wholes) if max_union else []

        groups = by_lang[lang]
        # Sort groups by furthest chapter reached, then count.
        ranked = sorted(
            groups.items(),
            key=lambda kv: (max((whole_number(n) or 0) for n in kv[1]), len(kv[1])),
            reverse=True,
        )
        furthest_group, furthest_nums = ranked[0]
        furthest_max = max((whole_number(n) or 0) for n in furthest_nums)
        status = f"missing {compress_numbers(overall_missing)}" if overall_missing else f"complete (1..{max_union or '?'})"
        out.say()
        out.step(f"[{lang}] {len(all_by_lang[lang])} unique chapters, {plural(len(groups), 'group')} — {status}")
        out.say(f"  Furthest ahead: {out.bold(furthest_group)} (ch. {furthest_max})")

        for gname, nums in ranked:
            wholes = sorted(w for n in nums if (w := whole_number(n)) is not None)
            g_min = wholes[0] if wholes else "?"
            g_max = wholes[-1] if wholes else "?"
            missing_own = sorted(set(range(wholes[0], wholes[-1] + 1)) - set(wholes)) if wholes else []
            missing_vs_lang = sorted(union_wholes - set(wholes)) if union_wholes else []
            if not missing_own and not missing_vs_lang:
                summary = "Complete"
            else:
                parts = []
                if missing_own:
                    parts.append(f"gaps in {g_min}..{g_max}: {compress_numbers(missing_own)}")
                if missing_vs_lang:
                    parts.append(f"missing vs {lang}: {compress_numbers(missing_vs_lang)}")
                summary = " · ".join(parts)
            out.say(f"  • {out.bold(gname)} — {len(nums)} ch. ({g_min}..{g_max}) · {summary}")

        # Overlaps: group by the exact set of overlapping groups and compress into ranges.
        chap_groups = defaultdict(list)
        for gname, nums in groups.items():
            for n in nums:
                chap_groups[n].append(gname)
        overlap_buckets = defaultdict(list)
        overlap_count = 0
        for n, gs in chap_groups.items():
            if len(gs) > 1:
                overlap_count += 1
                w = whole_number(n)
                if w is not None:
                    overlap_buckets[" / ".join(sorted(gs))].append(w)
        if overlap_count:
            out.say(f"  Overlaps ({plural(overlap_count, 'chapter')}):")
            for pair, wnums in sorted(overlap_buckets.items(), key=lambda kv: min(kv[1])):
                out.say(f"    · ch. {compress_numbers(wnums)}: {pair}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
