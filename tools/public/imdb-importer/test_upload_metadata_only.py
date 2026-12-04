import importlib.util
import unittest
from pathlib import Path

UPLOADER = Path(__file__).resolve().parents[1] / "crunchyroll-importer" / "upload_episodes.py"
SPEC = importlib.util.spec_from_file_location("shared_episode_uploader", UPLOADER)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class MetadataOnlyUploadTests(unittest.TestCase):
    def test_episode_without_preview_is_valid(self):
        raw = MODULE.parse_output(
            "Episode 1: (main)\nEnglish Title: Pilot\nDuration: 23:40\nAired: 2012-01-01\nDescription: Episode synopsis\n"
        )[0]
        job, problems = MODULE.validate(raw, Path(__file__).parent / "data")
        self.assertEqual(problems, [])
        self.assertIsNone(job["preview"])


if __name__ == "__main__":
    unittest.main()
