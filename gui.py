#!/usr/bin/env python3
"""GTK 3 desktop interface for dinstall."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Dict, List

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from package_manager import InstallReport, PackageManager
from system_integration import request as request_system_action


CATEGORIES = [
    ("all", "Wszystkie"),
    ("system", "Narzędzia systemowe"),
    ("network", "Sieć i Homelab"),
    ("development", "Programowanie"),
    ("multimedia", "Multimedia"),
    ("internet", "Internet"),
    ("installed", "Zainstalowane"),
]

CSS = """
window, .app-shell { background-color: #090d16; color: #e2e8f0; }
.topbar { background-color: #0f172a; border-bottom: 1px solid rgba(148,163,184,0.15); }
.brand { color: #4ade80; font-size: 19px; font-weight: bold; }
.subtitle, .muted { color: #94a3b8; }
.sidebar { background-color: #0b1220; border-right: 1px solid rgba(148,163,184,0.12); }
.category { background: transparent; color: #cbd5e1; border: 0; border-radius: 8px; padding: 10px 12px; }
.category:hover, .category.active { background-color: #131c2e; color: #4ade80; }
.card { background-color: #131c2e; border: 1px solid rgba(148,163,184,0.15); border-radius: 12px; transition: 180ms ease-in-out; }
.card:hover { border-color: #4ade80; background-color: #172338; }
.card-title { color: #f1f5f9; font-size: 15px; font-weight: bold; }
.status { color: #4ade80; }
.chip { color: #86efac; background-color: rgba(16,185,129,0.12); border-radius: 12px; padding: 3px 8px; }
.action-bar { background-color: #0f172a; border-top: 1px solid rgba(148,163,184,0.15); }
button.install { background-image: none; background-color: #10b981; color: #052e1b; border: 0; border-radius: 8px; font-weight: bold; padding: 9px 16px; }
button.install:hover { background-color: #4ade80; }
textview, textview text { background-color: #080c14; color: #cbd5e1; font-family: monospace; }
entry { background-color: #131c2e; color: #e2e8f0; border: 1px solid rgba(148,163,184,0.2); border-radius: 8px; }
"""


def _catalog() -> List[Dict[str, object]]:
    path = Path(__file__).with_name("catalog.json")
    with path.open("r", encoding="utf-8") as catalog_file:
        data = json.load(catalog_file)
    if not isinstance(data, list):
        raise ValueError("catalog.json must contain a list.")
    for item in data:
        if not all(key in item for key in ("id", "name", "description", "category", "packages")):
            raise ValueError("Every catalog entry needs id, name, description, category, and packages.")
    return data


class DInstallWindow(Gtk.Window):
    def __init__(self, system: Dict[str, object], manager: PackageManager):
        super().__init__(title="dinstall — DevLabOS")
        self.system = system
        self.manager = manager
        self.entries = []
        self.selected = set()
        self.category = "all"
        self.busy = False
        self.set_default_size(1100, 740)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("destroy", Gtk.main_quit)
        self._load_catalog()
        self._build_ui()
        self._render_cards()
        threading.Thread(target=self._refresh_installed, daemon=True).start()

    def _load_catalog(self) -> None:
        manager_name = str(self.system.get("manager") or "")
        self.entries = []
        for entry in _catalog():
            packages = entry["packages"]
            package = packages.get(manager_name) if isinstance(packages, dict) else None
            if package:
                self.entries.append({**entry, "package": package, "installed": False})

    def _build_ui(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        shell.get_style_context().add_class("app-shell")
        self.add(shell)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        header.get_style_context().add_class("topbar")
        header.set_border_width(18)
        brand = Gtk.Label(label="dinstall")
        brand.get_style_context().add_class("brand")
        header.pack_start(brand, False, False, 0)
        subtitle = Gtk.Label(label="DevLabOS  ·  {}".format(self.system.get("distro_pretty", "Linux")))
        subtitle.get_style_context().add_class("subtitle")
        header.pack_start(subtitle, False, False, 0)
        settings_button = Gtk.Button(label="Ustawienia")
        settings_button.connect("clicked", self._uninstall_self)
        header.pack_end(settings_button, False, False, 0)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Szukaj aplikacji lub opisu…")
        self.search.connect("search-changed", lambda *_: self._render_cards())
        header.pack_end(self.search, False, False, 0)
        shell.pack_start(header, False, False, 0)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        shell.pack_start(body, True, True, 0)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        sidebar.get_style_context().add_class("sidebar")
        sidebar.set_border_width(14)
        sidebar.set_size_request(215, -1)
        body.pack_start(sidebar, False, False, 0)
        self.category_buttons = {}
        for key, title in CATEGORIES:
            button = Gtk.Button()
            button_label = Gtk.Label(label=title, xalign=0)
            button.add(button_label)
            button.get_style_context().add_class("category")
            button.connect("clicked", self._change_category, key)
            if key == self.category:
                button.get_style_context().add_class("active")
            self.category_buttons[key] = button
            sidebar.pack_start(button, False, False, 0)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content.set_border_width(22)
        body.pack_start(content, True, True, 0)
        self.heading = Gtk.Label(xalign=0)
        self.heading.get_style_context().add_class("card-title")
        content.pack_start(self.heading, False, False, 0)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(180)
        self.listboxes = {}
        for key, _title in CATEGORIES:
            scroller = Gtk.ScrolledWindow()
            scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            listbox = Gtk.ListBox()
            listbox.set_selection_mode(Gtk.SelectionMode.NONE)
            listbox.set_margin_top(14)
            scroller.add(listbox)
            self.stack.add_named(scroller, key)
            self.listboxes[key] = listbox
        content.pack_start(self.stack, True, True, 0)

        self.log_revealer = Gtk.Revealer()
        self.log_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_UP)
        log_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        log_box.set_border_width(12)
        self.progress = Gtk.ProgressBar()
        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_size_request(-1, 150)
        log_scroll.add(self.log_view)
        log_box.pack_start(self.progress, False, False, 0)
        log_box.pack_start(log_scroll, True, True, 0)
        self.log_revealer.add(log_box)
        shell.pack_start(self.log_revealer, False, False, 0)

        self.status_revealer = Gtk.Revealer()
        self.status_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.status_label = Gtk.Label()
        self.status_label.set_margin_top(8)
        self.status_label.set_margin_bottom(8)
        self.status_revealer.add(self.status_label)
        shell.pack_start(self.status_revealer, False, False, 0)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        footer.get_style_context().add_class("action-bar")
        footer.set_border_width(14)
        self.selection_label = Gtk.Label(xalign=0)
        footer.pack_start(self.selection_label, True, True, 0)
        clear_button = Gtk.Button(label="Wyczyść wybór")
        clear_button.connect("clicked", self._clear_selection)
        footer.pack_start(clear_button, False, False, 0)
        logs_button = Gtk.Button(label="Logi")
        logs_button.connect("clicked", lambda *_: self.log_revealer.set_reveal_child(
            not self.log_revealer.get_reveal_child()
        ))
        footer.pack_start(logs_button, False, False, 0)
        self.action_button = Gtk.Button()
        self.action_button.get_style_context().add_class("install")
        self.action_button.connect("clicked", self._run_action)
        footer.pack_start(self.action_button, False, False, 0)
        shell.pack_end(footer, False, False, 0)
        self._update_footer()

    def _change_category(self, _button, key: str) -> None:
        self.category = key
        for category, button in self.category_buttons.items():
            context = button.get_style_context()
            if category == key:
                context.add_class("active")
            else:
                context.remove_class("active")
        self._render_cards()

    def _render_cards(self) -> None:
        self.listbox = self.listboxes[self.category]
        self.stack.set_visible_child_name(self.category)
        for child in self.listbox.get_children():
            self.listbox.remove(child)
        query = self.search.get_text().casefold().strip() if hasattr(self, "search") else ""
        names = dict(CATEGORIES)
        self.heading.set_text(names.get(self.category, "Wszystkie aplikacje"))
        for item in self.entries:
            if self.category == "installed" and not item["installed"]:
                continue
            if self.category not in ("all", "installed") and item["category"] != self.category:
                continue
            searchable = "{} {} {}".format(item["name"], item["description"], item["package"]).casefold()
            if query and query not in searchable:
                continue
            row = Gtk.ListBoxRow()
            row.set_margin_top(4)
            row.set_margin_bottom(10)
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
            card.set_border_width(14)
            card.get_style_context().add_class("card")
            icon = Gtk.Image.new_from_icon_name(
                str(item.get("icon", "application-x-executable")), Gtk.IconSize.DIALOG
            )
            card.pack_start(icon, False, False, 0)
            details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            title = Gtk.Label(label=str(item["name"]), xalign=0)
            title.get_style_context().add_class("card-title")
            description = Gtk.Label(label=str(item["description"]), xalign=0)
            description.get_style_context().add_class("muted")
            description.set_line_wrap(True)
            details.pack_start(title, False, False, 0)
            details.pack_start(description, False, False, 0)
            metadata = Gtk.Label(label="{}  ·  {}".format(item["package"], str(self.system.get("manager", "APT")).upper()), xalign=0)
            metadata.get_style_context().add_class("chip")
            details.pack_start(metadata, False, False, 0)
            card.pack_start(details, True, True, 0)
            status = Gtk.Label(label="Zainstalowano" if item["installed"] else "Dostępny")
            status.get_style_context().add_class("status" if item["installed"] else "muted")
            card.pack_start(status, False, False, 0)
            check = Gtk.CheckButton()
            check.set_active(item["id"] in self.selected)
            check.connect("toggled", self._toggle_item, str(item["id"]))
            card.pack_end(check, False, False, 0)
            row.add(card)
            self.listbox.add(row)
        self.listbox.show_all()

    def _toggle_item(self, button, item_id: str) -> None:
        if button.get_active():
            self.selected.add(item_id)
        else:
            self.selected.discard(item_id)
        self._update_footer()

    def _clear_selection(self, *_args) -> None:
        self.selected.clear()
        self._render_cards()
        self._update_footer()

    def _selected_entries(self):
        return [item for item in self.entries if item["id"] in self.selected]

    def _update_footer(self) -> None:
        if not hasattr(self, "action_button"):
            return
        selected = self._selected_entries()
        remove_mode = bool(selected) and all(item["installed"] for item in selected)
        self.selection_label.set_text("{} wybranych".format(len(selected)))
        self.action_button.set_label(
            "{} wybrane ({})".format("Usuń" if remove_mode else "Zainstaluj", len(selected))
        )
        self.action_button.set_sensitive(bool(selected) and not self.busy)

    def _append_log(self, text: str) -> None:
        buffer = self.log_view.get_buffer()
        buffer.insert(buffer.get_end_iter(), text)
        mark = buffer.create_mark(None, buffer.get_end_iter(), False)
        self.log_view.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)

    def _refresh_installed(self) -> None:
        for item in self.entries:
            try:
                installed = self.manager.is_installed(str(item["package"]))
            except (OSError, RuntimeError, ValueError) as error:
                GLib.idle_add(self._append_log, "Nie udało się sprawdzić {}: {}\n".format(item["package"], error))
                continue
            item["installed"] = installed
            GLib.idle_add(self._refresh_card_state)

    def _refresh_card_state(self) -> bool:
        self._render_cards()
        self._update_footer()
        return False

    def _run_action(self, *_args) -> None:
        selected = self._selected_entries()
        if not selected or self.busy:
            return
        remove_mode = all(item["installed"] for item in selected)
        packages = [str(item["package"]) for item in selected]
        self.busy = True
        self._update_footer()
        self.log_revealer.set_reveal_child(True)
        self.progress.set_fraction(0)
        self.progress.pulse()
        GLib.timeout_add(100, self._pulse_progress)
        threading.Thread(target=self._perform_operation, args=(packages, remove_mode), daemon=True).start()

    def _pulse_progress(self) -> bool:
        if self.busy:
            self.progress.pulse()
            return True
        self.progress.set_fraction(1)
        return False

    def _perform_operation(self, packages: List[str], remove_mode: bool) -> None:
        try:
            if not remove_mode and self.manager.manager == "apt":
                self._log("Aktualizuję indeksy APT…\n")
                result = self.manager.runner(
                    list(self.manager.sudo_cmd) + ["apt-get", "update"],
                    timeout=900,
                    capture_output=False,
                )
                if result.returncode != 0:
                    raise RuntimeError("apt-get update zakończył się kodem {}.".format(result.returncode))
            callback = lambda i, total, name, state: self._log(
                "[{}/{}] {} — {}\n".format(i, total, name, state)
            )
            report = self.manager.remove(packages, progress=callback) if remove_mode else self.manager.install(
                packages, progress=callback
            )
            success = not report.errors and not report.interrupted
            text = "Operacja zakończona pomyślnie." if success else "Operacja zakończona z błędami."
            GLib.idle_add(self._operation_finished, report, remove_mode, text)
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
            self._log("Błąd: {}\n".format(error))
            GLib.idle_add(self._operation_failed, str(error))

    def _log(self, text: str) -> None:
        GLib.idle_add(self._append_log, text)

    def _operation_finished(self, report: InstallReport, remove_mode: bool, message: str) -> bool:
        self.busy = False
        if remove_mode:
            changed = set(report.installed)
            for item in self.entries:
                if item["package"] in changed:
                    item["installed"] = False
        else:
            changed = set(report.installed)
            for item in self.entries:
                if item["package"] in changed:
                    item["installed"] = True
        self._show_status(message if not report.errors else "{} Błędy: {}".format(
            message, ", ".join(report.errors)
        ))
        self._refresh_card_state()
        return False

    def _operation_failed(self, message: str) -> bool:
        self.busy = False
        self._show_status("Nie udało się wykonać operacji: {}".format(message))
        self._update_footer()
        return False

    def _show_status(self, message: str) -> None:
        self.status_label.set_text(message)
        self.status_revealer.set_reveal_child(True)
        GLib.timeout_add_seconds(6, lambda: self.status_revealer.set_reveal_child(False) or False)

    def _uninstall_self(self, *_args) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Odinstalować dinstall z systemu?",
        )
        dialog.format_secondary_text("Usunięte zostaną pliki /opt/dinstall lub /usr/local/lib/dinstall oraz skróty.")
        response = dialog.run()
        dialog.destroy()
        if response != Gtk.ResponseType.YES:
            return
        self.busy = True
        self._update_footer()
        threading.Thread(target=self._uninstall_worker, daemon=True).start()

    def _uninstall_worker(self) -> None:
        try:
            request_system_action("uninstall")
            GLib.idle_add(self._uninstall_finished, None)
        except (OSError, RuntimeError, ValueError) as error:
            GLib.idle_add(self._uninstall_finished, str(error))

    def _uninstall_finished(self, error) -> bool:
        self.busy = False
        if error:
            self._show_status("Nie udało się odinstalować dinstall: {}".format(error))
        else:
            self._show_status("dinstall usunięto z systemu. Zamknij okno, aby zakończyć.")
        self._update_footer()
        return False


def run_gui(system: Dict[str, object]) -> int:
    if not system.get("manager"):
        raise RuntimeError("Nie wykryto obsługiwanego menedżera pakietów.")
    if os.getuid() != 0:
        pkexec = shutil.which("pkexec")
        if not pkexec:
            raise RuntimeError("GUI wymaga pkexec do uzyskania uprawnień administratora.")
        sudo_cmd = [pkexec]
    else:
        sudo_cmd = []
    manager = PackageManager(
        str(system["manager"]),
        sudo_cmd=sudo_cmd,
        distro_id=str(system.get("distro_id", "")),
    )
    manager.runner = _gui_runner
    window = DInstallWindow(system, manager)
    _set_active_window(window)
    window.show_all()
    Gtk.main()
    return 0


def _gui_runner(command, timeout=60, capture_output=True):
    if capture_output:
        return subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )

    process = subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
    )
    timed_out = threading.Event()

    def terminate():
        if process.poll() is None:
            timed_out.set()
            process.kill()

    timer = threading.Timer(timeout, terminate)
    timer.daemon = True
    timer.start()
    output = []
    try:
        if process.stdout is not None:
            for line in process.stdout:
                output.append(line)
                GLib.idle_add(_append_to_active_window, line)
        return_code = process.wait()
    finally:
        timer.cancel()
    if timed_out.is_set():
        raise subprocess.TimeoutExpired(command, timeout)
    return subprocess.CompletedProcess(command, return_code, "".join(output), "")


_active_window = None


def _append_to_active_window(text: str) -> bool:
    if _active_window is not None:
        _active_window._append_log(text)
    return False


def _set_active_window(window) -> None:
    global _active_window
    _active_window = window
