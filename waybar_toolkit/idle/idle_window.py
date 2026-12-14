"""Idle & lock page — hypridle timeouts, pause, and what the lid does."""

from __future__ import annotations

import logging
import shutil
import time
from dataclasses import replace

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.idle import backend as ib  # noqa: E402
from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.utils.background import run_in_background  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.id-section { font-weight: bold; font-size: 14px; padding-top: 10px; }
.id-card {
    border-radius: 10px;
    padding: 4px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.id-row { padding: 8px 0; }
.id-label { font-size: 13px; }
.id-hint { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
.id-paused { font-weight: bold; color: @warning_color; }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""

_ACTIONS = (
    ("dim", N_("Dim the screen"), N_("Lowers the brightness as a warning")),
    ("lock", N_("Lock the session"), N_("Asks for your password (hyprlock)")),
    ("screen", N_("Turn off the screens"), None),
    ("suspend", N_("Suspend the computer"), None),
)

_PAUSES = (
    (30, N_("30 minutes")),
    (60, N_("1 hour")),
    (120, N_("2 hours")),
    (None, N_("Until I resume")),
)

_LID_ACTIONS = {
    "ignore": N_("Nothing"),
    "suspend": N_("Suspend the computer"),
    "hibernate": N_("Hibernate"),
    "hybrid-sleep": N_("Hybrid sleep"),
    "suspend-then-hibernate": N_("Suspend, then hibernate"),
    "lock": N_("Lock"),
    "poweroff": N_("Power off"),
    "halt": N_("Halt"),
    "reboot": N_("Reboot"),
    "kexec": "kexec",
    "sleep": N_("Sleep"),
    "factory-reset": "factory-reset",
}


class _ActionRow:
    """Switch + minutes for one idle action."""

    def __init__(self, page: IdleLockPage, kind: str, title: str, hint: str | None) -> None:
        self.kind = kind
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.minutes = Gtk.SpinButton.new_with_range(1, 600, 1)
        self.minutes.set_valign(Gtk.Align.CENTER)
        self.unit = Gtk.Label(label=_("min"))
        self.unit.add_css_class("id-hint")
        self.extra = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.seconds = 0  # value in the file, kept when the minutes aren't touched

        self.row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.row.add_css_class("id-row")
        top = Gtk.Box(spacing=10)
        top.append(self.switch)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        label = Gtk.Label(label=_(title), xalign=0)
        label.add_css_class("id-label")
        text.append(label)
        if hint:
            h = Gtk.Label(label=_(hint), xalign=0, wrap=True)
            h.add_css_class("id-hint")
            text.append(h)
        top.append(text)
        after = Gtk.Label(label=_("after"))
        after.add_css_class("id-hint")
        top.append(after)
        top.append(self.minutes)
        top.append(self.unit)
        self.row.append(top)
        self.extra.set_margin_start(58)
        self.row.append(self.extra)

        self.switch.connect("notify::active", page._changed)
        self.minutes.connect("value-changed", page._changed)

    def show(self, action: ib.Action) -> None:
        self.seconds = action.seconds
        self.switch.set_active(action.enabled)
        self.minutes.set_value(max(1, round(action.seconds / 60)))

    def value(self) -> ib.Action:
        minutes = int(self.minutes.get_value())
        seconds = self.seconds if round(self.seconds / 60) == minutes else minutes * 60
        return ib.Action(self.switch.get_active(), seconds)

    def update_sensitivity(self) -> None:
        on = self.switch.get_active()
        for w in (self.minutes, self.unit, self.extra):
            w.set_sensitive(on)


class IdleLockPage(Page):
    """When the screen dims, locks, turns off and the laptop suspends."""

    TITLE = N_("Idle & Lock")
    DEFAULT_SIZE = (680, 640)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        self._loading = True
        self._lua = ib.hypr_uses_lua()
        self._adapter = ib.ac_adapter()
        self._config = ib.load()

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for side in ("start", "end", "bottom"):
            getattr(body, f"set_margin_{side}")(16)
        body.set_margin_top(6)
        scroll.set_child(body)
        self.append(scroll)

        if not shutil.which("hypridle"):
            warn = Gtk.Label(label=_("hypridle is not installed: these settings do nothing until it is."),
                             xalign=0, wrap=True)
            warn.add_css_class("id-paused")
            warn.set_margin_top(10)
            body.append(warn)

        # --- Pause ---------------------------------------------------
        body.append(self._section(_("Pause idle actions")))
        pause_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        pause_card.add_css_class("id-card")
        row = Gtk.Box(spacing=10)
        row.add_css_class("id-row")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        self._pause_title = Gtk.Label(xalign=0)
        self._pause_title.add_css_class("id-label")
        self._pause_hint = Gtk.Label(xalign=0, wrap=True)
        self._pause_hint.add_css_class("id-hint")
        text.append(self._pause_title)
        text.append(self._pause_hint)
        row.append(text)
        self._pause_for = Gtk.DropDown.new_from_strings([_(label) for _m, label in _PAUSES])
        self._pause_for.set_selected(1)
        self._pause_for.set_valign(Gtk.Align.CENTER)
        row.append(self._pause_for)
        self._pause_btn = Gtk.Button(valign=Gtk.Align.CENTER)
        self._pause_btn.connect("clicked", self._on_pause)
        row.append(self._pause_btn)
        pause_card.append(row)
        body.append(pause_card)

        # --- When idle -----------------------------------------------
        body.append(self._section(_("When the computer is idle")))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("id-card")
        self._rows: dict[str, _ActionRow] = {}
        for i, (kind, title, hint) in enumerate(_ACTIONS):
            if i:
                card.append(Gtk.Separator())
            r = _ActionRow(self, kind, title, hint)
            self._rows[kind] = r
            card.append(r.row)
        body.append(card)

        dim = self._rows["dim"]
        line = Gtk.Box(spacing=6)
        lbl = Gtk.Label(label=_("Brightness while dimmed"))
        lbl.add_css_class("id-hint")
        line.append(lbl)
        self._dim_percent = Gtk.SpinButton.new_with_range(1, 100, 5)
        self._dim_percent.connect("value-changed", self._changed)
        line.append(self._dim_percent)
        pct = Gtk.Label(label="%")
        pct.add_css_class("id-hint")
        line.append(pct)
        dim.extra.append(line)

        self._battery_only = Gtk.CheckButton(label=_("Only on battery (never while plugged in)"))
        self._battery_only.connect("toggled", self._changed)
        if self._adapter is None:
            self._battery_only.set_visible(False)
        self._rows["suspend"].extra.append(self._battery_only)

        self._order_hint = Gtk.Label(xalign=0, wrap=True)
        self._order_hint.add_css_class("id-hint")
        body.append(self._order_hint)

        if self._config.others:
            others = Gtk.Label(
                label=_("Other actions in your file are kept as they are: {list}").format(
                    list=", ".join(self._config.others)),
                xalign=0, wrap=True)
            others.add_css_class("id-hint")
            body.append(others)

        # --- Suspend -------------------------------------------------
        body.append(self._section(_("When suspending")))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("id-card")
        self._lock_sleep = Gtk.Switch(valign=Gtk.Align.CENTER)
        self._lock_sleep.connect("notify::active", self._changed)
        card.append(self._text_row(_("Lock before suspending"),
                                   _("When you wake the computer it asks for your password"),
                                   self._lock_sleep))
        body.append(card)

        # --- Lid -----------------------------------------------------
        body.append(self._section(_("Closing the lid")))
        lid = ib.lid_behaviour()
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("id-card")
        for i, (key, title) in enumerate((
            ("HandleLidSwitch", _("On battery")),
            ("HandleLidSwitchExternalPower", _("Plugged in")),
            ("HandleLidSwitchDocked", _("With an external screen")),
        )):
            if i:
                card.append(Gtk.Separator())
            value = lid.get(key, "")
            shown = _(_LID_ACTIONS[value]) if value in _LID_ACTIONS else value
            label = Gtk.Label(label=shown)
            card.append(self._text_row(title, None, label))
        body.append(card)
        hint = Gtk.Label(
            label=_("Set by systemd-logind. To change it, edit /etc/systemd/logind.conf as root "
                    "and restart (or run: sudo systemctl kill -s HUP systemd-logind)."),
            xalign=0, wrap=True, selectable=True)
        hint.add_css_class("id-hint")
        body.append(hint)

        # --- Bottom bar ----------------------------------------------
        self.append(Gtk.Separator())
        bar = Gtk.Box(spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(bar, f"set_margin_{side}")(8)
        self._status = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self._status.add_css_class("status-bar")
        bar.append(self._status)
        self._revert_btn = Gtk.Button(label=_("Revert"))
        self._revert_btn.set_tooltip_text(_("Discard the changes you haven't applied"))
        self._revert_btn.connect("clicked", self._on_revert)
        bar.append(self._revert_btn)
        self._apply_btn = Gtk.Button(label=_("Apply"))
        self._apply_btn.add_css_class("suggested-action")
        self._apply_btn.set_tooltip_text(_("Save to hypridle.conf and restart hypridle"))
        self._apply_btn.connect("clicked", self._on_apply)
        bar.append(self._apply_btn)
        self.append(bar)

        self._show(self._config.settings)
        self._loading = False
        self._update()
        self._status.set_text(str(ib.config_path()) if self._config.exists
                              else _("{path} doesn't exist yet: it will be created.").format(
                                  path=ib.config_path()))
        self._refresh_pause()
        self._timer = GLib.timeout_add_seconds(15, self._refresh_pause)
        self.connect("unrealize", self._on_unrealize)

    # ------------------------------------------------------------------
    # Widgets
    # ------------------------------------------------------------------

    @staticmethod
    def _section(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("id-section")
        return label

    @staticmethod
    def _text_row(title: str, hint: str | None, widget: Gtk.Widget) -> Gtk.Widget:
        row = Gtk.Box(spacing=12)
        row.add_css_class("id-row")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        label = Gtk.Label(label=title, xalign=0)
        label.add_css_class("id-label")
        text.append(label)
        if hint:
            h = Gtk.Label(label=hint, xalign=0, wrap=True)
            h.add_css_class("id-hint")
            text.append(h)
        row.append(text)
        widget.set_valign(Gtk.Align.CENTER)
        row.append(widget)
        return row

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def _chosen(self) -> ib.IdleSettings:
        return replace(
            self._config.settings,
            **{kind: row.value() for kind, row in self._rows.items()},
            dim_percent=int(self._dim_percent.get_value()),
            suspend_on_battery_only=self._battery_only.get_active(),
            lock_before_sleep=self._lock_sleep.get_active(),
        )

    def _show(self, s: ib.IdleSettings) -> None:
        loading, self._loading = self._loading, True
        for kind, row in self._rows.items():
            row.show(s.action(kind))
        self._dim_percent.set_value(s.dim_percent)
        self._battery_only.set_active(s.suspend_on_battery_only)
        self._lock_sleep.set_active(s.lock_before_sleep)
        self._loading = loading

    def _changed(self, *_args) -> None:
        if not self._loading:
            self._update()

    def _update(self) -> None:
        for row in self._rows.values():
            row.update_sensitivity()
        chosen = self._chosen()
        dirty = chosen != self._config.settings
        self._apply_btn.set_sensitive(dirty)
        self._revert_btn.set_sensitive(dirty)
        if dirty:
            self._status.set_text(_("Changes not applied yet"))
        order = self._order_text(chosen)
        self._order_hint.set_text(order)
        self._order_hint.set_visible(bool(order))

    @staticmethod
    def _order_text(s: ib.IdleSettings) -> str:
        """Point out an order that probably isn't what the user wants."""
        on = {k: s.action(k).seconds for k in ib.KINDS if s.action(k).enabled}
        if "dim" in on and "lock" in on and on["dim"] >= on["lock"]:
            return _("⚠ The screen locks before it dims: the dim step won't be noticed.")
        if "lock" in on and "screen" in on and on["screen"] < on["lock"]:
            return _("⚠ The screens turn off before the session locks.")
        if "suspend" in on and "lock" not in on and not s.lock_before_sleep:
            return _("⚠ The computer suspends without locking: anyone can use it when it wakes up.")
        return ""

    # ------------------------------------------------------------------
    # Pause
    # ------------------------------------------------------------------

    def _refresh_pause(self) -> bool:
        def work():
            try:
                return ib.current_pause(), bool(ib.hypridle_pids())
            except Exception:  # noqa: BLE001
                logger.exception("reading pause state")
                return None, True

        run_in_background(work, self._show_pause, GLib.idle_add)
        return True

    def _show_pause(self, result) -> bool:
        pause, running = result
        self._paused = pause is not None
        if pause is not None:
            self._pause_title.set_text(_("Paused"))
            self._pause_title.add_css_class("id-paused")
            if pause.until:
                self._pause_hint.set_text(_("Nothing dims, locks or suspends until {time}.").format(
                    time=time.strftime("%H:%M", time.localtime(pause.until))))
            else:
                self._pause_hint.set_text(_("Nothing dims, locks or suspends until you resume."))
            self._pause_btn.set_label(_("Resume"))
            self._pause_btn.remove_css_class("suggested-action")
        else:
            self._pause_title.set_text(_("Active"))
            self._pause_title.remove_css_class("id-paused")
            self._pause_hint.set_text(
                _("Pause it for a movie or a presentation. Your settings don't change.") if running
                else _("hypridle isn't running right now."))
            self._pause_btn.set_label(_("Pause now"))
        self._pause_for.set_visible(pause is None)
        self._pause_btn.set_sensitive(True)
        return False

    def _on_pause(self, *_args) -> None:
        self._pause_btn.set_sensitive(False)
        minutes = _PAUSES[self._pause_for.get_selected()][0]
        paused = getattr(self, "_paused", False)

        def work():
            try:
                if paused:
                    ib.stop_pause()
                else:
                    ib.start_pause(minutes)
                time.sleep(0.3)  # let systemd-inhibit register
                return ib.current_pause(), bool(ib.hypridle_pids())
            except Exception as exc:  # noqa: BLE001
                logger.exception("pause")
                GLib.idle_add(self._status.set_text, "✘ " + str(exc))
                return None, True

        run_in_background(work, self._show_pause, GLib.idle_add)

    def _on_unrealize(self, *_args) -> None:
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    # ------------------------------------------------------------------
    # Apply
    # ------------------------------------------------------------------

    def _on_revert(self, *_args) -> None:
        self._show(self._config.settings)
        self._update()
        self._status.set_text("")

    def _on_apply(self, *_args) -> None:
        chosen = self._chosen()
        config = self._config
        self._apply_btn.set_sensitive(False)
        self._revert_btn.set_sensitive(False)
        self._status.set_text(_("Applying…"))

        def work():
            try:
                text = ib.render(config, chosen, lua=self._lua, adapter=self._adapter)
                backup = ib.save(text)
                error = ib.restart_hypridle(self._lua) if shutil.which("hypridle") else None
                return ib.read_settings(text), backup, error
            except Exception as exc:  # noqa: BLE001
                logger.exception("saving hypridle.conf")
                return None, None, str(exc)

        def done(result) -> bool:
            new_config, backup, error = result
            if new_config is not None:
                self._config = new_config
                self._show(new_config.settings)
            self._update()
            if new_config is None:
                self._status.set_text("✘ " + (error or ""))
            elif error:
                self._status.set_text(_("Saved, but hypridle couldn't be restarted: {error}").format(error=error))
            else:
                msg = _("✔ Saved and hypridle restarted.")
                if backup is not None:
                    msg += " " + _("(backup: {name})").format(name=backup.name)
                self._status.set_text(msg)
            return False

        run_in_background(work, done, GLib.idle_add)
