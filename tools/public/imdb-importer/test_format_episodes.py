import unittest

from format_episodes import extract, format_rows


def payload(image_url="https://m.media-amazon.com/images/example.png"):
    return {
        "pageProps": {"contentData": {
            "entityMetadata": {"id": "tt1111111", "titleText": {"text": "Example"}},
            "section": {"episodes": {"items": [{
                "id": "tt2222222", "episode": "1", "titleText": {"text": "Pilot"},
                "image": {"url": image_url},
            }]}}
        }}
    }


class ImdbFormatterTests(unittest.TestCase):
    def test_emits_remote_preview_provenance_for_allowed_https_host(self):
        series_id, title, _, rows = extract(payload())
        output = format_rows(series_id, title, rows)
        self.assertIn("Preview: https://m.media-amazon.com/images/example.png", output)
        self.assertIn("Image Source URL: https://m.media-amazon.com/images/example.png", output)
        self.assertIn("Image Status: remote preview", output)

    def test_rejects_untrusted_image_url_but_keeps_episode(self):
        series_id, title, _, rows = extract(payload("https://example.com/image.png"))
        output = format_rows(series_id, title, rows)
        self.assertNotIn("Preview: https://example.com", output)
        self.assertIn("Image Status: missing URL", output)
        self.assertEqual(len(rows), 1)

    def test_rejects_duplicate_episode_ids(self):
        body = payload()
        body["pageProps"]["contentData"]["section"]["episodes"]["items"].append(
            body["pageProps"]["contentData"]["section"]["episodes"]["items"][0]
        )
        with self.assertRaisesRegex(ValueError, "appears more than once"):
            extract(body)


if __name__ == "__main__":
    unittest.main()
