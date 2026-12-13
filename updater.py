#!/usr/bin/env python3
"""Self-update module for dinstall (CLI and GTK 3 GUI)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

GITHUB_RELEASE_URL = "https://api.github.com/repos/DevLabStudy/dinstall/releases/latest"
USER_AGENT = "dinstall-updater"
CACHE_TTL_SECONDS = 6 * 3600
UPDATE_TMP_DIR = Path("/tmp/dinstall-update")


def cache_file_path() -> Path:
    return Path.home() / ".cache" / "dinstall" / "update_check.json"


def parse_version(version_str: str) -> Tuple[int, ...]:
    cleaned = version_str.strip().lstrip("vV")
    parts = []
    for token in cleaned.split("."):
        digits = ""
        for ch in token:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer_version(current: str, latest: str) -> bool:
    return parse_version(latest) > parse_version(current)


@dataclass
class ReleaseInfo:
    tag_name: str
    version: str
    body: str
    html_url: str
    assets: Dict[str, str]
    update_available: bool = False


def detect_install_mode() -> str:
    if os.environ.get("APPIMAGE"):
        return "appimage"
    if Path("/usr/bin/dinstall").exists():
        return "deb"
    if shutil.which("dpkg"):
        try:
            res = subprocess.run(
                ["dpkg", "-s", "dinstall"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            if res.returncode == 0:
                return "deb"
        except (OSError, subprocess.SubprocessError):
            pass
    return "source"


def _load_cached_release(current_version: str) -> Optional[ReleaseInfo]:
    path = cache_file_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        checked_at = float(data.get("checked_at", 0))
        if time.time() - checked_at > CACHE_TTL_SECONDS:
            return None
        tag = str(data.get("tag_name", ""))
        ver = tag.lstrip("vV")
        return ReleaseInfo(
            tag_name=tag,
            version=ver,
            body=str(data.get("body", "")),
            html_url=str(data.get("html_url", "")),
            assets=dict(data.get("assets", {})),
            update_available=is_newer_version(current_version, ver),
        )
    except (OSError, ValueError, TypeError):
        return None


def _save_cached_release(info: ReleaseInfo) -> None:
    path = cache_file_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "checked_at": time.time(),
            "tag_name": info.tag_name,
            "body": info.body,
            "html_url": info.html_url,
            "assets": info.assets,
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        pass


def check_for_update(current_version: str, force: bool = False) -> Optional[ReleaseInfo]:
    if not force:
        cached = _load_cached_release(current_version)
        if cached is not None:
            return cached

    req = urllib.request.Request(
        GITHUB_RELEASE_URL,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None

    tag_name = str(data.get("tag_name", ""))
    if not tag_name:
        return None
    version = tag_name.lstrip("vV")
    assets: Dict[str, str] = {}
    for asset in data.get("assets", []):
        name = asset.get("name")
        url = asset.get("browser_download_url")
        if name and url:
            assets[str(name)] = str(url)

    info = ReleaseInfo(
        tag_name=tag_name,
        version=version,
        body=str(data.get("body") or ""),
        html_url=str(data.get("html_url") or ""),
        assets=assets,
        update_available=is_newer_version(current_version, version),
    )
    _save_cached_release(info)
    return info


def verify_sha256(file_path: Path, checksums_text: str, filename: str) -> bool:
    expected = None
    for line in checksums_text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == filename:
            expected = parts[0].lower()
            break
    if not expected:
        return False

    digest = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower() == expected


def download_file(
    url: str,
    dest_path: Path,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        with dest_path.open("wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if progress_callback:
                    progress_callback(downloaded, total)
    return dest_path


def perform_update(
    info: ReleaseInfo,
    use_pkexec: bool = False,
    progress_callback: Optional[Callable[[int, int], None]] = None,
    log_callback: Optional[Callable[[str], None]] = None,
    restart_appimage: bool = True,
) -> bool:
    mode = detect_install_mode()
    if mode == "source":
        raise RuntimeError(
            "Uruchomiono ze źródeł — zaktualizuj repozytorium przez 'git pull'."
        )

    checksums_url = info.assets.get("SHA256SUMS.txt")
    if not checksums_url:
        raise RuntimeError("Brak pliku SHA256SUMS.txt w wydaniu.")

    UPDATE_TMP_DIR.mkdir(parents=True, exist_ok=True)
    if log_callback:
        log_callback("Pobieranie SHA256SUMS.txt...\n")
    checksums_path = download_file(checksums_url, UPDATE_TMP_DIR / "SHA256SUMS.txt")
    checksums_text = checksums_path.read_text(encoding="utf-8")

    if mode == "deb":
        asset_name = "dinstall_amd64.deb"
        deb_url = info.assets.get(asset_name)
        if not deb_url:
            raise RuntimeError(f"Brak paczki {asset_name} w wydaniu.")
        if log_callback:
            log_callback(f"Pobieranie {asset_name}...\n")
        deb_path = download_file(deb_url, UPDATE_TMP_DIR / asset_name, progress_callback)
        if not verify_sha256(deb_path, checksums_text, asset_name):
            raise RuntimeError("Weryfikacja sumy kontrolnej SHA256 nie powiodła się.")
        if log_callback:
            log_callback("Instalowanie paczki .deb...\n")
        priv = "pkexec" if use_pkexec else "sudo"
        cmd = [priv, "sh", "-c", f"dpkg -i '{deb_path}' && apt-get install -f -y"]
        res = subprocess.run(cmd, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"Instalacja zakończyła się kodem {res.returncode}.")
        return True

    # AppImage mode
    asset_name = "dinstall-x86_64.AppImage"
    appimage_url = info.assets.get(asset_name)
    if not appimage_url:
        raise RuntimeError(f"Brak pliku {asset_name} w wydaniu.")
    target_path = Path(os.environ["APPIMAGE"])
    if log_callback:
        log_callback(f"Pobieranie {asset_name}...\n")
    new_path = download_file(appimage_url, UPDATE_TMP_DIR / asset_name, progress_callback)
    if not verify_sha256(new_path, checksums_text, asset_name):
        raise RuntimeError("Weryfikacja sumy kontrolnej SHA256 nie powiodła się.")
    os.chmod(new_path, 0o755)
    backup_path = target_path.with_suffix(target_path.suffix + ".bak")
    if target_path.exists():
        shutil.copy2(target_path, backup_path)
    try:
        shutil.move(str(new_path), str(target_path))
    except OSError as exc:
        if backup_path.exists():
            shutil.move(str(backup_path), str(target_path))
        raise RuntimeError(f"Nie udało się podmienić AppImage: {exc}") from exc
    if restart_appimage:
        os.execv(str(target_path), [str(target_path)] + os.sys.argv[1:])
    return True
