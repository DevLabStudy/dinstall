import subprocess
import unittest
from unittest.mock import patch

from package_manager import PackageManager, parse_search_output


class PackageManagerTests(unittest.TestCase):
    def test_parses_apt_search_and_filters_duplicate_names(self):
        results = parse_search_output(
            "apt",
            "dhcp-client - DHCP client\nkea - DHCP server\ndhcp-client - duplicate\n",
        )
        self.assertEqual([item.name for item in results], ["dhcp-client", "kea"])

    def test_parses_dnf_search_arch_suffix(self):
        results = parse_search_output("dnf", "dhcp-client.x86_64 : DHCP client\n")
        self.assertEqual(results[0].name, "dhcp-client")
        self.assertEqual(results[0].description, "DHCP client")

    def test_parses_pacman_search_description_and_installed_status(self):
        results = parse_search_output(
            "pacman",
            "extra/htop 3.4.1-1 [installed]\n    Interactive process viewer\n",
        )
        self.assertEqual(results[0].name, "htop")
        self.assertTrue(results[0].installed)
        self.assertEqual(results[0].description, "Interactive process viewer")

    def test_parses_zypper_search_table(self):
        results = parse_search_output("zypper", "i | bind | DNS server | package\n  | bind-utils | DNS tools | package\n")
        self.assertEqual([item.name for item in results], ["bind", "bind-utils"])
        self.assertTrue(results[0].installed)

    def test_install_continues_after_package_error(self):
        calls = []

        def fake_runner(command, timeout, capture_output=True):
            calls.append(command)
            if command[0] == "dpkg-query":
                return subprocess.CompletedProcess(command, 1, "", "")
            code = 0 if command[-1] == "curl" else 1
            return subprocess.CompletedProcess(command, code, "", "install failed" if code else "")

        with patch("package_manager.shutil.which", return_value="/usr/bin/apt-cache"):
            manager = PackageManager("apt", runner=fake_runner)
            report = manager.install(["curl", "broken"])

        self.assertEqual(report.installed, ["curl"])
        self.assertEqual(report.errors, ["broken"])
        self.assertEqual(len([call for call in calls if call[0] == "apt-get"]), 2)

    def test_search_filters_case_insensitively_and_marks_installed(self):
        def fake_runner(command, timeout, capture_output=True):
            if command[0] == "apt-cache":
                return subprocess.CompletedProcess(
                    command,
                    0,
                    "dhclient - DHCP client\ncurl - transfer tool\n",
                    "",
                )
            if command[0] == "dpkg-query":
                installed = command[-1] == "dhclient"
                output = "install ok installed" if installed else ""
                return subprocess.CompletedProcess(command, 0 if installed else 1, output, "")
            raise AssertionError("Unexpected command: {}".format(command))

        with patch("package_manager.shutil.which", return_value="/usr/bin/apt-cache"):
            manager = PackageManager("apt", runner=fake_runner)
            results = manager.search("DHCP")

        self.assertEqual([item.name for item in results], ["dhclient"])
        self.assertTrue(results[0].installed)

    def test_rejects_search_option_injection(self):
        with patch("package_manager.shutil.which", return_value="/usr/bin/apt-cache"):
            manager = PackageManager("apt")
            with self.assertRaises(ValueError):
                manager.search("--help")

    def test_remove_uses_native_manager_and_tracks_missing_packages(self):
        calls = []

        def fake_runner(command, timeout, capture_output=True):
            calls.append(command)
            if command[0] == "dpkg-query":
                return subprocess.CompletedProcess(command, 0, "install ok installed", "")
            return subprocess.CompletedProcess(command, 0, "", "")

        with patch("package_manager.shutil.which", return_value="/usr/bin/apt-cache"):
            manager = PackageManager("apt", sudo_cmd=["pkexec"], runner=fake_runner)
            report = manager.remove(["curl", "curl"])

        self.assertEqual(report.installed, ["curl"])
        self.assertEqual(report.errors, [])
        self.assertIn(["pkexec", "apt-get", "remove", "-y", "--", "curl"], calls)


if __name__ == "__main__":
    unittest.main()
