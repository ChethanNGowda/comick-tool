import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from format_episodes import extract, format_rows, imdb_image_url, main


def payload():
    return {"pageProps": {"contentData": {
        "entityMetadata": {"id": "tt1111111", "titleText": {"text": "Example"}, "primaryImage": {"url": "https://m.media-amazon.com/series.jpg"}},
        "section": {"episodes": {"items": [{
            "id": "tt2222222", "episode": "1", "titleText": {"text": "Pilot"},
            "image": {"url": "https://m.media-amazon.com/images/example.png"},
        }]}}
    }}}


class ImdbFormatterTests(unittest.TestCase):
    def test_extracts_approved_imdb_image_url_only(self):
        self.assertEqual(imdb_image_url("https://m.media-amazon.com/images/example.png"), "https://m.media-amazon.com/images/example.png")
        self.assertEqual(imdb_image_url("https://evil.example.com/images/example.png"), "")
        self.assertEqual(imdb_image_url("http://m.media-amazon.com/images/example.png"), "")

        series_id, title, _, rows = extract(payload())
        output = format_rows(series_id, title, rows)
        self.assertIn("Preview: https://m.media-amazon.com/images/example.png", output)
        self.assertIn("IMDb ID: tt2222222", output)

    def test_no_images_skips_download_and_keeps_url(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input.json"
            output = root / "data" / "output.txt"
            source.write_text(json.dumps(payload()), encoding="utf-8")
            with patch("format_episodes.parse_args", return_value=argparse.Namespace(input=source, output=output, images=False)):
                self.assertEqual(main(), 0)
            self.assertTrue(output.exists())
            self.assertFalse((output.parent / "images").exists())
            saved = output.read_text(encoding="utf-8")
            self.assertIn("English Title: Pilot", saved)
            self.assertIn("Preview: https://m.media-amazon.com/images/example.png", saved)

    def test_downloads_images_when_enabled(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input.json"
            output = root / "data" / "output.txt"
            source.write_text(json.dumps(payload()), encoding="utf-8")
            with (
                patch("format_episodes.parse_args", return_value=argparse.Namespace(input=source, output=output, images=True)),
                patch("format_episodes.fetch", return_value=(b"\x89PNG\r\n\x1a\nfakepng", "image/png")),
            ):
                self.assertEqual(main(), 0)
            image_file = output.parent / "images" / "episode-1.png"
            self.assertTrue(image_file.is_file())
            saved = output.read_text(encoding="utf-8")
            self.assertIn("Preview: images/episode-1.png", saved)

    def test_rejects_duplicate_episode_ids(self):
        body = payload()
        body["pageProps"]["contentData"]["section"]["episodes"]["items"].append(
            body["pageProps"]["contentData"]["section"]["episodes"]["items"][0]
        )
        with self.assertRaisesRegex(ValueError, "appears more than once"):
            extract(body)


if __name__ == "__main__":
    unittest.main()
