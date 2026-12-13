import os
import sys
import types
import unittest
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
        stdout.write.assert_called_once_with("dinstall 2.0.1\n")


if __name__ == "__main__":
    unittest.main()
