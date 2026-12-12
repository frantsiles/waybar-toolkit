"""Dialog for monitor "level 2": workspaces per monitor, automatic profiles."""

from __future__ import annotations

import logging
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from waybar_toolkit.i18n import _  # noqa: E402
from waybar_toolkit.monitors import autoprofile as ap  # noqa: E402
from waybar_toolkit.monitors import workspaces as ws  # noqa: E402
from waybar_toolkit.monitors.profiles import ProfileManager  # noqa: E402
from waybar_toolkit.utils.page import install_css  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.ar-section { font-weight: bold; font-size: 14px; padding-top: 6px; }
.ar-hint { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
.ar-card {
    border-radius: 10px;
    padding: 8px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.ar-ws { font-family: monospace; font-size: 13px; min-width: 22px; }
.ar-status { font-size: 11px; color: alpha(@window_fg_color, 0.7); }
"""


class ArrangeDialog(Gtk.Window):
    """Workspaces → monitor rules and profiles applied on (dis)connect."""

    def __init__(
        self,
        parent: Gtk.Window | None,
        connected: list[str],
        profiles: ProfileManager,
        on_status: Callable[[str], None],
    ) -> None:
        super().__init__(
            title=_("Workspaces & automatic profiles"),
            transient_for=parent, modal=True, default_width=560, default_height=640,
        )
        install_css(CSS, self.get_display())
        self._profiles = profiles
        self._on_status = on_status
        self._saved = ws.load()
        self._monitor_names = list(dict.fromkeys([*connected, *self._saved.values()]))
        self._choices = [_("Any monitor"), *self._monitor_names]
        self._dropdowns: dict[int, Gtk.DropDown] = {}

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(body, f"set_margin_{side}")(16)
        scroll.set_child(body)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(scroll)
        self.set_child(outer)

        body.append(self._section(_("Workspaces per monitor")))
        body.append(self._hint(_(
            "Each workspace opens on its monitor; the lowest one of each monitor "
            "is where that monitor starts. Saved to Hyprland's config and applied now."
        )))
        body.append(self._workspaces_card())

        body.append(self._section(_("Automatic profiles")))
        body.append(self._hint(_(
            "When the connected monitors are exactly the ones of a profile, Hyprland "
            "applies it by itself — e.g. one layout docked and another on the laptop alone. "
            "Save profiles first with Profile → Save."
        )))
        body.append(self._auto_card())

        outer.append(Gtk.Separator())
        bar = Gtk.Box(spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(bar, f"set_margin_{side}")(10)
        self._status = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self._status.add_css_class("ar-status")
        bar.append(self._status)
        close = Gtk.Button(label=_("Close"))
        close.connect("clicked", lambda *_args: self.close())
        bar.append(close)
        outer.append(bar)

    # ------------------------------------------------------------------
    @staticmethod
    def _section(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("ar-section")
        return label

    @staticmethod
    def _hint(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0, wrap=True)
        label.add_css_class("ar-hint")
        return label

    def _set_status(self, text: str) -> None:
        self._status.set_text(text)
        self._on_status(text)

    # ------------------------------------------------------------------
    # Workspaces
    # ------------------------------------------------------------------

    def _workspaces_card(self) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("ar-card")
        grid = Gtk.Grid(column_spacing=10, row_spacing=6)
        half = (len(ws.WORKSPACES) + 1) // 2
        for i, number in enumerate(ws.WORKSPACES):
            col, row = divmod(i, half)
            label = Gtk.Label(label=str(number), xalign=1)
            label.add_css_class("ar-ws")
            dropdown = Gtk.DropDown.new_from_strings(self._choices)
            dropdown.set_hexpand(True)
            current = self._saved.get(number)
            dropdown.set_selected(self._monitor_names.index(current) + 1 if current in self._monitor_names else 0)
            self._dropdowns[number] = dropdown
            grid.attach(label, col * 2, row, 1, 1)
            grid.attach(dropdown, col * 2 + 1, row, 1, 1)
        card.append(grid)

        buttons = Gtk.Box(spacing=8)
        if len(self._monitor_names) >= 2:
            split = Gtk.Button(label=_("1–5 on {first}, 6–10 on {second}").format(
                first=self._monitor_names[0], second=self._monitor_names[1]))
            split.connect("clicked", self._on_split)
            buttons.append(split)
        clear = Gtk.Button(label=_("Clear"))
        clear.set_tooltip_text(_("Set every workspace to any monitor"))
        clear.connect("clicked", lambda *_args: [d.set_selected(0) for d in self._dropdowns.values()])
        buttons.append(clear)
        spacer = Gtk.Box(hexpand=True)
        buttons.append(spacer)
        save = Gtk.Button(label=_("Save & apply"))
        save.add_css_class("suggested-action")
        save.connect("clicked", self._on_save_workspaces)
        buttons.append(save)
        card.append(buttons)
        return card

    def _on_split(self, *_args) -> None:
        for number, dropdown in self._dropdowns.items():
            dropdown.set_selected(1 if number <= 5 else 2)

    def _assignment(self) -> ws.Assignment:
        result = {}
        for number, dropdown in self._dropdowns.items():
            index = dropdown.get_selected()
            if 0 < index <= len(self._monitor_names):
                result[number] = self._monitor_names[index - 1]
        return result

    def _on_save_workspaces(self, *_args) -> None:
        assignment = self._assignment()
        try:
            result = ws.save(assignment)
        except OSError as exc:
            self._set_status("✘ " + _("Could not save: {error}").format(error=exc))
            return
        try:
            ws.apply_live(assignment)
        except ws.WorkspacesError as exc:
            self._set_status("✘ " + _("Saved, but applying now failed: {error}").format(error=exc))
            return
        msg = _("✔ Workspaces saved to {file} and applied").format(file=result.file.name)
        if result.backup is not None:
            msg += " " + _("(hyprland.lua updated, backup: {backup})").format(backup=result.backup.name)
        self._set_status(msg)

    # ------------------------------------------------------------------
    # Automatic profiles
    # ------------------------------------------------------------------

    def _auto_card(self) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.add_css_class("ar-card")
        profiles = self._profiles.all_raw()
        enabled = set(ap.load_enabled())
        if not profiles:
            card.append(self._hint(_("No saved profiles yet.")))
            return card
        for i, (name, monitors) in enumerate(profiles.items()):
            if i:
                card.append(Gtk.Separator())
            row = Gtk.Box(spacing=10)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            title = Gtk.Label(label=name, xalign=0)
            text.append(title)
            outs = ", ".join(sorted(ap.outputs(monitors)))
            text.append(self._hint(_("When exactly these are connected: {outputs}").format(outputs=outs)))
            row.append(text)
            switch = Gtk.Switch(active=name in enabled, valign=Gtk.Align.CENTER)
            switch.set_tooltip_text(_("Apply automatically"))
            switch.connect("state-set", lambda _sw, on, n=name: self._on_auto_toggled(n, on))
            row.append(switch)
            card.append(row)
        return card

    def _on_auto_toggled(self, name: str, on: bool) -> bool:
        profiles = self._profiles.all_raw()
        enabled = [n for n in ap.load_enabled() if n in profiles and n != name]
        if on:
            enabled.append(name)
        try:
            new, backup = ap.save(enabled, profiles)
        except OSError as exc:
            self._set_status("✘ " + _("Could not save: {error}").format(error=exc))
            return True  # keep the switch where it was
        if new:
            reply = ap.register_live()
            if reply and reply != "ok":
                logger.warning("Registering the monitor handlers failed: %s", reply)
        if on:
            msg = _("✔ “{name}” will be applied when its monitors are connected").format(name=name)
        else:
            msg = _("“{name}” is no longer automatic").format(name=name)
        if backup is not None:
            msg += " " + _("(hyprland.lua updated, backup: {backup})").format(backup=backup.name)
        self._set_status(msg)
        return False


def refresh_autoprofiles(profiles: ProfileManager) -> None:
    """Rewrite the data file after a profile was saved (if any is automatic)."""
    enabled = ap.load_enabled()
    if enabled:
        try:
            ap.save(enabled, profiles.all_raw())
        except OSError as exc:
            logger.warning("Could not refresh automatic profiles: %s", exc)
