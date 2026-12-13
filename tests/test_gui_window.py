import threading
import unittest
from unittest.mock import patch

import gui


class GuiWindowTests(unittest.TestCase):
    def test_window_initializes_with_listbox_rows_under_xvfb(self):
        manager = type("Manager", (), {"manager": "apt"})()
        system = {"distro_pretty": "Debian", "manager": "apt"}

        with patch.object(threading.Thread, "start"), patch.object(gui.Gtk, "main_quit"):
            window = gui.DInstallWindow(system, manager)
            try:
                self.assertEqual(set(window.listboxes), {key for key, _ in gui.CATEGORIES})
                self.assertTrue(any(listbox.get_children() for listbox in window.listboxes.values()))
            finally:
                window.destroy()


if __name__ == "__main__":
    unittest.main()
