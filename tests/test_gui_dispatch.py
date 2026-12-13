import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import dinstall


class GuiDispatchTests(unittest.TestCase):
    def setUp(self):
        self.system = {"distro_pretty": "Debian", "manager": "apt"}

    def test_graphical_session_defaults_to_gui(self):
        fake_gui = types.SimpleNamespace(run_gui=lambda _system: 7)
        with patch("dinstall.detect_system", return_value=self.system), patch.dict(
            os.environ, {"DISPLAY": ":1", "WAYLAND_DISPLAY": ""}
        ), patch.dict(sys.modules, {"gui": fake_gui}):
            self.assertEqual(dinstall.main([]), 7)

    def test_headless_session_keeps_tui_default(self):
        with patch("dinstall.detect_system", return_value=self.system), patch(
            "dinstall.select_manager", return_value="apt"
        ), patch("dinstall.create_manager"), patch("dinstall.run_tui") as run_tui, patch.dict(
            os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}
        ):
            self.assertEqual(dinstall.main([]), 0)
        run_tui.assert_called_once()

    def test_cli_flag_keeps_tui_in_graphical_session(self):
        with patch("dinstall.detect_system", return_value=self.system), patch(
            "dinstall.select_manager", return_value="apt"
        ), patch("dinstall.create_manager"), patch("dinstall.run_tui") as run_tui, patch.dict(
            os.environ, {"DISPLAY": ":1"}
        ):
            self.assertEqual(dinstall.main(["--cli"]), 0)
        run_tui.assert_called_once()

    def test_gui_flag_forces_gui(self):
        fake_gui = types.SimpleNamespace(run_gui=lambda _system: 9)
        with patch("dinstall.detect_system", return_value=self.system), patch.dict(
            os.environ, {"DISPLAY": ":1", "WAYLAND_DISPLAY": ""}
        ), patch.dict(sys.modules, {"gui": fake_gui}):
            self.assertEqual(dinstall.main(["--gui"]), 9)

    def test_appimage_first_run_opens_install_wizard(self):
        fake_wizard = types.SimpleNamespace(run_wizard=lambda _image, _system: False)
        with patch("dinstall.detect_system", return_value=self.system), patch(
            "dinstall.Path.exists", return_value=False
        ), patch.dict(
            os.environ, {"APPIMAGE": "/tmp/dinstall.AppImage", "DISPLAY": ":1"}
        ), patch.dict(sys.modules, {"setup_wizard": fake_wizard}):
            self.assertEqual(dinstall.main([]), 0)

    def test_appimage_empty_arguments_default_to_gui(self):
        fake_gui = types.SimpleNamespace(run_gui=lambda _system: 12)
        with patch("dinstall.detect_system", return_value=self.system), patch(
            "dinstall.Path.exists", return_value=True
        ), patch("dinstall.sys.argv", ["dinstall"]), patch.dict(
            os.environ, {"APPIMAGE": "/tmp/dinstall.AppImage", "DISPLAY": ":1"}
        ), patch.dict(sys.modules, {"gui": fake_gui}):
            self.assertEqual(dinstall.main([]), 12)

    def test_portable_option_uses_gui_in_graphical_session(self):
        fake_gui = types.SimpleNamespace(run_gui=lambda _system: 13)
        with patch("dinstall.detect_system", return_value=self.system), patch(
            "dinstall.configure_portable_data_dir"
        ) as configure_data_dir, patch.dict(
            os.environ, {"APPIMAGE": "/tmp/dinstall.AppImage", "DISPLAY": ":1"}
        ), patch.dict(sys.modules, {"gui": fake_gui}):
            self.assertEqual(dinstall.main(["--portable"]), 13)
        configure_data_dir.assert_called_once_with("/tmp/dinstall.AppImage")

    def test_portable_data_dir_uses_directory_next_to_appimage(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {}, clear=True):
            appimage = Path(temporary) / "dinstall.AppImage"
            appimage.touch()
            data_dir = dinstall.configure_portable_data_dir(str(appimage))
            self.assertEqual(data_dir, Path(temporary) / "dinstall-data")
            self.assertEqual(Path(os.environ["DINSTALL_DATA_DIR"]), data_dir)
            self.assertEqual(Path(os.environ["XDG_CONFIG_HOME"]), data_dir / "config")
            self.assertTrue((data_dir / "data").is_dir())
            self.assertTrue((data_dir / "cache").is_dir())

    def test_portable_data_dir_falls_back_to_user_config(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {}, clear=True):
            home = Path(temporary) / "home"
            home.mkdir()
            appimage = Path(temporary) / "readonly" / "dinstall.AppImage"
            appimage.parent.mkdir()
            appimage.touch()
            real_mkstemp = dinstall.tempfile.mkstemp

            def mkstemp(*args, **kwargs):
                if kwargs.get("dir") == str(appimage.parent / "dinstall-data"):
                    raise PermissionError("read-only AppImage directory")
                return real_mkstemp(*args, **kwargs)

            with patch("dinstall.Path.home", return_value=home), patch(
                "dinstall.tempfile.mkstemp", side_effect=mkstemp
            ):
                data_dir = dinstall.configure_portable_data_dir(str(appimage))
            self.assertEqual(data_dir, home / ".config" / "dinstall")

    def test_uninstall_flag_does_not_require_gui_session(self):
        fake_integration = types.SimpleNamespace(request=lambda action: self.assertEqual(action, "uninstall"))
        with patch.dict(sys.modules, {"system_integration": fake_integration}):
            self.assertEqual(dinstall.main(["--uninstall"]), 0)

    def test_version_flag_reports_release_version_without_detecting_system(self):
        with patch("dinstall.detect_system", side_effect=AssertionError("system detection not expected")), patch(
            "sys.stdout"
        ) as stdout:
            with self.assertRaises(SystemExit) as exit_error:
                dinstall.main(["--version"])
        self.assertEqual(exit_error.exception.code, 0)
        stdout.write.assert_called_once_with("dinstall 2.1.1\n")


if __name__ == "__main__":
    unittest.main()
