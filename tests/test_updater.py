import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import updater


class UpdaterTests(unittest.TestCase):
    def test_semantic_version_comparison(self):
        self.assertTrue(updater.is_newer_version("2.0.6", "2.1.0"))
        self.assertTrue(updater.is_newer_version("2.0.6", "v2.1.0"))
        self.assertFalse(updater.is_newer_version("2.1.0", "2.1.0"))
        self.assertFalse(updater.is_newer_version("2.1.0", "2.0.6"))

    def test_verify_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "dinstall_amd64.deb"
            content = b"dummy deb payload"
            target.write_bytes(content)
            digest = hashlib.sha256(content).hexdigest()
            checksums = f"{digest}  dinstall_amd64.deb\n"
            self.assertTrue(updater.verify_sha256(target, checksums, "dinstall_amd64.deb"))
            self.assertFalse(updater.verify_sha256(target, "0" * 64 + "  dinstall_amd64.deb\n", "dinstall_amd64.deb"))
            self.assertFalse(updater.verify_sha256(target, checksums, "other.deb"))

    def test_check_for_update_uses_api_and_cache(self):
        payload = {
            "tag_name": "v2.1.0",
            "body": "- Nowy system aktualizacji",
            "html_url": "https://github.com/DevLabStudy/dinstall/releases/tag/v2.1.0",
            "assets": [
                {"name": "dinstall_amd64.deb", "browser_download_url": "https://example.com/deb"},
                {"name": "SHA256SUMS.txt", "browser_download_url": "https://example.com/sums"},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache_path = Path(tmp) / "update_check.json"
            fake_resp = io.BytesIO(json.dumps(payload).encode("utf-8"))
            fake_resp.__enter__ = lambda s: s
            fake_resp.__exit__ = lambda s, *args: None

            with patch("updater.cache_file_path", return_value=cache_path), patch(
                "updater.urllib.request.urlopen", return_value=fake_resp
            ) as mock_urlopen:
                info = updater.check_for_update("2.0.6", force=True)
                self.assertIsNotNone(info)
                self.assertTrue(info.update_available)
                self.assertEqual(info.version, "2.1.0")
                self.assertEqual(mock_urlopen.call_count, 1)

                # Second call without force should hit cache
                cached = updater.check_for_update("2.0.6", force=False)
                self.assertIsNotNone(cached)
                self.assertTrue(cached.update_available)
                self.assertEqual(mock_urlopen.call_count, 1)


if __name__ == "__main__":
    unittest.main()
