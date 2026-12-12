"""Waybar Toolkit — main application entry point."""

from __future__ import annotations

import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from waybar_toolkit.defaults.defaults_window import DefaultAppsWindow  # noqa: E402
from waybar_toolkit.main_window import MainWindow  # noqa: E402
from waybar_toolkit.monitors.monitor_window import MonitorWindow  # noqa: E402
from waybar_toolkit.processes.process_window import ProcessWindow  # noqa: E402
from waybar_toolkit.waybar.waybar_window import WaybarConfigWindow  # noqa: E402

APP_ID = "dev.waybar-toolkit"


class WaybarToolkitApp(Gtk.Application):
    """GTK4 application for Waybar Toolkit."""

    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self._direct_monitor = False
        self._direct_processes = False
        self._direct_waybar = False
        self._direct_defaults = False

        # CLI options
        self.add_main_option(
            "monitors",
            ord("m"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Open Monitor Manager directly",
            None,
        )
        self.add_main_option(
            "processes",
            ord("p"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Open Process Manager directly",
            None,
        )
        self.add_main_option(
            "waybar",
            ord("w"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Open Waybar Config Manager directly",
            None,
        )
        self.add_main_option(
            "defaults",
            ord("d"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Open Default Apps directly",
            None,
        )

    def do_command_line(self, command_line):
        options = command_line.get_options_dict()
        if options.contains("monitors"):
            self._direct_monitor = True
        if options.contains("processes"):
            self._direct_processes = True
        if options.contains("waybar"):
            self._direct_waybar = True
        if options.contains("defaults"):
            self._direct_defaults = True
        self.activate()
        return 0

    def do_activate(self):
        # If already running, present existing window
        win = self.get_active_window()
        if win:
            win.present()
            return

        if self._direct_monitor:
            win = MonitorWindow(self)
        elif self._direct_processes:
            win = ProcessWindow(self)
        elif self._direct_waybar:
            win = WaybarConfigWindow(self)
        elif self._direct_defaults:
            win = DefaultAppsWindow(self)
        else:
            win = MainWindow(self)

        win.present()


def main() -> None:
    app = WaybarToolkitApp()
    app.run(sys.argv)


if __name__ == "__main__":
    main()
