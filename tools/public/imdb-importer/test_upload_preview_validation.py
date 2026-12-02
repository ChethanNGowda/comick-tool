import importlib.util
import tempfile
import unittest
from pathlib import Path

UPLOADER = Path(__file__).resolve().parents[1] / "crunchyroll-importer" / "upload_episodes.py"
SPEC = importlib.util.spec_from_file_location("catalogdesk_shared_episode_uploader", UPLOADER)
UPLOADER_MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(UPLOADER_MODULE)


class RequiredPreviewValidationTests(unittest.TestCase):
    def test_accepts_a_valid_signature_and_rejects_mismatched_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            valid = Path(folder) / "ok.png"
            valid.write_bytes(b"\x89PNG\r\n\x1a\n")
            invalid = Path(folder) / "bad.png"
            invalid.write_bytes(b"not an image")
            self.assertIsNone(UPLOADER_MODULE.validate_required_preview(valid))
            self.assertIn("invalid PNG image signature", UPLOADER_MODULE.validate_required_preview(invalid))

    def test_rejects_empty_and_oversized_files(self):
        with tempfile.TemporaryDirectory() as folder:
            empty = Path(folder) / "empty.jpg"
            empty.write_bytes(b"")
            large = Path(folder) / "large.jpg"
            with large.open("wb") as handle:
                handle.truncate(20 * 1024 * 1024 + 1)
            self.assertIn("empty", UPLOADER_MODULE.validate_required_preview(empty))
            self.assertIn("20 MB or smaller", UPLOADER_MODULE.validate_required_preview(large))


if __name__ == "__main__":
    unittest.main()
