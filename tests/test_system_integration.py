import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import system_integration


class SystemIntegrationTests(unittest.TestCase):
    def test_appimage_install_creates_launcher_desktop_and_icon(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root / "source.AppImage"
            image.write_bytes(b"appimage")
            with patch.object(system_integration, "APPIMAGE_DIR", root / "opt/dinstall"), patch.object(
                system_integration, "LAUNCHER", root / "usr/local/bin/dinstall"
            ), patch.object(
                system_integration, "DESKTOP_FILE", root / "usr/share/applications/dinstall.desktop"
            ), patch.object(
                system_integration, "ICON_FILE", root / "usr/share/icons/dinstall.svg"
            ):
                system_integration.install_appimage(image)
                self.assertEqual((root / "opt/dinstall/dinstall.AppImage").read_bytes(), b"appimage")
                self.assertTrue((root / "opt/dinstall/dinstall.AppImage").stat().st_mode & 0o111)
                self.assertIn("/opt/dinstall/dinstall.AppImage", (root / "usr/local/bin/dinstall").read_text())
                self.assertIn("Exec=/usr/local/bin/dinstall --gui", (root / "usr/share/applications/dinstall.desktop").read_text())
                self.assertIn("#4ade80", (root / "usr/share/icons/dinstall.svg").read_text())

    def test_native_install_copies_only_application_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            for name in system_integration.NATIVE_FILES:
                (source / name).write_text(name, encoding="utf-8")
            (source / "unrelated.txt").write_text("do not install", encoding="utf-8")
            with patch.object(system_integration, "NATIVE_DIR", root / "usr/local/lib/dinstall"), patch.object(
                system_integration, "LAUNCHER", root / "usr/local/bin/dinstall"
            ), patch.object(
                system_integration, "DESKTOP_FILE", root / "usr/share/applications/dinstall.desktop"
            ), patch.object(
                system_integration, "ICON_FILE", root / "usr/share/icons/dinstall.svg"
            ):
                system_integration.install_native(source)
            self.assertTrue((root / "usr/local/lib/dinstall/dinstall.py").is_file())
            self.assertFalse((root / "usr/local/lib/dinstall/unrelated.txt").exists())

    def test_uninstall_removes_only_managed_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            managed = (
                root / "usr/local/bin/dinstall",
                root / "usr/share/applications/dinstall.desktop",
                root / "usr/share/icons/dinstall.svg",
                root / "opt/dinstall/dinstall.AppImage",
                root / "usr/local/lib/dinstall/dinstall.py",
            )
            for path in managed:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("managed", encoding="utf-8")
            unrelated = root / "opt/other-app/keep"
            unrelated.parent.mkdir(parents=True)
            unrelated.write_text("keep", encoding="utf-8")
            patches = [
                patch.object(system_integration, "LAUNCHER", managed[0]),
                patch.object(system_integration, "DESKTOP_FILE", managed[1]),
                patch.object(system_integration, "ICON_FILE", managed[2]),
                patch.object(system_integration, "APPIMAGE_DIR", managed[3].parent),
                patch.object(system_integration, "NATIVE_DIR", managed[4].parent),
                patch("system_integration.shutil.which", return_value=None),
            ]
            for item in patches:
                item.start()
            try:
                system_integration.uninstall()
            finally:
                for item in reversed(patches):
                    item.stop()
            self.assertTrue(unrelated.is_file())
            self.assertFalse(any(path.exists() for path in managed))

    def test_request_stages_appimage_before_pkexec(self):
        with tempfile.TemporaryDirectory() as temporary:
            image = Path(temporary) / "dinstall.AppImage"
            image.write_bytes(b"from fuse mount")
            captured = {}

            def fake_run(command, **_kwargs):
                captured["command"] = command
                staged_image = Path(command[-1])
                captured["image"] = staged_image.read_bytes()
                captured["staged"] = staged_image != image
                return subprocess.CompletedProcess(command, 0, "", "")

            with patch("system_integration.shutil.which", return_value="/usr/bin/pkexec"), patch(
                "system_integration.subprocess.run", side_effect=fake_run
            ), patch("system_integration.os.geteuid", return_value=1000):
                system_integration.request("install", image)
            self.assertTrue(captured["staged"])
            self.assertEqual(captured["image"], b"from fuse mount")
            self.assertEqual(captured["command"][0], "/usr/bin/pkexec")
            self.assertTrue(str(captured["command"][-1]).startswith("/tmp/dinstall-setup-"))

    def test_request_reports_pkexec_cancellation(self):
        result = subprocess.CompletedProcess(["pkexec"], 126, "", "")
        with patch("system_integration.shutil.which", return_value="/usr/bin/pkexec"), patch(
            "system_integration.subprocess.run", return_value=result
        ), patch("system_integration.os.geteuid", return_value=1000):
            with self.assertRaisesRegex(RuntimeError, "Autoryzacja została anulowana"):
                system_integration.request("uninstall")

    def test_request_reports_missing_polkit_agent(self):
        result = subprocess.CompletedProcess(
            ["pkexec"], 1, "", "Error executing command as another user: No authentication agent found."
        )
        with patch("system_integration.shutil.which", return_value="/usr/bin/pkexec"), patch(
            "system_integration.subprocess.run", return_value=result
        ), patch("system_integration.os.geteuid", return_value=1000):
            with self.assertRaisesRegex(RuntimeError, "Nie znaleziono agenta PolicyKit"):
                system_integration.request("uninstall")


if __name__ == "__main__":
    unittest.main()
