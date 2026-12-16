"""Main window: the utility hub plus in-place navigation to each utility.

Utilities open inside this same window (a Gtk.Stack) instead of spawning
new windows. A "Back" button, Escape or Alt+Left returns to the hub.
"""

from __future__ import annotations

from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from waybar_toolkit.defaults.defaults_window import DefaultAppsPage  # noqa: E402
from waybar_toolkit.keybinds.keybinds_window import KeybindsPage  # noqa: E402
from waybar_toolkit.system.system_window import SystemPage  # noqa: E402
from waybar_toolkit.quick.quick_window import QuickControlsPage  # noqa: E402
from waybar_toolkit.hyprsettings.hyprsettings_window import HyprSettingsPage  # noqa: E402
from waybar_toolkit.appearance.appearance_window import AppearancePage  # noqa: E402
from waybar_toolkit.idle.idle_window import IdleLockPage  # noqa: E402
from waybar_toolkit.diagnostics.diagnostics_window import DiagnosticsPage  # noqa: E402
from waybar_toolkit.network.network_window import NetworkPage  # noqa: E402
from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.preferences.preferences_window import PreferencesPage  # noqa: E402
from waybar_toolkit.startup.startup_window import StartupPage  # noqa: E402
from waybar_toolkit.utils.page import install_css  # noqa: E402
from waybar_toolkit.wallpapers.wallpapers_window import WallpapersPage  # noqa: E402
from waybar_toolkit.monitors.monitor_window import MonitorPage  # noqa: E402
from waybar_toolkit.processes.process_window import ProcessPage  # noqa: E402
from waybar_toolkit.resources.resources_window import ResourcesPage  # noqa: E402
from waybar_toolkit.waybar.waybar_window import WaybarConfigPage  # noqa: E402

CSS_HUB = """
.hub-window {
    background-color: @window_bg_color;
    color: @window_fg_color;
}
.hub-title {
    font-size: 18px;
    font-weight: bold;
    color: @window_fg_color;
    margin-bottom: 8px;
}
.hub-subtitle {
    font-size: 12px;
    color: alpha(@window_fg_color, 0.55);
    margin-bottom: 16px;
}
.utility-button {
    padding: 16px 24px;
    border-radius: 12px;
    background-color: @card_bg_color;
    min-width: 140px;
    min-height: 100px;
}
.utility-button:hover {
    background-color: lighter(@card_bg_color);
}
.utility-icon {
    font-size: 32px;
    margin-bottom: 8px;
}
.utility-label {
    font-size: 13px;
    color: @window_fg_color;
}
.utility-desc {
    font-size: 10px;
    color: alpha(@window_fg_color, 0.55);
}
.nav-bar {
    padding: 6px 8px;
    border-bottom: 1px solid alpha(@window_fg_color, 0.08);
}
.nav-title {
    font-weight: bold;
    font-size: 13px;
}
"""

HUB = "hub"
PAGE = "page"
TRANSITION_MS = 180


@dataclass(frozen=True)
class Utility:
    key: str
    icon: str
    label: str
    description: str
    page: type[Gtk.Widget]


UTILITIES: tuple[Utility, ...] = (
    Utility("monitors", "🖥", N_("Monitors"), N_("View, identify & arrange displays"), MonitorPage),
    Utility("processes", "📊", N_("Processes"), N_("View & manage running processes"), ProcessPage),
    Utility("resources", "📈", N_("Resources"), N_("Disks, network, GPU, temperatures and battery"), ResourcesPage),
    Utility("network", "📶", N_("Network & Bluetooth"), N_("Wi-Fi networks, VPN and Bluetooth devices"), NetworkPage),
    Utility("waybar", "📦", N_("Waybar"), N_("Visual editor for waybar config"), WaybarConfigPage),
    Utility("defaults", "🧩", N_("Default Apps"), N_("Choose which app opens what"), DefaultAppsPage),
    Utility("keybinds", "⌨", N_("Keybinds"), N_("Search your Hyprland shortcuts"), KeybindsPage),
    Utility("diagnostics", "🩺", N_("Diagnostics"), N_("Find and fix common problems"), DiagnosticsPage),
    Utility("system", "🛠", N_("System"), N_("Reboot status, disks, updates, services"), SystemPage),
    Utility("quick", "🎚", N_("Quick Controls"), N_("Audio devices, power profile, night light"), QuickControlsPage),
    Utility("hyprsettings", "🎨", N_("Hyprland Settings"), N_("Gaps, borders, blur, animations — live"), HyprSettingsPage),
    Utility("wallpapers", "🖼", N_("Wallpapers"), N_("Pick a wallpaper per monitor (hyprpaper or awww)"), WallpapersPage),
    Utility("startup", "🚀", N_("Startup Apps"), N_("What Hyprland starts when you log in"), StartupPage),
    Utility("idle", "🌙", N_("Idle & Lock"), N_("When the screen dims, locks and suspends"), IdleLockPage),
    Utility("appearance", "🎭", N_("Appearance"), N_("GTK theme, icons, cursor and fonts"), AppearancePage),
    Utility("settings", "⚙", N_("Settings"), N_("Language and app preferences"), PreferencesPage),
)

# Big enough for the largest utility page, so switching never clips it
DEFAULT_WIDTH = max(u.page.DEFAULT_SIZE[0] for u in UTILITIES)  # type: ignore[attr-defined]
DEFAULT_HEIGHT = max(u.page.DEFAULT_SIZE[1] for u in UTILITIES)  # type: ignore[attr-defined]


class MainWindow(Gtk.ApplicationWindow):
    """Hub of utilities; each one opens in place of the hub."""

    def __init__(self, app: Gtk.Application, start: str | None = None) -> None:
        super().__init__(application=app, title="Waybar Toolkit")
        self.set_default_size(DEFAULT_WIDTH, DEFAULT_HEIGHT)
        self.add_css_class("hub-window")

        self._app = app
        self._current_page: Gtk.Widget | None = None
        self._current_key: str | None = None

        install_css(CSS_HUB, self.get_display())

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_child(root)

        root.append(self._build_nav_bar())

        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self._stack.set_transition_duration(TRANSITION_MS)
        self._stack.set_vexpand(True)
        self._stack.set_hexpand(True)
        self._stack.add_named(self._build_hub(), HUB)
        root.append(self._stack)

        # Escape / Alt+Left / Back mouse button go back to the hub
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)
        back_click = Gtk.GestureClick(button=8)
        back_click.connect("pressed", lambda *_: self.show_hub())
        self.add_controller(back_click)

        if start is not None:
            self.open_utility(start)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_nav_bar(self) -> Gtk.Widget:
        self._nav_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._nav_bar.add_css_class("nav-bar")
        self._back = Gtk.Button()
        self._back.connect("clicked", lambda *_a: self.show_hub())
        self._nav_bar.append(self._back)
        self._nav_title = Gtk.Label(xalign=0)
        self._nav_title.add_css_class("nav-title")
        self._nav_bar.append(self._nav_title)
        self._nav_bar.set_visible(False)
        self._translate_nav()
        return self._nav_bar

    def _translate_nav(self) -> None:
        self._back.set_label(_("← Back"))
        self._back.set_tooltip_text(_("Back to utilities (Esc)"))

    def _build_hub(self) -> Gtk.Widget:
        main_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=0,
            margin_start=24, margin_end=24, margin_top=24, margin_bottom=24,
        )
        main_box.set_halign(Gtk.Align.CENTER)
        main_box.set_valign(Gtk.Align.CENTER)

        title = Gtk.Label(label="Waybar Toolkit")
        title.add_css_class("hub-title")
        title.set_halign(Gtk.Align.START)
        main_box.append(title)

        subtitle = Gtk.Label(label=_("Select a utility to open"))
        subtitle.add_css_class("hub-subtitle")
        subtitle.set_halign(Gtk.Align.START)
        main_box.append(subtitle)

        grid = Gtk.FlowBox()
        grid.set_max_children_per_line(4)
        # One column minimum: two forced every page to be ~700 px wide even
        # while the hub was hidden (the stack measures all its children).
        grid.set_min_children_per_line(1)
        grid.set_row_spacing(12)
        grid.set_column_spacing(12)
        grid.set_selection_mode(Gtk.SelectionMode.NONE)
        grid.set_homogeneous(True)
        main_box.append(grid)

        for utility in UTILITIES:
            grid.append(self._make_utility_button(utility))

        # Scrollable so the hub's height never forces the window wider: the
        # stack is homogeneous, and with many utilities on a narrow (tiled)
        # window the grid wraps into more rows than fit, which made GTK pick
        # a width larger than the compositor gave it and clip every page.
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_height(True)
        scroll.set_child(main_box)
        return scroll

    def _make_utility_button(self, utility: Utility) -> Gtk.Button:
        btn = Gtk.Button()
        btn.add_css_class("utility-button")
        btn.connect("clicked", lambda *_: self.open_utility(utility.key))

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)

        icon_label = Gtk.Label(label=utility.icon)
        icon_label.add_css_class("utility-icon")
        box.append(icon_label)

        name_label = Gtk.Label(label=_(utility.label))
        name_label.add_css_class("utility-label")
        box.append(name_label)

        desc_label = Gtk.Label(label=_(utility.description))
        desc_label.add_css_class("utility-desc")
        box.append(desc_label)

        btn.set_child(box)
        return btn

    def retranslate(self) -> None:
        """Rebuild the hub, nav bar and current page in the new language."""
        old_hub = self._stack.get_child_by_name(HUB)
        if old_hub is not None:
            self._stack.remove(old_hub)
        self._stack.add_named(self._build_hub(), HUB)
        self._translate_nav()
        key = self._current_key
        if key is None:
            self._stack.set_visible_child_name(HUB)
            return
        transition = self._stack.get_transition_type()
        self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.open_utility(key)
        self._stack.set_transition_type(transition)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def open_utility(self, key: str) -> None:
        """Show a utility in this window, replacing the hub or another one.

        A fresh page is built each time, so monitors, processes and configs
        are re-read when opened, like the old separate windows.
        """
        utility = next((u for u in UTILITIES if u.key == key), None)
        if utility is None:
            return
        previous = self._current_page
        page = utility.page(self._app)
        self._current_page = page
        self._stack.add_named(page, None)
        self._stack.set_visible_child(page)
        self._current_key = key
        self._nav_title.set_text(_(utility.label))
        self._nav_bar.set_visible(True)
        self.set_title(f"{_(utility.label)} — Waybar Toolkit")
        if previous is not None:
            self._remove_after_transition(previous)

    def show_hub(self) -> None:
        if self._current_page is None:
            return
        page = self._current_page
        self._current_page = None
        self._current_key = None
        self._stack.set_visible_child_name(HUB)
        self._nav_bar.set_visible(False)
        self.set_title("Waybar Toolkit")
        self._remove_after_transition(page)

    def _remove_after_transition(self, page: Gtk.Widget) -> None:
        """Drop a page once the slide animation has finished.

        Removing it unrealizes it, which stops timers such as the
        process list refresh.
        """
        def _remove() -> bool:
            if page.get_parent() is self._stack:
                self._stack.remove(page)
            return False

        GLib.timeout_add(TRANSITION_MS + 50, _remove)

    def _on_key_pressed(self, _ctrl, keyval: int, _code: int, state) -> bool:
        if self._current_page is None:
            return False
        alt = bool(state & Gdk.ModifierType.ALT_MASK)
        if keyval == Gdk.KEY_Escape or (alt and keyval == Gdk.KEY_Left):
            self.show_hub()
            return True
        return False
