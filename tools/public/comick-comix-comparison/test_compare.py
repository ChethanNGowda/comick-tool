import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).with_name("compare.py")
SPEC = importlib.util.spec_from_file_location("comick_comix_compare", MODULE)
compare = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(compare)


def row(source, number, title, lang="en", **extra):
    return compare.source_record({"number": number, "title": title, "language": lang, **extra}, source)


class ComparisonTests(unittest.TestCase):
    def test_integer_and_decimal_number_normalization_is_exact(self):
        results = compare.compare_records(
            [row("comick", "1.0", "One"), row("comick", "1.5", "Half"), row("comick", "10", "Ten")],
            [row("comix", "1", "One"), row("comix", "1.5", "Half"), row("comix", "10", "Ten")], True, True,
        )
        self.assertEqual([x["status"] for x in results], ["matched", "matched", "matched"])

    def test_missing_records_are_only_reported_with_complete_coverage(self):
        left, right = [row("comick", "2", "Two")], []
        self.assertEqual(compare.compare_records(left, right, True, False)[0]["status"], "incomplete_source")
        result = compare.compare_records(left, right, True, True)[0]
        self.assertEqual(result["status"], "only_comick")
        self.assertEqual(result["missing_from"], "Comix")

    def test_number_mismatch_is_a_suggestion_not_a_missing_record(self):
        results = compare.compare_records([row("comick", "3", "A Long Chapter Title")], [row("comix", "4", "A Long Chapter Title")], True, True)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "possible_numbering_mismatch")
        self.assertTrue(results[0]["review_required"])
        self.assertGreaterEqual(results[0]["confidence"], 0.86)

    def test_release_date_proximity_contributes_to_review_confidence(self):
        chapter = row("comick", "3", "A Long Chapter Title", release_date="2025-01-01")
        nearby = row("comix", "4", "A Long Chapter Title", release_date="2025-01-02")
        distant = row("comix", "4", "A Long Chapter Title", release_date="2025-01-31")
        self.assertGreater(compare._candidate_score(chapter, nearby), compare._candidate_score(chapter, distant))

    def test_close_number_spellings_are_not_fuzzy_matched(self):
        results = compare.compare_records(
            [row("comick", "1", "Chapter 1")], [row("comix", "11", "Chapter 11")], True, True,
        )
        self.assertEqual(len(results), 2)
        self.assertNotIn("possible_numbering_mismatch", [x["status"] for x in results])

    def test_decimal_chapter_is_not_fuzzy_matched_to_concatenated_number(self):
        results = compare.compare_records(
            [row("comick", "1.1", "Extra story")], [row("comix", "11", "Extra story")], True, True,
        )
        self.assertEqual(len(results), 2)
        self.assertNotIn("possible_numbering_mismatch", [item["status"] for item in results])

    def test_unavailable_numbers_do_not_cause_false_exact_matches(self):
        results = compare.compare_records(
            [row("comick", "", "Prologue")], [row("comix", "", "Epilogue")], True, True,
        )
        self.assertEqual(len(results), 2)
        self.assertTrue(all(item["status"] == "incomplete_source" for item in results))
        self.assertTrue(all("incomplete_data" in item["categories"] for item in results))

    def test_special_chapter_labels_are_case_and_unicode_normalized(self):
        results = compare.compare_records(
            [row("comick", "Ｐｒｏｌｏｇｕｅ", "Opening")], [row("comix", "prologue", "Opening")], True, True,
        )
        self.assertEqual([item["status"] for item in results], ["matched"])

    def test_zero_and_negative_numbers_match_exactly(self):
        results = compare.compare_records(
            [row("comick", "0", "Zero"), row("comick", "-1.5", "Special")],
            [row("comix", "0.0", "Zero"), row("comix", "-1.50", "Special")],
            True,
            True,
        )
        self.assertEqual([item["status"] for item in results], ["matched", "matched"])

    def test_exact_match_reports_metadata_and_page_count_differences(self):
        results = compare.compare_records(
            [row("comick", "1", "First", group="Group A", release_date="2025-01-01", page_count=20)],
            [row("comix", "1", "Opening", group="Group B", release_date="2025-01-02", page_count=19)],
            True,
            True,
        )
        self.assertEqual(results[0]["status"], "matched")
        self.assertEqual(
            set(results[0]["categories"]),
            {"present_both", "different_title", "different_release_date", "different_scanlation_group", "different_page_count"},
        )

    def test_scan_filter_reports_comix_group_missing_even_when_number_exists(self):
        results = compare.compare_records(
            [row("comick", "54", "Chapter 54", group="EZManga")],
            [row("comix", "54", "", "", group="MagusManga")],
            True,
            False,
        )
        missing = [item for item in results if item["status"] == "scan_missing_on_comick"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["comix"]["group"], "MagusManga")
        self.assertEqual(missing[0]["missing_from"], "ComicK")
        self.assertIn("chapter_number", missing[0]["match_basis"])
        self.assertFalse(any(item["status"] == "only_comix" for item in results))

    def test_scan_filter_matches_group_names_case_insensitively_and_counts_duplicates(self):
        results = compare.compare_records(
            [row("comick", "54", "Chapter 54", group="EZManga")],
            [
                row("comix", "54", "", "", group="ezmanga"),
                row("comix", "54", "", "", group="EZManga"),
            ],
            True,
            False,
        )
        missing = [item for item in results if item["status"] == "scan_missing_on_comick"]
        self.assertEqual(len(missing), 1)

    def test_scan_filter_does_not_claim_missing_when_comick_group_is_unknown(self):
        results = compare.compare_records(
            [row("comick", "54", "Chapter 54", group="")],
            [row("comix", "54", "", "", group="EZManga")],
            True,
            True,
        )
        self.assertFalse(any(item["status"] == "scan_missing_on_comick" for item in results))

    def test_scan_filter_reports_language_specific_scan_difference(self):
        results = compare.compare_records(
            [row("comick", "54", "Chapter 54", "en", group="EZManga")],
            [row("comix", "54", "", "fr", group="EZManga")],
            True,
            True,
        )
        missing = [item for item in results if item["status"] == "scan_missing_on_comick"]
        self.assertEqual(len(missing), 1)

    def test_duplicates_language_title_and_source_values_are_retained(self):
        left = [row("comick", "1", "Original", group_name="Group A"), row("comick", "1", "Original", group_name="Group B")]
        right = [row("comix", "1", "Translated", "fr")]
        results = compare.compare_records(left, right, True, True)
        self.assertIn("duplicate", [x["status"] for x in results])
        self.assertIn("language_difference", [x["status"] for x in results])
        self.assertEqual(left[0]["group"], "Group A")

    def test_local_json_requires_schema_and_explicit_complete_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "comix.json"
            path.write_text(json.dumps({"source": "comix", "title": {"name": "Manga"}, "chapters": []}), encoding="utf-8")
            title, chapters, complete = compare.read_comix(path)
            self.assertEqual(title["name"], "Manga")
            self.assertEqual(chapters, [])
            self.assertFalse(complete)

    def test_missing_comix_file_explains_import_step(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "not-imported.json"
            with self.assertRaisesRegex(ValueError, "Import Comix chapters in the UI first"):
                compare.read_comix(path)

    def test_title_match_is_scored_but_never_automatically_confirmed(self):
        result = compare.title_match(
            {"title": "Original Name", "alternate_titles": ["Localized Name"], "authors": ["Author"]},
            {"name": "Localized Name", "authors": ["Author"]},
        )
        self.assertGreaterEqual(result["confidence"], 0.75)
        self.assertTrue(result["review_required"])
        self.assertFalse(result["automatically_confirmed"])
        self.assertTrue(result["artist_overlap"] is False)

    def test_unrelated_titles_require_manual_selection(self):
        result = compare.title_match({"title": "The Example"}, {"name": "A Different Work"})
        self.assertEqual(result["status"], "manual_selection_required")
        self.assertTrue(result["review_required"])

    def test_scan_completeness_is_not_checked_without_both_counts(self):
        left = row("comick", "1", "One", page_count=20)
        right = row("comix", "1", "One")
        result = compare.compare_records([left], [right], True, True)[0]
        self.assertEqual(result["scan_completeness"]["status"], "not_checked")
        self.assertNotIn("different_page_count", result["categories"])

    def test_unknown_comix_chapter_title_is_incomplete_not_a_title_difference(self):
        result = compare.compare_records(
            [row("comick", "1", "Chapter One")],
            [row("comix", "1", "", "")],
            True,
            False,
        )[0]
        self.assertEqual(result["status"], "matched")
        self.assertNotIn("different_title", result["categories"])
        self.assertNotIn("different_language", result["categories"])
        self.assertIn("incomplete_data", result["categories"])

    def test_ambiguous_unknown_language_records_are_not_reported_missing(self):
        results = compare.compare_records(
            [row("comick", "1", "English", "en"), row("comick", "1", "French", "fr")],
            [row("comix", "1", "", "")],
            True,
            True,
        )
        self.assertTrue(all(result["status"] == "incomplete_source" for result in results))
        self.assertFalse(any(result.get("missing_from") for result in results))

    def test_complete_page_manifest_reports_internal_gaps_without_retaining_images(self):
        record = compare.source_record({
            "number": "1",
            "page_manifest": [{"page": 1, "url": "https://example.invalid/1.jpg"}, {"page": 3, "url": "https://example.invalid/3.jpg"}],
            "page_manifest_complete": True,
        }, "comick")
        self.assertEqual(record["number"], "1")
        self.assertEqual(record["page_count"], 2)
        self.assertEqual(record["page_manifest"], [1, 3])
        self.assertEqual(compare._manifest_gaps(record), [2])

    def test_chapter_pagination_and_partial_failure_propagate(self):
        from comick_tools.api import ApiError, list_entries

        class FakeApi:
            def __init__(self, fail_on_page=None):
                self.pages = []
                self.fail_on_page = fail_on_page

            def request(self, method, path):
                page = int(path.rsplit("page=", 1)[1].split("&", 1)[0])
                self.pages.append(page)
                if page == self.fail_on_page:
                    raise ApiError(503, "temporary failure")
                count = 100 if page == 1 else 1
                return {"chapters": [{"id": str(index)} for index in range(count)], "total": 101}

        api = FakeApi()
        self.assertEqual(len(list_entries(api, "hid")), 101)
        self.assertEqual(api.pages, [1, 2])
        with self.assertRaises(ApiError):
            list_entries(FakeApi(fail_on_page=2), "hid")

    def test_comick_client_retries_transient_gets_but_not_mutations(self):
        from comick_tools.api import ApiError, Comick

        api = Comick("https://example.invalid", "test-token", 1, 60)
        api._wait_turn = lambda: None
        responses = [
            (503, {"Content-Type": "application/json"}, b'{"message":"temporary"}'),
            (200, {"Content-Type": "application/json"}, b'{"ok":true}'),
        ]
        calls = []

        def send(method, path, body):
            calls.append(method)
            return responses.pop(0)

        api._send = send
        self.assertEqual(api.request("get", "/read"), {"ok": True})
        self.assertEqual(calls, ["GET", "GET"])

        def fail_write(method, path, body):
            calls.append(method)
            return 503, {"Content-Type": "application/json"}, b'{"message":"temporary"}'

        api._send = fail_write
        with self.assertRaises(ApiError):
            api.request("POST", "/write", {})
        self.assertEqual(calls, ["GET", "GET", "POST"])

    def test_json_and_csv_exports_are_written(self):
        with tempfile.TemporaryDirectory() as directory:
            report = compare.write_report(
                "slug", {"title": "Manga"}, {"name": "Manga"},
                [row("comick", "1", "One")],
                [row("comix", "2", "", "", group="Group A")],
                False,
                Path(directory),
            )
            self.assertEqual(report["results"][0]["status"], "incomplete_source")
            self.assertFalse(report["title_match"]["automatically_confirmed"])
            self.assertEqual(report["dashboard"]["comick_chapters"], 1)
            self.assertEqual(len(report["missing_scans_on_comick"]), 1)
            self.assertEqual(report["chapter_records"]["comick"][0]["number"], "1")
            self.assertTrue((Path(directory) / "comparison.json").exists())
            csv_text = (Path(directory) / "comparison.csv").read_text(encoding="utf-8-sig")
            self.assertIn("incomplete_source", csv_text)
            self.assertIn("scan_missing_on_comick", csv_text)


if __name__ == "__main__":
    unittest.main()
