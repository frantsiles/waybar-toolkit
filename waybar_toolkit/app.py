"""Waybar Toolkit — main application entry point."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from waybar_toolkit.i18n import _, set_language  # noqa: E402
from waybar_toolkit.main_window import MainWindow  # noqa: E402
from waybar_toolkit.settings import load_settings  # noqa: E402

APP_ID = "dev.waybar-toolkit"


class WaybarToolkitApp(Gtk.Application):
    """GTK4 application for Waybar Toolkit."""

    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        set_language(load_settings().get("language"))
        # Utility to open on the next activation (None = keep current view)
        self._start: str | None = None

        # CLI options
        self.add_main_option(
            "monitors",
            ord("m"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Monitor Manager directly"),
            None,
        )
        self.add_main_option(
            "processes",
            ord("p"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Process Manager directly"),
            None,
        )
        self.add_main_option(
            "waybar",
            ord("w"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Waybar Config Manager directly"),
            None,
        )
        self.add_main_option(
            "defaults",
            ord("d"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Default Apps directly"),
            None,
        )
        self.add_main_option(
            "keybinds",
            ord("k"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Keybinds directly"),
            None,
        )
        self.add_main_option(
            "system",
            ord("s"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open System (reboot status, disks, updates, services) directly"),
            None,
        )
        self.add_main_option(
            "quick",
            ord("q"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Quick Controls (audio, power profile, night light) directly"),
            None,
        )
        self.add_main_option(
            "hyprsettings",
            ord("H"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Hyprland Settings (gaps, borders, blur, animations) directly"),
            None,
        )
        self.add_main_option(
            "wallpapers",
            ord("B"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Wallpapers (backgrounds via hyprpaper or awww) directly"),
            None,
        )
        self.add_main_option(
            "startup",
            ord("a"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Startup Apps (what Hyprland starts at login) directly"),
            None,
        )
        self.add_main_option(
            "resources",
            ord("r"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Resources (disks, network, GPU, temperatures, battery) directly"),
            None,
        )
        self.add_main_option(
            "network",
            ord("n"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Network & Bluetooth (Wi-Fi, VPN, Bluetooth devices) directly"),
            None,
        )
        self.add_main_option(
            "diagnostics",
            ord("D"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Diagnostics (find and fix common problems) directly"),
            None,
        )
        self.add_main_option(
            "idle",
            ord("i"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Idle & Lock (dim, lock, screen off, suspend times) directly"),
            None,
        )
        self.add_main_option(
            "appearance",
            ord("A"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Appearance (GTK theme, icons, cursor, fonts) directly"),
            None,
        )
        self.add_main_option(
            "settings",
            ord("S"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open Settings (language) directly"),
            None,
        )

    def do_command_line(self, command_line):
        options = command_line.get_options_dict()
        self._start = None
        # Option name == utility key in MainWindow.UTILITIES
        for key in ("monitors", "processes", "waybar", "defaults", "keybinds", "system", "quick", "hyprsettings", "wallpapers", "startup", "resources", "network", "diagnostics", "idle", "appearance", "settings"):
            if options.contains(key):
                self._start = key
                break
        self.activate()
        return 0

    def do_activate(self):
        start, self._start = self._start, None
        win = self.get_active_window()
        if win is None:
            win = MainWindow(self, start=start)
        elif start is not None and isinstance(win, MainWindow):
            # Already running (e.g. a second click in Waybar): navigate the
            # existing window instead of opening another one.
            win.open_utility(start)
        win.present()


def main() -> None:
    app = WaybarToolkitApp()
    app.run(sys.argv)


if __name__ == "__main__":
    main()
