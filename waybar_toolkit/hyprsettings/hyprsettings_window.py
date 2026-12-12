"""Hyprland Settings page — change look & feel live, then save or discard."""

from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.hyprsettings.backend import (  # noqa: E402
    SECTIONS,
    SETTINGS,
    HyprSettingsError,
    Setting,
    Value,
    apply_live,
    load_saved,
    read_current,
    reload_config,
    save_overrides,
    settings_file,
)
from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.utils.background import CoalescingWorker  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.hs-section { font-weight: bold; font-size: 14px; padding-top: 10px; }
.hs-card {
    border-radius: 10px;
    padding: 4px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.hs-label { font-size: 13px; }
.hs-hint { font-size: 10px; color: alpha(@window_fg_color, 0.55); }
.hs-value { font-family: monospace; font-size: 12px; min-width: 42px; }
.hs-badge {
    font-size: 10px;
    padding: 1px 6px;
    border-radius: 6px;
    background-color: alpha(@accent_bg_color, 0.25);
}
.hs-intro { font-size: 11px; color: alpha(@window_fg_color, 0.65); }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""


def _fmt(setting: Setting, value: float) -> str:
    return f"{value:.2f}" if setting.kind is float else str(int(round(value)))


class HyprSettingsPage(Page):
    """Gaps, borders, rounding, opacity, shadows, blur and animations."""

    TITLE = N_("Hyprland Settings")
    DEFAULT_SIZE = (760, 680)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)

        self._values: dict[str, Value] = {}
        self._saved: dict[str, Value] = {}
        self._dirty: dict[str, Value] = {}
        self._widgets: dict[str, tuple[Gtk.Widget, Gtk.Label | None, Gtk.Label]] = {}
        self._loading = False

        self._worker = CoalescingWorker(self._apply_one, self._applied, GLib.idle_add)

        intro = Gtk.Label(
            label=_(
                "Changes apply instantly. Save keeps them after a restart; "
                "Discard goes back to your config."
            ),
            xalign=0,
        )
        intro.add_css_class("hs-intro")
        intro.set_wrap(True)
        intro.set_margin_start(14)
        intro.set_margin_end(14)
        intro.set_margin_top(10)
        self.append(intro)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for side in ("start", "end", "bottom"):
            getattr(body, f"set_margin_{side}")(14)
        scroll.set_child(body)
        self.append(scroll)

        for section in SECTIONS:
            header = Gtk.Label(label=_(section), xalign=0)
            header.add_css_class("hs-section")
            body.append(header)
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            card.add_css_class("hs-card")
            for setting in (s for s in SETTINGS if s.section == section):
                card.append(self._row(setting))
            body.append(card)

        self.append(Gtk.Separator())
        bar = Gtk.Box(spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(bar, f"set_margin_{side}")(8)
        self._status = Gtk.Label(xalign=0, hexpand=True)
        self._status.add_css_class("status-bar")
        self._status.set_wrap(True)
        bar.append(self._status)

        self._reset_btn = Gtk.Button(label=_("Reset saved"))
        self._reset_btn.set_tooltip_text(
            _("Remove the values saved by Waybar Toolkit and use only hyprland.lua")
        )
        self._reset_btn.connect("clicked", self._on_reset)
        bar.append(self._reset_btn)

        self._discard_btn = Gtk.Button(label=_("Discard"))
        self._discard_btn.set_tooltip_text(_("Reload Hyprland's config (undo unsaved changes)"))
        self._discard_btn.connect("clicked", self._on_discard)
        bar.append(self._discard_btn)

        self._save_btn = Gtk.Button(label=_("Save"))
        self._save_btn.add_css_class("suggested-action")
        self._save_btn.connect("clicked", self._on_save)
        bar.append(self._save_btn)
        self.append(bar)

        self._load()

    # ------------------------------------------------------------------
    # Rows
    # ------------------------------------------------------------------

    def _row(self, setting: Setting) -> Gtk.Widget:
        row = Gtk.Box(spacing=10)
        row.set_margin_top(6)
        row.set_margin_bottom(6)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        text.set_size_request(220, -1)
        title = Gtk.Box(spacing=6)
        lbl = Gtk.Label(label=_(setting.label), xalign=0)
        lbl.add_css_class("hs-label")
        title.append(lbl)
        badge = Gtk.Label(label=_("saved"))
        badge.add_css_class("hs-badge")
        badge.set_tooltip_text(_("Saved in {file}").format(file=settings_file().name))
        badge.set_visible(False)
        title.append(badge)
        text.append(title)
        if setting.hint:
            hint = Gtk.Label(label=_(setting.hint), xalign=0)
            hint.add_css_class("hs-hint")
            text.append(hint)
        row.append(text)

        value_lbl: Gtk.Label | None = None
        if setting.kind is bool:
            widget: Gtk.Widget = Gtk.Switch(valign=Gtk.Align.CENTER, halign=Gtk.Align.END)
            widget.set_hexpand(True)
            widget.connect("state-set", lambda _w, on, s=setting: self._changed(s, bool(on)) or False)
            row.append(widget)
        else:
            widget = Gtk.Scale.new_with_range(
                Gtk.Orientation.HORIZONTAL, setting.minimum, setting.maximum, setting.step
            )
            widget.set_digits(2 if setting.kind is float else 0)
            widget.set_draw_value(False)
            widget.set_hexpand(True)
            row.append(widget)
            value_lbl = Gtk.Label(xalign=1)
            value_lbl.add_css_class("hs-value")
            row.append(value_lbl)

            def _on_scale(scale: Gtk.Scale, s: Setting = setting, lbl: Gtk.Label = value_lbl) -> None:
                value = s.clamp(scale.get_value())
                lbl.set_text(_fmt(s, float(value)))
                self._changed(s, value)

            widget.connect("value-changed", _on_scale)

        self._widgets[setting.key] = (widget, value_lbl, badge)
        return row

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def _load(self) -> None:
        try:
            self._values = read_current()
        except HyprSettingsError as exc:
            self._status.set_text(f"✘ {exc}")
            self._values = {}
        self._saved = load_saved()
        self._dirty.clear()

        self._loading = True
        try:
            for setting in SETTINGS:
                widget, value_lbl, badge = self._widgets[setting.key]
                value = self._values.get(setting.key)
                widget.set_sensitive(value is not None)
                badge.set_visible(setting.key in self._saved)
                if value is None:
                    continue
                if isinstance(widget, Gtk.Switch):
                    widget.set_active(bool(value))
                elif isinstance(widget, Gtk.Scale):
                    widget.set_value(float(value))
                    if value_lbl is not None:
                        value_lbl.set_text(_fmt(setting, float(value)))
        finally:
            self._loading = False
        self._update_buttons()
        if self._values:
            text = _("Showing Hyprland's current values")
            if self._saved:
                text += " · " + _("{count} saved by Waybar Toolkit").format(count=len(self._saved))
            self._status.set_text(text)

    def _update_buttons(self) -> None:
        self._save_btn.set_sensitive(bool(self._dirty))
        self._discard_btn.set_sensitive(bool(self._dirty))
        self._reset_btn.set_sensitive(bool(self._saved))

    def _changed(self, setting: Setting, value: Value) -> None:
        if self._loading:
            return
        self._values[setting.key] = value
        self._dirty[setting.key] = value
        self._update_buttons()
        self._worker.submit(setting.key, value)

    def _apply_one(self, key: str, value: Value) -> str | None:
        try:
            apply_live({key: value})
        except HyprSettingsError as exc:
            return str(exc)
        return None

    def _applied(self, key: str, value: Value, error: str | None) -> None:
        if error:
            self._status.set_text(f"✘ {error}")
        else:
            self._status.set_text(
                _("Live: {count} unsaved change(s)").format(count=len(self._dirty))
            )

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_save(self, _btn) -> None:
        overrides = {**self._saved, **self._dirty}
        try:
            result = save_overrides(overrides)
        except (OSError, FileNotFoundError) as exc:
            self._status.set_text("✘ " + _("Could not save: {error}").format(error=exc))
            return
        self._saved = overrides
        self._dirty.clear()
        for key, (_w, _l, badge) in self._widgets.items():
            badge.set_visible(key in self._saved)
        self._update_buttons()
        msg = "✔ " + _("Saved to {path}").format(path=result.file)
        if result.include_added:
            msg += " " + _("(hyprland.lua now loads it; backup: {backup})").format(
                backup=result.backup.name
            )
        self._status.set_text(msg)

    def _on_discard(self, _btn) -> None:
        try:
            reload_config()
        except HyprSettingsError as exc:
            self._status.set_text(f"✘ {exc}")
            return
        # Give Hyprland a moment to re-run the config before reading back
        GLib.timeout_add(400, lambda: (self._load(), self._status.set_text(
            "✔ " + _("Discarded: back to your config")), False)[2])

    def _on_reset(self, _btn) -> None:
        dialog = Gtk.AlertDialog(
            message=_("Remove saved settings?"),
            detail=_(
                "The values saved in {file} are cleared and "
                "Hyprland reloads using only hyprland.lua."
            ).format(file=settings_file().name),
            buttons=[_("Cancel"), _("Remove")],
            cancel_button=0,
            default_button=0,
        )

        def _chosen(dlg, res) -> None:
            try:
                if dlg.choose_finish(res) != 1:
                    return
            except GLib.Error:
                return
            try:
                save_overrides({})
                reload_config()
            except (OSError, HyprSettingsError) as exc:
                self._status.set_text(f"✘ {exc}")
                return
            GLib.timeout_add(400, lambda: (self._load(), self._status.set_text(
                "✔ " + _("Saved settings removed")), False)[2])

        dialog.choose(self.get_root(), None, _chosen)
