#!/usr/bin/env python3
"""Safe CLI adapters for native Linux package managers."""

from __future__ import annotations

import shutil
import subprocess
import re
from dataclasses import dataclass
from typing import Callable, List, Optional


COMMANDS = {
    "apt": "apt-cache",
    "dnf": "dnf",
    "yum": "yum",
    "pacman": "pacman",
    "zypper": "zypper",
}


@dataclass
class PackageResult:
    name: str
    description: str
    installed: bool = False


@dataclass
class InstallReport:
    installed: List[str]
    errors: List[str]
    skipped: List[str]
    interrupted: bool = False


def _run(
    command: List[str],
    timeout: int = 60,
    capture_output: bool = True,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        capture_output=capture_output,
        text=True,
        timeout=timeout,
        check=False,
    )


def parse_search_output(manager: str, output: str) -> List[PackageResult]:
    results: List[PackageResult] = []
    seen = set()

    for raw_line in output.splitlines():
        line = raw_line.strip()
        name = ""
        description = ""
        installed = False

        if manager == "pacman":
            if raw_line[:1].isspace():
                if results and not results[-1].description:
                    results[-1].description = line
                continue
            if "/" not in line:
                continue
            repo_name, _, version = line.partition(" ")
            _, name = repo_name.split("/", 1)
            installed = "[installed" in version
            if name and name not in seen:
                results.append(PackageResult(name, "", installed))
                seen.add(name)
            continue

        if manager == "apt":
            name, separator, description = line.partition(" - ")
            if not separator:
                continue
            name = name.strip()
        elif manager in ("dnf", "yum"):
            if " : " not in line:
                continue
            name, description = line.split(" : ", 1)
            name = re.sub(r"\.(?:x86_64|aarch64|i[3-6]86|noarch|ppc64le|s390x)$", "", name.strip())
            description = description.strip()
        elif manager == "zypper":
            if "|" not in line:
                continue
            columns = [column.strip() for column in line.split("|")]
            if len(columns) < 3 or columns[0] in ("S", "--"):
                continue
            installed = columns[0].lower().startswith("i")
            name = columns[1]
            description = columns[2]
        else:
            continue

        if name and name not in seen:
            results.append(PackageResult(name, description, installed))
            seen.add(name)

    return results


class PackageManager:
    """A single interface for searching, inspecting, and installing packages."""

    def __init__(
        self,
        manager: str,
        sudo_cmd: Optional[List[str]] = None,
        distro_id: str = "",
        runner: Callable = _run,
    ):
        if manager not in COMMANDS:
            raise ValueError("Unsupported package manager: {}".format(manager))
        self.manager = manager
        self.sudo_cmd = sudo_cmd or []
        self.distro_id = distro_id.lower()
        self.runner = runner
        if not shutil.which(COMMANDS[manager]):
            raise RuntimeError("Package-manager command not found: {}".format(COMMANDS[manager]))

    def _installed_query(self, package: str) -> List[str]:
        if self.manager == "apt":
            return ["dpkg-query", "-W", "-f=${Status}", package]
        if self.manager in ("dnf", "yum", "zypper"):
            return ["rpm", "-q", "--", package]
        return ["pacman", "-Q", "--", package]

    def is_installed(self, package: str) -> bool:
        if not package or package.startswith("-") or any(character.isspace() for character in package):
            return False
        query = self._installed_query(package)
        if not shutil.which(query[0]):
            return False
        try:
            result = self.runner(query, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return False
        if result.returncode != 0:
            return False
        return self.manager != "apt" or "install ok installed" in result.stdout

    def search(self, query: str, limit: int = 50) -> List[PackageResult]:
        if not query.strip():
            return []
        if query.lstrip().startswith("-"):
            raise ValueError("Search terms cannot start with a package-manager option.")
        if self.manager == "apt":
            command = ["apt-cache", "search", query]
        elif self.manager in ("dnf", "yum"):
            command = [self.manager, "search", query]
        elif self.manager == "pacman":
            command = ["pacman", "-Ss", query]
        else:
            command = ["zypper", "search", "--details", query]

        result = self.runner(command, timeout=60)
        if result.returncode != 0 and not result.stdout:
            raise RuntimeError(result.stderr.strip() or "Package search failed.")

        packages = parse_search_output(self.manager, result.stdout)
        if limit and limit > 0:
            packages = packages[:limit]
        filtered = []
        needle = query.casefold()
        for package in packages:
            package.installed = package.installed or self.is_installed(package.name)
            if needle in package.name.casefold() or needle in package.description.casefold():
                filtered.append(package)
        return filtered

    def info(self, package: str) -> str:
        if not package or package.startswith("-") or any(character.isspace() for character in package):
            raise ValueError("Invalid package name.")
        if self.manager == "apt":
            command = ["apt-cache", "show", "--", package]
        elif self.manager in ("dnf", "yum"):
            command = [self.manager, "info", package]
        elif self.manager == "pacman":
            command = ["pacman", "-Si", package]
        else:
            command = ["zypper", "info", package]
        result = self.runner(command, timeout=60)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "Package information not found.")
        return result.stdout.strip()

    def _install_command(self, package: str) -> List[str]:
        if self.manager == "apt":
            command = ["apt-get", "install", "-y", "--", package]
        elif self.manager in ("dnf", "yum"):
            command = [self.manager, "install", "-y", package]
        elif self.manager == "pacman":
            command = ["pacman", "-S", "--noconfirm", "--", package]
        else:
            command = ["zypper", "--non-interactive", "install", package]
        return list(self.sudo_cmd) + command

    def install(
        self,
        packages: List[str],
        progress: Optional[Callable[[int, int, str, str], None]] = None,
    ) -> InstallReport:
        report = InstallReport(installed=[], errors=[], skipped=[])
        unique_packages = list(dict.fromkeys(package.strip() for package in packages if package.strip()))

        for index, package in enumerate(unique_packages, 1):
            if package.startswith("-") or any(character.isspace() for character in package):
                report.errors.append(package)
                if progress:
                    progress(index, len(unique_packages), package, "failed (invalid package name)")
                continue
            try:
                if self.is_installed(package):
                    report.skipped.append(package)
                    state = "already installed"
                else:
                    result = self.runner(
                        self._install_command(package),
                        timeout=900,
                        capture_output=False,
                    )
                    if result.returncode == 0:
                        report.installed.append(package)
                        state = "installed"
                    else:
                        report.errors.append(package)
                        state = "failed (exit {})".format(result.returncode)
            except subprocess.TimeoutExpired:
                report.errors.append(package)
                state = "failed (timeout)"
            except OSError as error:
                report.errors.append(package)
                state = "failed ({})".format(error)
            except KeyboardInterrupt:
                report.interrupted = True
                state = "interrupted"
                if progress:
                    progress(index, len(unique_packages), package, state)
                break

            if progress:
                progress(index, len(unique_packages), package, state)

        return report

    def remove(
        self,
        packages: List[str],
        progress: Optional[Callable[[int, int, str, str], None]] = None,
    ) -> InstallReport:
        report = InstallReport(installed=[], errors=[], skipped=[])
        unique_packages = list(dict.fromkeys(package.strip() for package in packages if package.strip()))

        for index, package in enumerate(unique_packages, 1):
            if package.startswith("-") or any(character.isspace() for character in package):
                report.errors.append(package)
                state = "failed (invalid package name)"
            elif not self.is_installed(package):
                report.skipped.append(package)
                state = "not installed"
            else:
                try:
                    if self.manager == "apt":
                        command = ["apt-get", "remove", "-y", "--", package]
                    elif self.manager in ("dnf", "yum"):
                        command = [self.manager, "remove", "-y", package]
                    elif self.manager == "pacman":
                        command = ["pacman", "-Rns", "--noconfirm", "--", package]
                    else:
                        command = ["zypper", "--non-interactive", "remove", package]
                    result = self.runner(list(self.sudo_cmd) + command, timeout=900, capture_output=False)
                    if result.returncode == 0:
                        report.installed.append(package)
                        state = "removed"
                    else:
                        report.errors.append(package)
                        state = "failed (exit {})".format(result.returncode)
                except subprocess.TimeoutExpired:
                    report.errors.append(package)
                    state = "failed (timeout)"
                except OSError as error:
                    report.errors.append(package)
                    state = "failed ({})".format(error)

            if progress:
                progress(index, len(unique_packages), package, state)

        return report
