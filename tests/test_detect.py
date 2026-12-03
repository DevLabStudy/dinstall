import os
import tempfile
import unittest
from pathlib import Path

from detect import detect_distro, detect_system, parse_os_release


class DetectTests(unittest.TestCase):
    def test_debian_like_os_release(self):
        result = detect_distro(
            'ID=linuxmint\nID_LIKE="ubuntu debian"\nPRETTY_NAME="Linux Mint 22"\n'
        )
        self.assertEqual(result["distro_id"], "linuxmint")
        self.assertEqual(result["distro_pretty"], "Linux Mint 22")
        self.assertEqual(result["manager_family"], "apt")

    def test_fedora_like_os_release(self):
        result = detect_distro(
            'ID=fedora\nID_LIKE="rhel centos"\nPRETTY_NAME="Fedora Linux 41"\n'
        )
        self.assertEqual(result["manager_family"], "dnf")
        self.assertEqual(result["distro_pretty"], "Fedora Linux 41")

    def test_unknown_distribution(self):
        result = detect_distro('ID=customlinux\nPRETTY_NAME="Custom Linux"\n')
        self.assertEqual(result["distro_id"], "customlinux")
        self.assertEqual(result["manager_family"], "")

    def test_release_file_fallback_and_binary_validation(self):
        with tempfile.TemporaryDirectory() as root:
            etc = Path(root) / "etc"
            etc.mkdir()
            (etc / "debian_version").write_text("12\n", encoding="utf-8")
            os_release = etc / "os-release"
            os_release.write_text("", encoding="utf-8")

            info = detect_system(
                os_release_path=str(os_release),
                root_path=root,
                which=lambda command: "/usr/bin/apt-get" if command == "apt-get" else None,
                uid=0,
            )

        self.assertEqual(info["distro_id"], "debian")
        self.assertEqual(info["manager"], "apt")
        self.assertEqual(info["sudo_cmd"], [])

    def test_os_release_parser_does_not_evaluate_values(self):
        result = parse_os_release('ID=debian\nNAME="$(touch /tmp/not-run)"\n')
        self.assertEqual(result["NAME"], "$(touch /tmp/not-run)")


if __name__ == "__main__":
    unittest.main()
