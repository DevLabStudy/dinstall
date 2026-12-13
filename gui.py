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
from updater import check_for_update, perform_update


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
window, .app-shell, scrolledwindow, viewport, list, stack {
    background-color: #090d16;
    color: #e2e8f0;
}
box, listbox { background-color: transparent; }
.topbar { background-color: #0f172a; border-bottom: 1px solid rgba(148, 163, 184, 0.16); padding: 16px; }
.brand { color: #4ade80; font-size: 19px; font-weight: bold; }
.subtitle, .muted, listbox row .muted, listbox row.installed .muted { color: #94a3b8; }
.sidebar { background-color: #0b1220; border-right: 1px solid rgba(148, 163, 184, 0.12); padding: 16px; }
button {
    background-image: none;
    background-color: #131c2e;
    color: #e2e8f0;
    border: 1px solid rgba(148, 163, 184, 0.24);
    border-radius: 8px;
    padding: 8px 14px;
}
button:hover {
    background-color: #1e293b;
    border-color: #4ade80;
}
.category { background: transparent; color: #cbd5e1; border: 0; border-radius: 8px; padding: 10px 12px; }
.category:hover, .category.active { background-color: #131c2e; color: #4ade80; }
listbox row {
    background-color: #131c2e;
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 10px;
    margin-top: 4px;
    margin-bottom: 8px;
    padding: 0;
    transition: 180ms ease-in-out;
}
listbox row:hover {
    background-color: #19243b;
    border-color: #4ade80;
}
.card { background-color: transparent; padding: 16px; }
.card-title, listbox row .card-title, listbox row.installed .card-title {
    color: #f8fafc;
    font-size: 15px;
    font-weight: bold;
}
.status { color: #4ade80; font-weight: bold; }
.badge {
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: bold;
}
.badge-apt { color: #86efac; background-color: rgba(16, 185, 129, 0.14); border: 1px solid rgba(74, 222, 128, 0.25); }
.badge-bundle { color: #93c5fd; background-color: rgba(59, 130, 246, 0.16); border: 1px solid rgba(96, 165, 250, 0.28); }
.badge-installed { color: #052e16; background-color: #4ade80; }
.action-bar { background-color: #0f172a; border-top: 1px solid rgba(148, 163, 184, 0.16); padding: 16px; }
button.install {
    background-image: none;
    background-color: #10b981;
    color: #052e16;
    border: 0;
    border-radius: 8px;
    font-weight: bold;
    padding: 10px 18px;
}
button.install:hover { background-color: #4ade80; }
button.remove {
    background-image: none;
    background-color: #ef4444;
    color: #ffffff;
    border: 0;
    border-radius: 8px;
    font-weight: bold;
    padding: 10px 18px;
}
button.remove:hover { background-color: #f87171; }
textview, textview text { background-color: #080c14; color: #cbd5e1; font-family: monospace; }
entry, searchentry {
    background-color: #0f172a;
    color: #e2e8f0;
    border: 1px solid rgba(148, 163, 184, 0.24);
    border-radius: 10px;
    padding: 10px 14px;
    min-width: 280px;
}
entry:focus, searchentry:focus {
    border-color: #4ade80;
    box-shadow: 0 0 0 1px #4ade80;
}
.update-banner {
    background-color: #131c2e;
    border: 1px solid #4ade80;
    border-radius: 10px;
    padding: 12px 16px;
    margin: 12px 16px 0 16px;
}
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


def _bundles() -> List[Dict[str, object]]:
    path = Path(__file__).with_name("bundles.json")
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as bundles_file:
        data = json.load(bundles_file)
    if not isinstance(data, list):
        return []
    return data


class DInstallWindow(Gtk.Window):
    def __init__(self, system: Dict[str, object], manager: PackageManager):
        super().__init__(title="dinstall — DevLabOS")
        self.system = system
        self.manager = manager
        self.entries = []
        self.search_results = []
        self.search_loading = False
        self._search_timer = None
        self._search_seq = 0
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
        threading.Thread(target=self._check_updates_bg, daemon=True).start()

    def _load_catalog(self) -> None:
        manager_name = str(self.system.get("manager") or "")
        distro_id = str(self.system.get("distro") or "").casefold()
        self.entries = []
        for entry in _catalog():
            packages = entry["packages"]
            package = packages.get(manager_name) if isinstance(packages, dict) else None
            if package:
                self.entries.append({**entry, "package": package, "packages_list": [package], "is_bundle": False, "installed": False})
        for bundle in _bundles():
            packages = bundle.get("packages")
            if not isinstance(packages, dict):
                continue
            pkg_list = packages.get(distro_id) or packages.get(manager_name) or packages.get("default")
            if isinstance(pkg_list, list) and pkg_list:
                self.entries.append({
                    "id": f"bundle:{bundle['id']}",
                    "name": bundle.get("name", bundle["id"]),
                    "description": bundle.get("description", ""),
                    "category": "bundle",
                    "icon": "package-x-generic",
                    "package": " ".join(str(p) for p in pkg_list),
                    "packages_list": [str(p) for p in pkg_list],
                    "is_bundle": True,
                    "installed": False,
                })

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
        self.search.set_placeholder_text("Szukaj aplikacji, bundli lub pakietów APT…")
        self.search.set_property("secondary-icon-name", "edit-clear-symbolic")
        self.search.connect("icon-release", self._on_search_icon_release)
        self.search.connect("search-changed", self._on_search_changed)
        self.search.connect("changed", self._on_search_changed)
        self.search.connect("activate", self._on_search_activate)
        header.pack_end(self.search, False, False, 0)
        shell.pack_start(header, False, False, 0)

        self._available_update = None
        self.update_revealer = Gtk.Revealer()
        self.update_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        update_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        update_box.get_style_context().add_class("update-banner")
        self.update_label = Gtk.Label(xalign=0)
        self.update_label.get_style_context().add_class("status")
        update_box.pack_start(self.update_label, True, True, 0)
        whats_new_btn = Gtk.Button(label="Co nowego?")
        whats_new_btn.connect("clicked", self._show_release_notes)
        update_box.pack_start(whats_new_btn, False, False, 0)
        self.update_now_btn = Gtk.Button(label="Aktualizuj teraz")
        self.update_now_btn.get_style_context().add_class("install")
        self.update_now_btn.connect("clicked", self._start_self_update)
        update_box.pack_start(self.update_now_btn, False, False, 0)
        self.update_revealer.add(update_box)
        shell.pack_start(self.update_revealer, False, False, 0)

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

    def _on_search_icon_release(self, entry, icon_pos, _event) -> None:
        if icon_pos == Gtk.EntryIconPosition.SECONDARY:
            entry.set_text("")

    def _on_search_changed(self, *_args) -> None:
        if self._search_timer is not None:
            GLib.source_remove(self._search_timer)
            self._search_timer = None
        query = self.search.get_text().strip()
        if not query:
            self._search_seq += 1
            self.search_loading = False
            self.search_results = []
            self._render_cards()
            return
        self._render_cards()
        self._search_timer = GLib.timeout_add(250, self._trigger_apt_search, query)

    def _on_search_activate(self, *_args) -> None:
        if self._search_timer is not None:
            GLib.source_remove(self._search_timer)
            self._search_timer = None
        query = self.search.get_text().strip()
        if query:
            self._trigger_apt_search(query)

    def _trigger_apt_search(self, query: str) -> bool:
        self._search_timer = None
        self._search_seq += 1
        seq = self._search_seq
        self.search_loading = True
        self._render_cards()
        threading.Thread(target=self._run_apt_search, args=(seq, query), daemon=True).start()
        return False

    def _run_apt_search(self, seq: int, query: str) -> None:
        try:
            results = self.manager.search(query)
        except (OSError, RuntimeError, ValueError):
            results = []
        GLib.idle_add(self._apply_apt_search_results, seq, results)

    def _apply_apt_search_results(self, seq: int, results: list) -> bool:
        if seq != self._search_seq:
            return False
        self.search_loading = False
        existing_pkgs = {str(item["package"]) for item in self.entries}
        self.search_results = [
            {
                "id": f"apt:{pkg.name}",
                "name": pkg.name,
                "description": pkg.description or "Pakiet z repozytorium APT",
                "category": "apt",
                "icon": "package-x-generic",
                "package": pkg.name,
                "packages_list": [pkg.name],
                "is_bundle": False,
                "installed": pkg.installed,
            }
            for pkg in results
            if pkg.name not in existing_pkgs
        ]
        self._render_cards()
        return False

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
        items = []
        for item in self.entries:
            if self.category == "installed" and not item["installed"]:
                continue
            if self.category not in ("all", "installed") and item["category"] != self.category:
                continue
            searchable = "{} {} {} {}".format(
                item["name"], item["description"], item["category"], item["package"]
            ).casefold()
            if query and query not in searchable:
                continue
            items.append(item)
        if query:
            for item in self.search_results:
                if self.category == "installed" and not item["installed"]:
                    continue
                items.append(item)

        if query and self.search_loading and not items:
            self._add_info_row("Szukanie...")
            self.listbox.show_all()
            return

        for item in items:
            row = Gtk.ListBoxRow()
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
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
            badges = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            kind_text = "BUNDLE" if item.get("is_bundle") else str(self.system.get("manager", "APT")).upper()
            kind_badge = Gtk.Label(label=f"{kind_text} · {item['package']}", xalign=0)
            kind_badge.get_style_context().add_class("badge")
            kind_badge.get_style_context().add_class("badge-bundle" if item.get("is_bundle") else "badge-apt")
            badges.pack_start(kind_badge, False, False, 0)
            if item["installed"]:
                inst_badge = Gtk.Label(label="ZAINSTALOWANO")
                inst_badge.get_style_context().add_class("badge")
                inst_badge.get_style_context().add_class("badge-installed")
                badges.pack_start(inst_badge, False, False, 0)
            details.pack_start(badges, False, False, 0)
            card.pack_start(details, True, True, 0)
            check = Gtk.CheckButton()
            check.set_active(item["id"] in self.selected)
            check.connect("toggled", self._toggle_item, str(item["id"]))
            card.pack_end(check, False, False, 0)
            row.add(card)
            self.listbox.add(row)

        if query and self.search_loading:
            self._add_info_row("Szukanie...")
        elif not items:
            self._add_info_row("Brak wyników")

        self.listbox.show_all()

    def _add_info_row(self, text: str) -> None:
        row = Gtk.ListBoxRow()
        label = Gtk.Label(label=text, xalign=0.5)
        label.get_style_context().add_class("muted")
        label.set_margin_top(16)
        label.set_margin_bottom(16)
        row.add(label)
        self.listbox.add(row)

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
        all_items = self.entries + self.search_results
        seen = set()
        selected = []
        for item in all_items:
            if item["id"] in self.selected and item["id"] not in seen:
                seen.add(item["id"])
                selected.append(item)
        return selected

    def _update_footer(self) -> None:
        if not hasattr(self, "action_button"):
            return
        selected = self._selected_entries()
        remove_mode = bool(selected) and all(item["installed"] for item in selected)
        ctx = self.action_button.get_style_context()
        if remove_mode:
            ctx.remove_class("install")
            ctx.add_class("remove")
        else:
            ctx.remove_class("remove")
            ctx.add_class("install")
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

    def _check_updates_bg(self) -> None:
        current_version = str(self.system.get("version") or "2.1.0")
        info = check_for_update(current_version, force=False)
        if info and info.update_available:
            GLib.idle_add(self._show_update_banner, info)

    def _show_update_banner(self, info) -> bool:
        self._available_update = info
        self.update_label.set_text(f"Dostępna aktualizacja dinstall v{info.version}")
        self.update_revealer.set_reveal_child(True)
        return False

    def _show_release_notes(self, *_args) -> None:
        if not self._available_update:
            return
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=f"Co nowego w dinstall v{self._available_update.version}",
        )
        dialog.format_secondary_text(self._available_update.body or "Brak dodatkowego opisu zmian.")
        dialog.run()
        dialog.destroy()

    def _start_self_update(self, *_args) -> None:
        if not self._available_update or self.busy:
            return
        self.busy = True
        self.update_now_btn.set_sensitive(False)
        self.log_revealer.set_reveal_child(True)
        self.progress.set_fraction(0)
        GLib.timeout_add(100, self._pulse_progress)
        threading.Thread(target=self._run_self_update, daemon=True).start()

    def _run_self_update(self) -> None:
        try:
            perform_update(
                self._available_update,
                use_pkexec=True,
                log_callback=lambda msg: GLib.idle_add(self._append_log, msg),
            )
            GLib.idle_add(self._append_log, "Aktualizacja zakończona pomyślnie. Uruchom ponownie aplikację.\n")
        except (OSError, RuntimeError, ValueError) as error:
            GLib.idle_add(self._append_log, f"Błąd aktualizacji: {error}\n")
        finally:
            GLib.idle_add(self._finish_self_update)

    def _finish_self_update(self) -> bool:
        self.busy = False
        self.update_now_btn.set_sensitive(True)
        return False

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
        packages = []
        for item in selected:
            packages.extend(item.get("packages_list") or [str(item["package"])])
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
