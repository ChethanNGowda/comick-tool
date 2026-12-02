#!/usr/bin/env python3
"""Read-only comparison of ComicK chapter data and imported Comix chapter rows.

No Comix network client is included: this repository has no verified,
authorized Comix chapter API integration. Comix rows are imported locally.
"""

import argparse
import csv
import difflib
import json
import re
import sys
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib"))

from comick_tools.api import ApiError, comic_details, connect, list_entries, normalize_number, slug_from  # noqa: E402
from comick_tools.env import SettingsError, comick_settings  # noqa: E402
from comick_tools.terms import require_terms  # noqa: E402

TOOL_DIR = Path(__file__).resolve().parent
DATA_DIR = TOOL_DIR / "data"


def clean_text(value):
    if value is None:
        return ""
    return " ".join(unicodedata.normalize("NFKC", str(value)).casefold().split())


def _integer(value):
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        return None
    return int(number)


def source_record(item, source):
    if not isinstance(item, dict):
        raise ValueError(f"{source} chapter records must be JSON objects")
    number = item.get("number", item.get("chap"))
    if number is not None:
        number = str(number).strip()
    raw_manifest = item.get("page_manifest")
    manifest = None
    if isinstance(raw_manifest, list):
        manifest = []
        for entry in raw_manifest:
            value = entry.get("number", entry.get("page")) if isinstance(entry, dict) else entry
            page_number = _integer(value)
            if page_number is None:
                manifest = None
                break
            manifest.append(page_number)
    page_count = item.get("page_count")
    if page_count is None and manifest is not None and item.get("page_manifest_complete") is True:
        page_count = len(manifest)
    return {
        "source": source,
        "id": str(item.get("id", item.get("hid", "")) or ""),
        "number": number or "",
        "title": str(item.get("title") or "").strip(),
        "language": str(item.get("language", item.get("lang", "")) or "").strip(),
        "group": str(item.get("group", item.get("group_name", "")) or "").strip(),
        "release_date": str(item.get("release_date", item.get("created_at", "")) or "").strip(),
        "url": str(item.get("url") or "").strip(),
        "volume": str(item.get("volume", item.get("vol", "")) or "").strip(),
        "page_count": page_count,
        "page_manifest": manifest,
        "page_manifest_complete": item.get("page_manifest_complete") is True,
    }


def number_key(record):
    number = record["number"]
    return normalize_number(clean_text(number)) if number else ""


def explicit_title_number(value):
    match = re.search(r"\b(?:chapter|ch\.?|episode|ep\.?)\s*([0-9]+(?:\.[0-9]+)?)\b", clean_text(value))
    return normalize_number(match.group(1)) if match else None


def pair_exact(comick, comix):
    """Pair exact number+language records, preserving duplicate uploads."""
    left = {}
    right = {}
    for item in comick:
        key = number_key(item)
        if key:
            left.setdefault(key, []).append(item)
    for item in comix:
        key = number_key(item)
        if key:
            right.setdefault(key, []).append(item)
    output = []
    for key in sorted(set(left) | set(right)):
        a_remaining, b_remaining = list(left.get(key, [])), list(right.get(key, []))
        languages = sorted({clean_text(item["language"]) for item in a_remaining + b_remaining})
        for language in languages:
            a = [item for item in a_remaining if clean_text(item["language"]) == language]
            b = [item for item in b_remaining if clean_text(item["language"]) == language]
            for index in range(min(len(a), len(b))):
                output.append((a[index], b[index]))
                a_remaining.remove(a[index])
                b_remaining.remove(b[index])
        if (len(a_remaining) == 1 and len(b_remaining) == 1
                and (not a_remaining[0]["language"] or not b_remaining[0]["language"])):
            output.append((a_remaining.pop(), b_remaining.pop()))
        output.extend((item, None) for item in a_remaining)
        output.extend((None, item) for item in b_remaining)
    output.extend((item, None) for item in comick if not number_key(item))
    output.extend((None, item) for item in comix if not number_key(item))
    return output


def missing_comix_scans_on_comick(comick, comix):
    """Find Comix number/group rows with no corresponding ComicK scan."""
    remaining = list(comick)
    unknown_group_numbers = {
        number_key(item) for item in comick
        if number_key(item) and not clean_text(item["group"])
    }
    missing = []
    for item in comix:
        number = number_key(item)
        group = clean_text(item["group"])
        if not number or not group:
            continue
        candidates = [
            existing for existing in remaining
            if number_key(existing) == number
            and clean_text(existing["group"]) == group
            and (
                not item["language"] or not existing["language"]
                or clean_text(item["language"]) == clean_text(existing["language"])
            )
        ]
        if item["language"]:
            candidates.sort(key=lambda existing: not bool(existing["language"]))
        if candidates:
            remaining.remove(candidates[0])
            continue
        if number in unknown_group_numbers:
            continue
        missing.append({
            "status": "scan_missing_on_comick",
            "categories": ["scan_missing_on_comick"],
            "comick": None,
            "comix": item,
            "confidence": 1.0,
            "missing_from": "ComicK",
            "match_basis": ["chapter_number", "scanlation_group"],
            "differences": ["scanlation_group"],
        })
    return missing


def _title_number_conflicts(left, right):
    a, b = explicit_title_number(left["title"]), explicit_title_number(right["title"])
    return a is not None and b is not None and a != b


def _date_similarity(left, right):
    try:
        date_left = date.fromisoformat(left[:10])
        date_right = date.fromisoformat(right[:10])
    except (TypeError, ValueError):
        return None
    return max(0.0, 1.0 - abs((date_left - date_right).days) / 30)


def _candidate_score(left, right):
    if not number_key(left) or not number_key(right) or number_key(left) == number_key(right):
        return 0.0
    digits_left = "".join(character for character in number_key(left) if character.isdigit())
    digits_right = "".join(character for character in number_key(right) if character.isdigit())
    if digits_left == digits_right:
        return 0.0
    if not left["title"] or not right["title"]:
        return 0.0
    if clean_text(left["language"]) != clean_text(right["language"]):
        return 0.0
    if _title_number_conflicts(left, right):
        return 0.0

    score = difflib.SequenceMatcher(None, clean_text(left["title"]), clean_text(right["title"])).ratio()
    date_score = _date_similarity(left["release_date"], right["release_date"])
    if date_score is not None:
        score = 0.85 * score + 0.15 * date_score
    if left["group"] and right["group"]:
        score = 0.95 * score + 0.05 * (1.0 if clean_text(left["group"]) == clean_text(right["group"]) else 0.0)
    return score


def _manifest_gaps(record):
    manifest = record["page_manifest"]
    if manifest is None:
        return None
    page_numbers = []
    for entry in manifest:
        value = entry.get("number", entry.get("page")) if isinstance(entry, dict) else entry
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number > 0:
            page_numbers.append(number)
    if len(page_numbers) != len(manifest):
        return None
    present = set(page_numbers)
    if not present:
        return []
    return [number for number in range(min(present), max(present) + 1) if number not in present]


def _scan_check(left, right):
    result = {"status": "not_checked", "page_count_difference": None, "page_gaps": {"comick": None, "comix": None}}
    left_count, right_count = _page_count(left), _page_count(right)
    if left_count is not None and right_count is not None:
        result["status"] = "checked"
        result["page_count_difference"] = left_count != right_count
    result["page_gaps"] = {
        "comick": _manifest_gaps(left) if left["page_manifest_complete"] else None,
        "comix": _manifest_gaps(right) if right["page_manifest_complete"] else None,
    }
    if result["status"] == "not_checked" and any(gaps is not None for gaps in result["page_gaps"].values()):
        result["status"] = "checked"
    return result


def _page_count(record):
    return _integer(record["page_count"])


def compare_records(comick, comix, comick_complete=True, comix_complete=False):
    """Compare records conservatively; incomplete source coverage stays unknown."""
    pairs = pair_exact(comick, comix)
    used_left = {id(a) for a, b in pairs if a and b}
    used_right = {id(b) for a, b in pairs if a and b}
    mismatches = []
    uncertain = []

    # Suggest numbering changes only when a title uniquely identifies a row.
    remaining_left = [x for x in comick if id(x) not in used_left]
    remaining_right = [x for x in comix if id(x) not in used_right]
    unknown_language_numbers = {
        number_key(a)
        for a in remaining_left
        for b in remaining_right
        if number_key(a) and number_key(a) == number_key(b)
        and (not a["language"] or not b["language"])
    }
    language_mismatches = []
    for a in list(remaining_left):
        candidates = [
            b for b in remaining_right
            if number_key(a) and number_key(a) == number_key(b)
            and a["language"] and b["language"]
            and clean_text(a["language"]) != clean_text(b["language"])
        ]
        if len(candidates) == 1:
            b = candidates[0]
            language_mismatches.append((a, b))
            remaining_left.remove(a)
            remaining_right.remove(b)
    candidate_pairs = []
    for a in remaining_left:
        for b in remaining_right:
            score = _candidate_score(a, b)
            if score >= 0.68:
                candidate_pairs.append((score, a, b))
    candidate_pairs.sort(key=lambda row: row[0], reverse=True)
    matched_left, matched_right = set(), set()
    for score, a, b in candidate_pairs:
        if id(a) in matched_left or id(b) in matched_right:
            continue
        alternatives = [
            candidate_score for candidate_score, candidate_left, candidate_right in candidate_pairs
            if candidate_left is a and candidate_right is not b
        ]
        if score >= 0.86 and (not alternatives or score - max(alternatives) >= 0.12):
            mismatches.append((a, b, score))
        else:
            uncertain.append((a, b, score))
        matched_left.add(id(a))
        matched_right.add(id(b))
    remaining_left = [item for item in remaining_left if id(item) not in matched_left]
    remaining_right = [item for item in remaining_right if id(item) not in matched_right]

    results = []
    for a, b in pairs:
        if any(a is x or a is y or b is x or b is y for x, y in language_mismatches):
            continue
        if (a is not None and any(a is x for x, _, _ in mismatches)) or (b is not None and any(b is y for _, y, _ in mismatches)):
            continue
        if (a is not None and any(a is x for x, _, _ in uncertain)) or (b is not None and any(b is y for _, y, _ in uncertain)):
            continue
        if a and b:
            result = {"status": "matched", "categories": ["present_both"], "comick": a, "comix": b, "confidence": 1.0, "differences": []}
            if a["title"] and b["title"] and clean_text(a["title"]) != clean_text(b["title"]): result["differences"].append("different_title")
            if a["release_date"][:10] != b["release_date"][:10] and a["release_date"] and b["release_date"]: result["differences"].append("different_release_date")
            if a["language"] and b["language"] and clean_text(a["language"]) != clean_text(b["language"]): result["differences"].append("different_language")
            if a["group"] and b["group"] and clean_text(a["group"]) != clean_text(b["group"]): result["differences"].append("different_scanlation_group")
            if _page_count(a) is not None and _page_count(b) is not None and _page_count(a) != _page_count(b): result["differences"].append("different_page_count")
            result["categories"].extend(result["differences"])
            result["scan_completeness"] = _scan_check(a, b)
        else:
            present, missing = (a, "Comix") if a else (b, "Comick")
            coverage = (comix_complete if missing == "Comix" else comick_complete) and number_key(present) not in unknown_language_numbers
            has_key = bool(number_key(present))
            result = {"status": f"only_{present['source']}" if coverage and has_key else "incomplete_source", "categories": [],
                      "comick": a, "comix": b, "confidence": 1.0, "differences": []}
            result["categories"] = [result["status"]]
            result["missing_from"] = missing if coverage else None
            result["scan_completeness"] = {"status": "not_checked", "page_count_difference": None, "page_gaps": {"comick": None, "comix": None}}
        if any(not item[key] for item in (a, b) if item for key in ("number", "title", "language")):
            result["categories"].append("incomplete_data")
            result["differences"].append("incomplete_chapter_metadata")
        results.append(result)
    for a, b in language_mismatches:
        results.append({"status": "language_difference", "categories": ["language_difference"], "comick": a, "comix": b, "confidence": 1.0, "differences": ["language"]})
    for a, b, score in mismatches:
        results.append({"status": "possible_numbering_mismatch", "categories": ["possible_numbering_mismatch"], "comick": a, "comix": b, "confidence": round(score, 3), "review_required": True, "differences": ["number"]})
    for a, b, score in uncertain:
        results.append({"status": "uncertain_match", "categories": ["uncertain_match"], "comick": a, "comix": b, "confidence": round(score, 3), "review_required": True, "differences": ["number_or_title"]})

    for source, records in (("comick", comick), ("comix", comix)):
        seen = {}
        for item in records:
            key = (number_key(item), clean_text(item["language"]))
            if key[0]:
                seen.setdefault(key, []).append(item)
        duplicates = {key: group for key, group in seen.items() if key[0] and len(group) > 1}
        for key, group in duplicates.items():
            results.append({"status": "duplicate", "categories": ["duplicate"], "source": source, "records": group, "number": key[0], "language": key[1], "confidence": 1.0, "differences": []})

    results.extend(missing_comix_scans_on_comick(comick, comix))
    return results


def _title_candidates(title):
    values = []
    for key in ("name", "title", "main_title", "title_en", "title_original", "original_title", "title_jp", "title_ko", "title_zh", "romanized_title", "romaji"):
        value = title.get(key)
        if isinstance(value, str) and value.strip():
            values.append(value.strip())
    for key in ("alternate_titles", "alternative_titles", "alt_titles", "md_titles"):
        entries = title.get(key, [])
        if isinstance(entries, str):
            entries = [entries]
        if isinstance(entries, list):
            for entry in entries:
                value = entry.get("title", entry.get("name")) if isinstance(entry, dict) else entry
                if isinstance(value, str) and value.strip():
                    values.append(value.strip())
    return list(dict.fromkeys(values))


def _people_names(title, key):
    entries = title.get(key, [])
    if isinstance(entries, str):
        entries = [entries]
    if not isinstance(entries, list):
        return set()
    names = set()
    for entry in entries:
        value = entry
        if isinstance(entry, dict):
            value = entry.get("name", entry.get("full_name", entry.get("username", "")))
        if isinstance(value, str) and value.strip():
            names.add(clean_text(value))
    return names


def title_match(comick_title, comix_title):
    """Score title metadata for user guidance, never confirm the match."""
    left = _title_candidates(comick_title)
    right = _title_candidates(comix_title)
    title_score = max(
        (difflib.SequenceMatcher(None, clean_text(a), clean_text(b)).ratio() for a in left for b in right),
        default=0.0,
    )
    author_overlap = bool(_people_names(comick_title, "authors") & _people_names(comix_title, "authors"))
    artist_overlap = bool(_people_names(comick_title, "artists") & _people_names(comix_title, "artists"))
    year_left, year_right = str(comick_title.get("year", "")).strip(), str(comix_title.get("year", "")).strip()
    year_agreement = bool(year_left and year_right and year_left == year_right)
    publication_left = clean_text(comick_title.get("publication", comick_title.get("publication_info", "")))
    publication_right = clean_text(comix_title.get("publication", comix_title.get("publication_info", "")))
    publication_agreement = bool(publication_left and publication_right and publication_left == publication_right)
    confidence = min(1.0, title_score * 0.8 + author_overlap * 0.08 + artist_overlap * 0.05 + year_agreement * 0.04 + publication_agreement * 0.03)
    return {
        "confidence": round(confidence, 3),
        "status": "review_suggested" if confidence >= 0.75 else "manual_selection_required",
        "review_required": True,
        "automatically_confirmed": False,
        "title_similarity": round(title_score, 3),
        "author_overlap": author_overlap,
        "artist_overlap": artist_overlap,
        "year_agreement": year_agreement,
        "publication_agreement": publication_agreement,
        "comick_candidates": left,
        "comix_candidates": right,
    }


def read_comix(path):
    if not path.is_file():
        raise ValueError(f"Comix chapter data not found at {path}. Import Comix chapters in the UI first.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read Comix JSON: {error}") from error
    if not isinstance(payload, dict) or payload.get("source", "comix").casefold() != "comix":
        raise ValueError("Comix input must be an object with source='comix'")
    title = payload.get("title")
    chapters = payload.get("chapters")
    if not isinstance(title, dict) or not isinstance(chapters, list):
        raise ValueError("Comix input needs title object and chapters array")
    return title, [source_record(item, "comix") for item in chapters], bool(payload.get("complete") is True)


def write_report(slug, comick_title, comix_title, comick_records, comix_records, comix_complete, output_dir):
    results = compare_records(comick_records, comix_records, True, comix_complete)
    timestamp = datetime.now(timezone.utc)
    title_match_result = title_match(comick_title, comix_title)
    dashboard = {
        "comick_chapters": len(comick_records),
        "comix_chapters": len(comix_records),
        "matched_chapters": sum(1 for row in results if row["status"] == "matched"),
        "comick_only": sum(1 for row in results if row["status"] == "only_comick"),
        "comix_only": sum(1 for row in results if row["status"] == "only_comix"),
        "comix_scans_missing_on_comick": sum(1 for row in results if row["status"] == "scan_missing_on_comick"),
        "potential_mismatches": sum(1 for row in results if row["status"] in ("possible_numbering_mismatch", "uncertain_match")),
        "duplicate_findings": sum(1 for row in results if row["status"] == "duplicate"),
    }
    report = {
        "comparison_id": f"{slug}-{timestamp.strftime('%Y%m%dT%H%M%S%fZ')}",
        "compared_at": timestamp.isoformat(),
        "comick": {"slug": slug, "title": comick_title, "chapter_count": len(comick_records), "retrieval": "fresh"},
        "comix": {"title": comix_title, "chapter_count": len(comix_records), "retrieval": "complete" if comix_complete else "incomplete_or_unverified", "source_kind": "local_file", "freshness": "not_provided"},
        "title_match": title_match_result,
        "dashboard": dashboard,
        "match_confidence": "per result",
        "chapter_records": {"comick": comick_records, "comix": comix_records},
        "results": results,
        "missing_chapters": [row for row in results if row["status"] in ("only_comick", "only_comix")],
        "missing_scans_on_comick": [row for row in results if row["status"] == "scan_missing_on_comick"],
        "numbering_mismatches": [row for row in results if row["status"] == "possible_numbering_mismatch"],
        "uncertain_matches": [row for row in results if row["status"] == "uncertain_match"],
        "duplicate_findings": [row for row in results if row["status"] == "duplicate"],
        "language_differences": [row for row in results if "different_language" in row.get("categories", []) or row["status"] == "language_difference"],
        "summary": {category: sum(1 for row in results if category in row.get("categories", [row["status"]])) for category in sorted({category for row in results for category in row.get("categories", [row["status"]])})},
        "scan_completeness": [row for row in results if row.get("scan_completeness")],
        "warnings": ([] if comix_complete else ["Comix input does not declare complete: true; Comix-only absences are not classified as missing."])
        + ["Title matching is a suggestion only; manually confirm the selected titles."]
        + ([] if title_match_result["status"] == "review_suggested" else ["Title metadata has low similarity; verify the title selection before relying on comparisons."]),
        "mode": "read-only; no chapter writes or synchronization",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "comparison.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (output_dir / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["status", "number", "comick_title", "comix_title", "comick_language", "comix_language", "comick_group", "comix_group", "confidence", "differences"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in results:
            a, b = row.get("comick") or {}, row.get("comix") or {}
            writer.writerow({"status": row["status"], "number": a.get("number") or b.get("number") or row.get("number", ""),
                             "comick_title": a.get("title", ""), "comix_title": b.get("title", ""),
                             "comick_language": a.get("language", ""), "comix_language": b.get("language", ""),
                             "comick_group": a.get("group", ""), "comix_group": b.get("group", ""),
                             "confidence": row.get("confidence", ""), "differences": ",".join(row.get("differences", []))})
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comick", required=True, help="ComicK comic URL or slug")
    parser.add_argument("--comix-file", type=Path, default=DATA_DIR / "comix-imported.json", help="local Comix chapter data")
    parser.add_argument("--output-dir", type=Path, default=DATA_DIR)
    args = parser.parse_args(argv)
    try:
        require_terms()
        comix_title, comix_records, comix_complete = read_comix(args.comix_file)
        settings = comick_settings()
        api = connect(settings)
        slug = slug_from(args.comick)
        comick_title = comic_details(api, slug)
        hid = comick_title["hid"]
        raw = list_entries(api, hid)
        comick_records = [source_record(item, "comick") for item in raw]
        report = write_report(slug, comick_title, comix_title, comick_records, comix_records, comix_complete, args.output_dir)
    except (ApiError, SettingsError, ValueError, OSError) as error:
        print(f"Comparison failed: {error}", file=sys.stderr)
        return 1
    print(f"Compared {len(comick_records)} ComicK and {len(comix_records)} Comix chapters for {slug}.")
    for status, count in report["summary"].items():
        print(f"{status.replace('_', ' ').title()}: {count}")
    print(f"Comix source: {'complete' if comix_complete else 'coverage unverified'} (local JSON; no Comix API configured).")
    print(f"JSON: {args.output_dir / 'comparison.json'}")
    print(f"CSV: {args.output_dir / 'comparison.csv'}")
    print("Read-only: no ComicK or Comix records were changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
