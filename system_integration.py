#!/usr/bin/env python3
"""Install and uninstall dinstall using a narrowly scoped pkexec helper."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional


APPIMAGE_DIR = Path("/opt/dinstall")
NATIVE_DIR = Path("/usr/local/lib/dinstall")
LAUNCHER = Path("/usr/local/bin/dinstall")
DESKTOP_FILE = Path("/usr/share/applications/dinstall.desktop")
ICON_FILE = Path("/usr/share/icons/hicolor/scalable/apps/dinstall.svg")
NATIVE_FILES = (
    "dinstall.py",
    "detect.py",
    "package_manager.py",
    "gui.py",
    "setup_wizard.py",
    "system_integration.py",
    "bundles.json",
    "catalog.json",
)

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">
  <rect x="8" y="8" width="112" height="112" rx="26" fill="#0f172a"/>
  <path d="M32 37h64v10H32zm0 22h42v10H32zm0 22h30v10H32z" fill="#4ade80"/>
  <path d="m81 68 20 20-20 20-7-7 13-13-13-13z" fill="#10b981"/>
</svg>
"""

DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Name=dinstall
GenericName=Package Installer
Comment=Install Linux packages and DevLabOS software bundles
Exec=/usr/local/bin/dinstall --gui
TryExec=/usr/local/bin/dinstall
Icon=dinstall
Terminal=false
Categories=System;PackageManager;
StartupNotify=true
"""


def _atomic_write(path: Path, content: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.chmod(mode)
    os.replace(temporary, path)


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def install_appimage(source: Path) -> None:
    if not source.is_file():
        raise ValueError("The staged AppImage file is missing.")
    APPIMAGE_DIR.mkdir(parents=True, exist_ok=True)
    staged_image = APPIMAGE_DIR / "dinstall.AppImage.tmp"
    shutil.copyfile(source, staged_image)
    staged_image.chmod(0o755)
    os.replace(staged_image, APPIMAGE_DIR / "dinstall.AppImage")
    _install_shared_files(
        "#!/bin/sh\nexec /opt/dinstall/dinstall.AppImage \"$@\"\n"
    )


def install_native(source: Path) -> None:
    if not source.is_dir():
        raise ValueError("The staged native application directory is missing.")
    NATIVE_DIR.mkdir(parents=True, exist_ok=True)
    for filename in NATIVE_FILES:
        source_file = source / filename
        if not source_file.is_file():
            raise ValueError("The staged application is missing {}.".format(filename))
        shutil.copy2(source_file, NATIVE_DIR / filename)
    _install_shared_files(
        "#!/bin/sh\nexec /usr/bin/python3 /usr/local/lib/dinstall/dinstall.py \"$@\"\n"
    )


def _install_shared_files(launcher_contents: str) -> None:
    _atomic_write(LAUNCHER, launcher_contents, 0o755)
    _atomic_write(DESKTOP_FILE, DESKTOP_ENTRY)
    _atomic_write(ICON_FILE, ICON_SVG)


def uninstall() -> None:
    dpkg_query = shutil.which("dpkg-query")
    apt_get = shutil.which("apt-get")
    if dpkg_query and apt_get:
        installed = subprocess.run(
            [dpkg_query, "-W", "-f=${Status}", "dinstall"],
            capture_output=True,
            text=True,
            check=False,
        )
        if installed.returncode == 0 and "install ok installed" in installed.stdout:
            removed = subprocess.run(
                [apt_get, "remove", "-y", "dinstall"],
                capture_output=True,
                text=True,
                check=False,
            )
            if removed.returncode:
                raise RuntimeError(removed.stderr.strip() or "Nie udało się usunąć pakietu dinstall.")
    for path in (LAUNCHER, DESKTOP_FILE, ICON_FILE):
        _remove_path(path)
    for path in (APPIMAGE_DIR, NATIVE_DIR):
        _remove_path(path)


def request(action: str, source: Optional[Path] = None) -> None:
    """Stage input outside a FUSE mount, then request only the named system action."""
    helper = Path(__file__).resolve()
    python = Path("/usr/bin/python3")
    if not python.is_file():
        raise RuntimeError("Nie znaleziono systemowego interpretera /usr/bin/python3.")
    if os.geteuid() == 0:
        command_prefix = [str(python)]
    else:
        pkexec = shutil.which("pkexec")
        if not pkexec:
            raise RuntimeError("Nie znaleziono pkexec; instalacja systemowa wymaga PolicyKit.")
        command_prefix = [pkexec, str(python)]

    with tempfile.TemporaryDirectory(prefix="dinstall-setup-", dir="/tmp") as temporary_dir:
        staging = Path(temporary_dir)
        staged_helper = staging / "install.py"
        shutil.copyfile(helper, staged_helper)
        staged_helper.chmod(0o644)
        command = command_prefix + [str(staged_helper), action]

        if action == "install":
            if source is None:
                raise ValueError("Install source is required.")
            if source.is_file():
                staged_source = staging / "dinstall.AppImage"
                shutil.copyfile(source, staged_source)
                staged_source.chmod(0o644)
            elif source.is_dir():
                staged_source = staging / "native"
                staged_source.mkdir(mode=0o755)
                for filename in NATIVE_FILES:
                    source_file = source / filename
                    if not source_file.is_file():
                        raise ValueError("Install source is missing {}.".format(filename))
                    shutil.copyfile(source_file, staged_source / filename)
            else:
                raise ValueError("Install source does not exist.")
            command.append(str(staged_source))
        elif action != "uninstall":
            raise ValueError("Unsupported system action.")

        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode:
            detail = result.stderr.strip() or result.stdout.strip()
            normalized_detail = detail.lower()
            if any(
                marker in normalized_detail
                for marker in (
                    "no authentication agent",
                    "no polkit agent",
                    "authentication agent is",
                    "no session for cookie",
                )
            ):
                raise RuntimeError(
                    "Nie znaleziono agenta PolicyKit. Uruchom graficzną sesję z aktywnym agentem polkit."
                )
            if result.returncode in (126, 130):
                raise RuntimeError(
                    "Autoryzacja została anulowana. Potwierdź instalację w oknie PolicyKit, aby kontynuować."
                )
            raise RuntimeError(detail or "Operacja systemowa została anulowana lub zakończyła się błędem.")


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("source", nargs="?")
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        parser.error("this helper must be started by pkexec")
    if args.action == "uninstall":
        uninstall()
    else:
        if not args.source:
            parser.error("install requires a staged source")
        source = Path(args.source)
        if source.is_file():
            install_appimage(source)
        else:
            install_native(source)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
