#!/usr/bin/env python3
"""Cross-distribution package and bundle installer."""

from __future__ import annotations

import argparse
import curses
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

from detect import detect_system
from package_manager import InstallReport, PackageManager, PackageResult

try:
    from rich.console import Console
    from rich.table import Table
except ImportError:
    Console = None
    Table = None


MANAGERS = ("apt", "dnf", "yum", "pacman", "zypper")
VERSION = "2.1.0"


def configure_portable_data_dir(appimage_path: Optional[str]) -> Path:
    """Keep app configuration and cache writes outside the read-only AppImage mount."""
    candidates = []
    if appimage_path:
        candidates.append(Path(appimage_path).expanduser().resolve().parent / "dinstall-data")
    candidates.append(Path.home() / ".config" / "dinstall")

    last_error = None
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            descriptor, probe_path = tempfile.mkstemp(prefix=".dinstall-write-test-", dir=str(candidate))
            os.close(descriptor)
            os.unlink(probe_path)
            for name in ("config", "data", "cache", "state"):
                (candidate / name).mkdir(parents=True, exist_ok=True)
            os.environ["DINSTALL_DATA_DIR"] = str(candidate)
            os.environ["XDG_CONFIG_HOME"] = str(candidate / "config")
            os.environ["XDG_DATA_HOME"] = str(candidate / "data")
            os.environ["XDG_CACHE_HOME"] = str(candidate / "cache")
            os.environ["XDG_STATE_HOME"] = str(candidate / "state")
            return candidate
        except OSError as error:
            last_error = error

    raise OSError("Nie można utworzyć katalogu danych dinstall: {}".format(last_error))


def load_bundles(path: Optional[Path] = None) -> List[Dict[str, object]]:
    data_path = path or Path(__file__).with_name("bundles.json")
    with data_path.open("r", encoding="utf-8") as bundle_file:
        bundles = json.load(bundle_file)
    if not isinstance(bundles, list):
        raise ValueError("bundles.json must contain a list.")
    for bundle in bundles:
        if not all(key in bundle for key in ("id", "name", "description", "packages")):
            raise ValueError("Every bundle needs id, name, description, and packages.")
    return bundles


def bundle_packages(bundle: Dict[str, object], distro_id: str, manager: str) -> List[str]:
    package_map = bundle["packages"]
    if not isinstance(package_map, dict):
        raise ValueError("Bundle package mapping must be an object.")
    if distro_id in package_map:
        return list(package_map[distro_id])

    family_keys = {
        "apt": ("debian", "ubuntu"),
        "dnf": ("fedora", "rhel"),
        "yum": ("fedora", "rhel"),
        "pacman": ("arch",),
        "zypper": ("opensuse",),
    }
    for family in family_keys.get(manager, ()):
        if family in package_map:
            return list(package_map[family])
    return list(package_map.get("default", []))


def display_system(system: Dict[str, object]) -> None:
    manager = system.get("manager") or "nieznany menedżer"
    print("Wykryto: {} ({}).".format(system["distro_pretty"], manager))


def select_manager(system: Dict[str, object]) -> Optional[str]:
    display_system(system)
    manager = system.get("manager")
    answer = input("Zatwierdź [Enter] lub wybierz ręcznie z listy [m]: ").strip().lower()
    if answer != "m":
        return manager if isinstance(manager, str) else None

    print("Dostępne menedżery: " + ", ".join(MANAGERS))
    selected = input("Wpisz menedżer pakietów: ").strip().lower()
    if selected not in MANAGERS:
        print("Nieobsługiwany menedżer pakietów.", file=sys.stderr)
        return None
    return selected


def create_manager(system: Dict[str, object], manager_name: Optional[str] = None) -> PackageManager:
    name = manager_name or system.get("manager")
    if not isinstance(name, str) or name not in MANAGERS:
        raise RuntimeError("Nie wykryto obsługiwanego menedżera pakietów.")
    return PackageManager(
        name,
        sudo_cmd=list(system.get("sudo_cmd", [])),
        distro_id=str(system.get("distro_id", "")),
    )


def print_results(results: List[PackageResult]) -> None:
    if not results:
        print("Brak wyników.")
        return
    if Console and Table:
        table = Table(title="Wyniki wyszukiwania")
        table.add_column("Pakiet", style="cyan")
        table.add_column("Status")
        table.add_column("Opis")
        for package in results:
            table.add_row(
                package.name,
                "[green]zainstalowany[/green]" if package.installed else "nie",
                package.description,
            )
        Console().print(table)
        return
    print("{:<36} {:<12} {}".format("PAKIET", "STATUS", "OPIS"))
    print("-" * 100)
    for package in results:
        status = "zainstalowany" if package.installed else "nie"
        print("{:<36} {:<12} {}".format(package.name[:35], status, package.description))


def print_report(report: InstallReport) -> None:
    if Console:
        console = Console()
        console.print("\n[bold]Raport instalacji:[/bold]")
        console.print("[green]Zainstalowane:[/green] {}".format(", ".join(report.installed) or "brak"))
        console.print("[yellow]Pominięte:[/yellow] {}".format(", ".join(report.skipped) or "brak"))
        console.print("[red]Błędy:[/red] {}".format(", ".join(report.errors) or "brak"))
        if report.interrupted:
            console.print("[yellow]Przerwano; ukończone pakiety pozostają zainstalowane.[/yellow]")
        return
    print("\nRaport instalacji:")
    print("  Zainstalowane: {}".format(", ".join(report.installed) or "brak"))
    print("  Pominięte:     {}".format(", ".join(report.skipped) or "brak"))
    print("  Błędy:         {}".format(", ".join(report.errors) or "brak"))
    if report.interrupted:
        print("  Przerwano przez użytkownika; powyżej podano ukończone pakiety.")


def safe_addstr(screen, y: int, x: int, text: str, attr: int = 0) -> None:
    height, width = screen.getmaxyx()
    if 0 <= y < height and x < width:
        try:
            screen.addnstr(y, x, text, max(0, width - x - 1), attr)
        except curses.error:
            pass


def add_highlighted(screen, y: int, text: str, query: str, attr: int = 0) -> None:
    folded_parts = []
    original_positions = []
    for position, character in enumerate(text):
        folded = character.casefold()
        folded_parts.append(folded)
        original_positions.extend([position] * len(folded))
    folded_text = "".join(folded_parts)
    folded_query = query.casefold()
    match_at = folded_text.find(folded_query) if folded_query else -1
    if match_at < 0:
        safe_addstr(screen, y, 0, text, attr)
        return

    start = original_positions[match_at]
    end = original_positions[match_at + len(folded_query) - 1] + 1
    before = text[:start]
    matched = text[start:end]
    after = text[end:]
    safe_addstr(screen, y, 0, before, attr)
    safe_addstr(screen, y, len(before), matched, attr | curses.A_BOLD | curses.A_UNDERLINE)
    safe_addstr(screen, y, len(before) + len(matched), after, attr)


def prompt_text(screen, label: str) -> str:
    height, width = screen.getmaxyx()
    safe_addstr(screen, height - 2, 0, label[: max(0, width - 2)])
    curses.echo()
    curses.curs_set(1)
    try:
        value = screen.getstr(height - 2, min(len(label), max(0, width - 2)), max(1, width - len(label) - 2))
        return value.decode("utf-8", errors="replace").strip()
    except curses.error:
        return ""
    finally:
        curses.noecho()
        curses.curs_set(0)


def render_bundle_screen(screen, bundles, selected, cursor, system) -> None:
    screen.erase()
    height, width = screen.getmaxyx()
    safe_addstr(screen, 0, 0, "dinstall — {} ({})".format(system["distro_pretty"], system["manager"] or "brak menedżera"), curses.A_BOLD)
    safe_addstr(screen, 1, 0, "↑/↓ nawiguj   spacja zaznacz   Enter instaluj   s wyszukaj   q wyjdź")

    visible_count = max(0, height - 6)
    start = max(0, min(cursor - visible_count + 1, len(bundles) - visible_count))
    for row, index in enumerate(range(start, min(len(bundles), start + visible_count)), start=3):
        bundle = bundles[index]
        marker = "[x]" if bundle["id"] in selected else "[ ]"
        attr = curses.A_REVERSE if index == cursor else curses.A_NORMAL
        safe_addstr(screen, row, 0, "{} {} — {}".format(marker, bundle["name"], bundle["description"]), attr)
    safe_addstr(screen, height - 2, 0, "{} zestawów zaznaczono".format(len(selected)))
    screen.refresh()


def render_search_screen(screen, results, selected, cursor, query) -> None:
    screen.erase()
    height, width = screen.getmaxyx()
    safe_addstr(screen, 0, 0, "Wyszukiwanie: {}".format(query), curses.A_BOLD)
    safe_addstr(screen, 1, 0, "↑/↓ nawiguj   spacja zaznacz   Enter instaluj   s nowe szukanie   q powrót")
    visible_count = max(0, height - 5)
    start = max(0, min(cursor - visible_count + 1, len(results) - visible_count))
    for row, index in enumerate(range(start, min(len(results), start + visible_count)), start=3):
        package = results[index]
        marker = "[x]" if package.name in selected else "[ ]"
        status = "zainstalowany" if package.installed else "nie"
        line = "{} {:<30} {:<13} {}".format(marker, package.name, status, package.description)
        attr = curses.A_REVERSE if index == cursor else curses.A_NORMAL
        add_highlighted(screen, row, line, query, attr)
    safe_addstr(screen, height - 2, 0, "{} pakietów zaznaczono".format(len(selected)))
    screen.refresh()


def install_outside_curses(screen, manager: PackageManager, packages: List[str]) -> InstallReport:
    curses.def_prog_mode()
    curses.endwin()

    def show_progress(index: int, total: int, package: str, state: str) -> None:
        print("[{}/{}] {} — {}".format(index, total, package, state), flush=True)

    try:
        report = manager.install(packages, progress=show_progress)
        print_report(report)
    except KeyboardInterrupt:
        report = InstallReport(installed=[], errors=[], skipped=[], interrupted=True)
        print_report(report)
    input("\nNaciśnij Enter, aby wrócić do menu...")
    curses.reset_prog_mode()
    screen.clear()
    screen.refresh()
    return report


def run_search_ui(screen, manager: PackageManager) -> None:
    query = prompt_text(screen, "Fraza do wyszukania: ")
    if not query:
        return
    try:
        results = manager.search(query)
    except (RuntimeError, OSError, ValueError) as error:
        curses.endwin()
        print("Błąd wyszukiwania: {}".format(error))
        input("Naciśnij Enter, aby wrócić...")
        curses.reset_prog_mode()
        return

    selected = set()
    cursor = 0
    while True:
        render_search_screen(screen, results, selected, cursor, query)
        key = screen.getch()
        if key in (curses.KEY_UP, ord("k")):
            cursor = max(0, cursor - 1)
        elif key in (curses.KEY_DOWN, ord("j")):
            cursor = min(max(0, len(results) - 1), cursor + 1)
        elif key == ord(" "):
            if results:
                name = results[cursor].name
                if name in selected:
                    selected.remove(name)
                else:
                    selected.add(name)
        elif key in (curses.KEY_ENTER, 10, 13):
            if selected:
                ordered_packages = [package.name for package in results if package.name in selected]
                install_outside_curses(screen, manager, ordered_packages)
                return
        elif key == ord("s"):
            return run_search_ui(screen, manager)
        elif key in (ord("q"), 27):
            return


def run_tui(system: Dict[str, object], manager: PackageManager) -> None:
    bundles = load_bundles()

    def menu(screen):
        curses.curs_set(0)
        screen.keypad(True)
        selected = set()
        cursor = 0
        while True:
            render_bundle_screen(screen, bundles, selected, cursor, system)
            key = screen.getch()
            if key in (curses.KEY_UP, ord("k")):
                cursor = max(0, cursor - 1)
            elif key in (curses.KEY_DOWN, ord("j")):
                cursor = min(max(0, len(bundles) - 1), cursor + 1)
            elif key == ord(" "):
                if bundles:
                    bundle_id = bundles[cursor]["id"]
                    if bundle_id in selected:
                        selected.remove(bundle_id)
                    else:
                        selected.add(bundle_id)
            elif key in (curses.KEY_ENTER, 10, 13):
                package_names = []
                by_id = {bundle["id"]: bundle for bundle in bundles}
                for bundle in bundles:
                    bundle_id = bundle["id"]
                    if bundle_id not in selected:
                        continue
                    package_names.extend(
                        bundle_packages(by_id[bundle_id], str(system["distro_id"]), manager.manager)
                    )
                if package_names:
                    install_outside_curses(screen, manager, list(dict.fromkeys(package_names)))
                    selected.clear()
            elif key == ord("s"):
                run_search_ui(screen, manager)
            elif key in (ord("q"), 27):
                return

    curses.wrapper(menu)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dinstall",
        description="Interaktywny instalator pakietów i zestawów dla Linuksa.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--gui", action="store_true", help="uruchom graficzny interfejs GTK")
    mode.add_argument("--cli", "--tui", action="store_true", help="uruchom interfejs tekstowy")
    mode.add_argument("--portable", action="store_true", help="uruchom AppImage bez instalacji systemowej")
    parser.add_argument("--version", action="version", version="dinstall {}".format(VERSION))
    parser.add_argument("--install-wizard", action="store_true", help="uruchom kreator instalacji")
    parser.add_argument("--uninstall", action="store_true", help="usuń instalację systemową dinstall")
    parser.add_argument("--check-update", action="store_true", help="sprawdź dostępność nowej wersji")
    parser.add_argument("--update", action="store_true", help="pobierz i zainstaluj najnowszą wersję")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("detect", help="wykryj dystrybucję i menedżer")
    search_parser = commands.add_parser("search", help="wyszukaj pakiet")
    search_parser.add_argument("query", nargs="+")
    install_parser = commands.add_parser("install", help="zainstaluj pakiety")
    install_parser.add_argument("packages", nargs="+")
    info_parser = commands.add_parser("info", help="pokaż szczegóły pakietu")
    info_parser.add_argument("package")
    args = parser.parse_args(argv)

    if args.check_update:
        from updater import check_for_update

        info = check_for_update(VERSION, force=True)
        if info is None:
            print("dinstall: nie udało się sprawdzić aktualizacji.", file=sys.stderr)
            return 1
        print(f"Aktualna wersja: {VERSION}")
        print(f"Najnowsza wersja: {info.version} ({info.tag_name})")
        if info.update_available:
            print("Dostępna nowa wersja!")
            if info.body:
                print("\nLista zmian:\n" + info.body)
        else:
            print("Używasz najnowszej wersji.")
        return 0

    if args.update:
        from updater import check_for_update, perform_update

        info = check_for_update(VERSION, force=True)
        if info is None:
            print("dinstall: nie udało się sprawdzić aktualizacji.", file=sys.stderr)
            return 1
        if not info.update_available:
            print(f"dinstall {VERSION} jest już aktualny.")
            return 0
        print(f"Aktualizowanie dinstall {VERSION} -> {info.version}...")

        def _cli_progress(downloaded: int, total: int) -> None:
            if total > 0:
                pct = min(100, int(downloaded * 100 / total))
                bar = "#" * (pct // 5) + "-" * (20 - pct // 5)
                print(f"\r[{bar}] {pct}%", end="", flush=True)

        try:
            perform_update(
                info,
                use_pkexec=False,
                progress_callback=_cli_progress,
                log_callback=lambda msg: print(f"\n{msg.strip()}"),
            )
            print("\nAktualizacja zakończona pomyślnie.")
            return 0
        except (OSError, RuntimeError, ValueError) as error:
            print(f"\ndinstall: {error}", file=sys.stderr)
            return 1

    if args.uninstall:
        try:
            from system_integration import request

            request("uninstall")
            print("dinstall został usunięty z systemu.")
            return 0
        except (OSError, RuntimeError, ValueError) as error:
            print("dinstall: {}".format(error), file=sys.stderr)
            return 1

    appimage_path = os.environ.get("APPIMAGE")
    if appimage_path or args.portable:
        try:
            configure_portable_data_dir(appimage_path)
        except OSError as error:
            print("dinstall: {}".format(error), file=sys.stderr)
            return 1

    system = detect_system()
    display_available = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    if args.gui and not display_available:
        print("dinstall: --gui wymaga aktywnej sesji graficznej.", file=sys.stderr)
        return 1
    if args.install_wizard and not display_available:
        print("dinstall: --install-wizard wymaga aktywnej sesji graficznej.", file=sys.stderr)
        return 1
    is_system_installed = Path("/usr/local/bin/dinstall").exists()
    wants_wizard = (
        args.command is None
        and not args.cli
        and not args.portable
        and not is_system_installed
        and (args.install_wizard or (appimage_path and display_available))
    )
    if wants_wizard:
        try:
            from setup_wizard import run_wizard

            if not run_wizard(appimage_path, system):
                return 0
        except (ImportError, RuntimeError, OSError, ValueError) as error:
            print("dinstall: {}".format(error), file=sys.stderr)
            return 1

    default_gui = (
        len(sys.argv) == 1
        and bool(appimage_path)
        and display_available
    )
    if args.command is None and (
        args.gui
        or (args.portable and display_available)
        or default_gui
        or (not args.cli and display_available)
    ):
        try:
            from gui import run_gui

            return run_gui(system)
        except (ImportError, RuntimeError, OSError, ValueError) as error:
            print("dinstall: {}".format(error), file=sys.stderr)
            return 1

    if args.command == "detect":
        display_system(system)
        return 0 if system.get("manager") else 1

    if args.command is not None:
        try:
            manager = create_manager(system)
            if args.command == "search":
                print_results(manager.search(" ".join(args.query)))
                return 0
            if args.command == "info":
                print(manager.info(args.package))
                return 0
            report = manager.install(
                args.packages,
                progress=lambda i, total, name, state: print(
                    "[{}/{}] {} — {}".format(i, total, name, state)
                ),
            )
            print_report(report)
            return 130 if report.interrupted else (1 if report.errors else 0)
        except (RuntimeError, OSError, ValueError) as error:
            print("dinstall: {}".format(error), file=sys.stderr)
            return 1

    try:
        manager_name = select_manager(system)
        if manager_name is None:
            return 1
        manager = create_manager(system, manager_name)
        run_tui(system, manager)
    except KeyboardInterrupt:
        print("\nPrzerwano. Zainstalowane pakiety powyżej pozostają bez zmian.")
        return 130
    except (curses.error, RuntimeError, OSError, ValueError) as error:
        print("dinstall: {}".format(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
