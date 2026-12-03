#!/usr/bin/env python3
"""Linux distribution and package-manager detection."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from typing import Dict, Iterable, List, Optional, Set


MANAGER_COMMANDS = {
    "apt": ("apt-get", "apt"),
    "dnf": ("dnf",),
    "yum": ("yum",),
    "pacman": ("pacman",),
    "zypper": ("zypper",),
}

DISTRO_MANAGERS = {
    "debian": "apt",
    "ubuntu": "apt",
    "linuxmint": "apt",
    "pop": "apt",
    "kali": "apt",
    "raspbian": "apt",
    "fedora": "dnf",
    "rhel": "dnf",
    "centos": "dnf",
    "rocky": "dnf",
    "almalinux": "dnf",
    "arch": "pacman",
    "manjaro": "pacman",
    "endeavouros": "pacman",
    "opensuse": "zypper",
    "opensuse-leap": "zypper",
    "opensuse-tumbleweed": "zypper",
    "sles": "zypper",
}

FALLBACK_RELEASES = {
    "debian_version": "debian",
    "fedora-release": "fedora",
    "arch-release": "arch",
    "SUSE-brand": "opensuse",
}


def parse_os_release(contents: str) -> Dict[str, str]:
    """Parse os-release key/value lines without evaluating shell expressions."""
    values: Dict[str, str] = {}
    for line in contents.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        try:
            parts = shlex.split(value, comments=False, posix=True)
            values[key] = parts[0] if parts else ""
        except ValueError:
            values[key] = value.strip("\"'")
    return values


def detect_distro(
    os_release_text: str,
    release_files: Optional[Iterable[str]] = None,
) -> Dict[str, str]:
    values = parse_os_release(os_release_text)
    distro_id = values.get("ID", "").strip().lower()
    distro_pretty = values.get("PRETTY_NAME", "").strip()
    id_like = values.get("ID_LIKE", "").lower().split()

    if not distro_id:
        present = set(release_files or [])
        for marker, fallback_id in FALLBACK_RELEASES.items():
            if marker in present:
                distro_id = fallback_id
                distro_pretty = fallback_id.capitalize()
                break

    if not distro_id:
        distro_id = "unknown"
    if not distro_pretty:
        distro_pretty = distro_id.capitalize()

    family = next(
        (DISTRO_MANAGERS[item] for item in [distro_id] + id_like if item in DISTRO_MANAGERS),
        "",
    )
    return {
        "distro_id": distro_id,
        "distro_pretty": distro_pretty,
        "manager_family": family,
    }


def _available_managers(which=shutil.which) -> List[str]:
    found = []
    for manager, commands in MANAGER_COMMANDS.items():
        if any(which(command) for command in commands):
            found.append(manager)
    return found


def _sudo_command(uid: Optional[int] = None, which=shutil.which) -> List[str]:
    current_uid = os.getuid() if uid is None else uid
    if current_uid == 0:
        return []
    if which("sudo"):
        return ["sudo"]
    if which("pkexec"):
        return ["pkexec"]
    print(
        "Ostrzeżenie: nie znaleziono sudo ani pkexec. Instalacja bez uprawnień "
        "administratora może się nie powieść.",
        file=sys.stderr,
    )
    return []


def detect_system(
    os_release_path: str = "/etc/os-release",
    root_path: str = "/",
    which=shutil.which,
    uid: Optional[int] = None,
) -> Dict[str, object]:
    try:
        with open(os_release_path, "r", encoding="utf-8") as release_file:
            os_release_text = release_file.read()
    except OSError:
        os_release_text = ""

    release_markers: Set[str] = set()
    for marker in FALLBACK_RELEASES:
        if os.path.exists(os.path.join(root_path, "etc", marker)):
            release_markers.add(marker)

    distro = detect_distro(os_release_text, release_markers)
    available = _available_managers(which)
    family = distro.pop("manager_family")

    # Prefer the distro's manager if installed; otherwise use another
    # detected binary rather than trusting os-release alone.
    manager = family if family in available else (available[0] if available else None)
    if manager == "yum" and "dnf" in available:
        manager = "dnf"

    return {
        "distro_id": distro["distro_id"],
        "distro_pretty": distro["distro_pretty"],
        "manager": manager,
        "sudo_cmd": _sudo_command(uid, which),
    }
