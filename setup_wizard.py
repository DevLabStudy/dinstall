#!/usr/bin/env python3
"""First-run GTK wizard for portable and system-integrated dinstall."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Dict, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

from system_integration import request


VERSION = "2.0.1"
CSS = """
window, .wizard-shell { background-color: #090d16; color: #e2e8f0; }
.hero { background-color: #0f172a; border-bottom: 1px solid rgba(148,163,184,0.15); }
.brand { color: #4ade80; font-size: 24px; font-weight: bold; }
.muted { color: #94a3b8; }
.choice { background-color: #131c2e; border: 1px solid rgba(148,163,184,0.15); border-radius: 12px; padding: 18px; }
.choice:hover { border-color: #4ade80; }
button.primary { background-image: none; background-color: #10b981; color: #052e1b; border: 0; border-radius: 8px; font-weight: bold; padding: 10px 18px; }
button.primary:hover { background-color: #4ade80; }
"""


class SetupWizard(Gtk.Window):
    def __init__(self, appimage: Optional[Path], system: Dict[str, object]):
        super().__init__(title="Pierwsze uruchomienie dinstall")
        self.appimage = appimage
        self.system = system
        self.continue_to_gui = False
        self.busy = False
        self.installed = False
        self.install_mode = Gtk.RadioButton.new_with_label_from_widget(None, "Zainstaluj w systemie (Zalecane)")
        self.portable_mode = Gtk.RadioButton.new_with_label_from_widget(
            self.install_mode, "Uruchom jednorazowo (Tryb Portable)"
        )
        self.install_mode.set_active(True)
        self.install_mode.connect("toggled", self._mode_changed)
        self.portable_mode.connect("toggled", self._mode_changed)
        self.set_default_size(700, 530)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("destroy", self._close)

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.get_style_context().add_class("wizard-shell")
        self.add(root)

        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hero.get_style_context().add_class("hero")
        hero.set_border_width(28)
        logo = Gtk.Label(label="dinstall")
        logo.get_style_context().add_class("brand")
        hero.pack_start(logo, False, False, 0)
        version = Gtk.Label(label="Instalator pakietów DevLabOS  ·  wersja {}".format(VERSION))
        version.get_style_context().add_class("muted")
        hero.pack_start(version, False, False, 0)
        root.pack_start(hero, False, False, 0)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_border_width(26)
        root.pack_start(content, True, True, 0)
        title = Gtk.Label(label="Witaj w dinstall", xalign=0)
        title.get_style_context().add_class("brand")
        content.pack_start(title, False, False, 0)
        description = Gtk.Label(
            label="Wybierz, czy chcesz zintegrować aplikację z systemem, czy uruchomić ją bez instalacji.",
            xalign=0,
        )
        description.set_line_wrap(True)
        description.get_style_context().add_class("muted")
        content.pack_start(description, False, False, 0)

        self.install_card = self._choice_card(
            self.install_mode,
            "Kopiuje aplikację do /opt/dinstall, dodaje skrót menu i ikonę. "
            "Wymaga jednorazowego potwierdzenia administratora.",
        )
        content.pack_start(self.install_card, False, False, 0)
        self.portable_card = self._choice_card(
            self.portable_mode,
            "Uruchamia główne okno bez zapisywania plików systemowych.",
        )
        content.pack_start(self.portable_card, False, False, 0)

        self.progress = Gtk.ProgressBar()
        self.progress.set_no_show_all(True)
        root.pack_start(self.progress, False, False, 0)
        self.step_label = Gtk.Label()
        self.step_label.set_margin_top(8)
        self.step_label.set_margin_bottom(8)
        root.pack_start(self.step_label, False, False, 0)
        self.error_label = Gtk.Label()
        self.error_label.set_line_wrap(True)
        self.error_label.set_margin_start(24)
        self.error_label.set_margin_end(24)
        root.pack_start(self.error_label, False, False, 0)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.set_border_width(20)
        self.cancel_button = Gtk.Button(label="Zamknij")
        self.cancel_button.connect("clicked", self._close)
        actions.pack_start(self.cancel_button, False, False, 0)
        self.continue_button = Gtk.Button(label="Zainstaluj w systemie")
        self.continue_button.get_style_context().add_class("primary")
        self.continue_button.connect("clicked", self._continue)
        actions.pack_end(self.continue_button, False, False, 0)
        root.pack_end(actions, False, False, 0)

    @staticmethod
    def _choice_card(radio, text: str):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.get_style_context().add_class("choice")
        box.pack_start(radio, False, False, 0)
        description = Gtk.Label(label=text, xalign=0)
        description.set_line_wrap(True)
        description.set_margin_start(26)
        description.get_style_context().add_class("muted")
        box.pack_start(description, False, False, 0)
        return box

    def _install(self, *_args) -> None:
        if self.busy:
            return
        self.busy = True
        self.continue_button.set_sensitive(False)
        self.cancel_button.set_sensitive(False)
        self.progress.set_no_show_all(False)
        self.progress.show()
        self.progress.pulse()
        self.step_label.set_text("Kopiowanie plików do katalogu tymczasowego…")
        GLib.timeout_add(100, self._pulse)
        source = self.appimage or Path(__file__).resolve().parent
        threading.Thread(target=self._install_worker, args=(source,), daemon=True).start()

    def _install_worker(self, source: Path) -> None:
        try:
            GLib.idle_add(self.step_label.set_text, "Oczekiwanie na potwierdzenie uprawnień…")
            request("install", source)
            GLib.idle_add(self._installed)
        except (OSError, RuntimeError, ValueError) as error:
            GLib.idle_add(self._install_failed, str(error))

    def _pulse(self) -> bool:
        if self.busy:
            self.progress.pulse()
            return True
        return False

    def _installed(self) -> bool:
        self.busy = False
        self.installed = True
        self.progress.set_fraction(1.0)
        self.step_label.set_text(
            "✓ Kopiowanie plików\n✓ Rejestracja ikony i skrótu w menu\n✓ Weryfikacja uprawnień"
        )
        self.cancel_button.set_sensitive(True)
        self.continue_button.set_label("Uruchom dinstall teraz")
        self.continue_button.set_sensitive(True)
        return False

    def _install_failed(self, message: str) -> bool:
        self.busy = False
        self.progress.hide()
        self.step_label.set_text("")
        self.error_label.set_text("Nie udało się zainstalować dinstall.\n{}".format(message))
        self.continue_button.set_sensitive(True)
        self.cancel_button.set_sensitive(True)
        return False

    def _mode_changed(self, *_args) -> None:
        if self.busy or self.installed:
            return
        label = "Uruchom jednorazowo" if self.portable_mode.get_active() else "Zainstaluj w systemie"
        self.continue_button.set_label(label)

    def _continue(self, *_args) -> None:
        if self.installed or self.portable_mode.get_active():
            self._run_portable()
        else:
            self._install()

    def _run_portable(self, *_args) -> None:
        self.continue_to_gui = True
        Gtk.main_quit()

    def _close(self, *_args) -> None:
        if Gtk.main_level():
            Gtk.main_quit()


def run_wizard(appimage: Optional[str], system: Dict[str, object]) -> bool:
    window = SetupWizard(Path(appimage) if appimage else None, system)
    window.show_all()
    window.progress.hide()
    Gtk.main()
    window.destroy()
    return window.continue_to_gui
