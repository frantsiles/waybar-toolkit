"""Quick controls page — audio devices, power profile and night light."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.quick.backend import (  # noqa: E402
    NIGHT_DEFAULT,
    NIGHT_MAX,
    NIGHT_MIN,
    PROFILE_LABELS,
    AudioDevice,
    AudioError,
    clamp_temperature,
    hyprsunset_installed,
    hyprsunset_running,
    list_inputs,
    list_outputs,
    mute_command,
    night_light_off,
    night_light_on,
    power_profiles,
    set_default,
    set_power_profile,
    volume_command,
)
from waybar_toolkit.utils.background import CoalescingWorker, run_in_background  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402
from waybar_toolkit.utils.privileged import RunResult, run_user  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.qc-section { font-weight: bold; font-size: 14px; padding-top: 10px; }
.qc-card {
    border-radius: 10px;
    padding: 8px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.qc-default {
    border-color: alpha(@accent_bg_color, 0.7);
    background-color: alpha(@accent_bg_color, 0.08);
}
.qc-title { font-size: 13px; }
.qc-dim { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
.qc-percent { font-family: monospace; font-size: 12px; min-width: 44px; }
.qc-profile { padding: 8px 18px; }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""

_PROFILE_ICONS = {"power-saver": "🍃", "balanced": "⚖", "performance": "🚀"}


def _label(text: str, *classes: str, wrap: bool = False, hexpand: bool = False) -> Gtk.Label:
    lbl = Gtk.Label(label=text, xalign=0, hexpand=hexpand)
    for c in classes:
        lbl.add_css_class(c)
    if wrap:
        lbl.set_wrap(True)
    else:
        lbl.set_ellipsize(3)  # Pango.EllipsizeMode.END
    return lbl


class QuickControlsPage(Page):
    """Audio output/input, power profile and night light in one place."""

    TITLE = N_("Quick Controls")
    DEFAULT_SIZE = (760, 640)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)

        # Volume changes from sliders: apply only the latest value per device
        self._volume_worker = CoalescingWorker(
            lambda _key, argv: run_user(argv, timeout=5),
            lambda _key, _argv, result: None if result.ok else self._status.set_text(
                f"✘ {result.message}"
            ),
            GLib.idle_add,
        )
        self._night_timer = 0

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("start", "end", "bottom"):
            getattr(self._body, f"set_margin_{side}")(14)
        self._body.set_margin_top(6)
        scroll.set_child(self._body)
        self.append(scroll)

        self.append(Gtk.Separator())
        self._status = _label("", "status-bar")
        self._status.set_margin_start(12)
        self._status.set_margin_top(6)
        self._status.set_margin_bottom(6)
        self.append(self._status)

        self._outputs_box = self._section(_("Sound output"), self._refresh_audio)
        self._inputs_box = self._section(_("Microphone"))
        self._power_box = self._section(_("Power profile"))
        self._night_box = self._section(_("Night light"))

        self._refresh_audio()
        self._refresh_power()
        self._build_night_light()
        self.connect("unrealize", self._on_unrealize)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _section(self, title: str, refresh: Callable[[], Any] | None = None) -> Gtk.Box:
        header = Gtk.Box(spacing=8)
        header.append(_label(title, "qc-section"))
        if refresh is not None:
            btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
            btn.add_css_class("flat")
            btn.set_valign(Gtk.Align.END)
            btn.set_tooltip_text(_("Reload devices"))
            btn.connect("clicked", lambda *_args: refresh())
            header.append(btn)
        self._body.append(header)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._body.append(box)
        return box

    @staticmethod
    def _clear(box: Gtk.Box) -> None:
        while (child := box.get_first_child()) is not None:
            box.remove(child)

    def _run(self, work: Callable[[], RunResult], ok_msg: str, then: Callable[[], Any]) -> None:
        def _done(result: RunResult) -> None:
            self._status.set_text(f"✔ {ok_msg}" if result.ok else f"✘ {result.message}")
            then()

        run_in_background(work, _done, GLib.idle_add)

    def _on_unrealize(self, *_args) -> None:
        if self._night_timer:
            GLib.source_remove(self._night_timer)
            self._night_timer = 0

    # ------------------------------------------------------------------
    # Audio
    # ------------------------------------------------------------------

    def _refresh_audio(self) -> None:
        for box, loader, output in (
            (self._outputs_box, list_outputs, True),
            (self._inputs_box, list_inputs, False),
        ):
            self._clear(box)
            try:
                devices = loader()
            except (AudioError, ValueError) as exc:
                box.append(_label(
                    _("Could not read audio devices: {error}").format(error=exc),
                    "qc-dim", wrap=True,
                ))
                continue
            if not devices:
                box.append(_label(_("No devices found."), "qc-dim"))
            group: Gtk.CheckButton | None = None
            for dev in devices:
                row, radio = self._device_row(dev, output, group)
                group = group or radio
                box.append(row)

    def _device_row(
        self, dev: AudioDevice, output: bool, group: Gtk.CheckButton | None
    ) -> tuple[Gtk.Widget, Gtk.CheckButton]:
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        row.add_css_class("qc-card")
        if dev.is_default:
            row.add_css_class("qc-default")

        top = Gtk.Box(spacing=8)
        radio = Gtk.CheckButton(active=dev.is_default)
        if group is not None:
            radio.set_group(group)
        radio.set_tooltip_text(_("Use this device (playing audio moves to it)"))
        top.append(radio)
        name = _label(dev.label, "qc-title", hexpand=True)
        name.set_tooltip_text(dev.name)
        top.append(name)

        mute = Gtk.ToggleButton(active=dev.muted)
        mute.set_icon_name(self._mute_icon(output, dev.muted))
        mute.add_css_class("flat")
        mute.set_tooltip_text(_("Mute"))
        top.append(mute)
        row.append(top)

        bottom = Gtk.Box(spacing=8)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        scale.set_value(dev.volume)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.add_mark(100, Gtk.PositionType.BOTTOM, None)
        bottom.append(scale)
        percent = _label(f"{dev.volume}%", "qc-percent")
        bottom.append(percent)
        row.append(bottom)

        # Signals are connected after the initial values are set
        radio.connect("toggled", lambda b: b.get_active() and not dev.is_default and self._run(
            lambda: set_default(dev, output),
            _("Now using {device}").format(device=dev.label),
            self._refresh_audio,
        ))

        def _on_mute(btn: Gtk.ToggleButton) -> None:
            muted = btn.get_active()
            btn.set_icon_name(self._mute_icon(output, muted))
            self._run(
                lambda: run_user(mute_command(dev, muted, output), timeout=5),
                (_("{device} muted") if muted else _("{device} unmuted")).format(device=dev.label),
                lambda: None,
            )

        mute.connect("toggled", _on_mute)

        def _on_volume(s: Gtk.Scale) -> None:
            value = int(s.get_value())
            percent.set_text(f"{value}%")
            self._volume_worker.submit((output, dev.name), volume_command(dev, value, output))

        scale.connect("value-changed", _on_volume)
        return row, radio

    @staticmethod
    def _mute_icon(output: bool, muted: bool) -> str:
        if output:
            return "audio-volume-muted-symbolic" if muted else "audio-volume-high-symbolic"
        return "microphone-disabled-symbolic" if muted else "audio-input-microphone-symbolic"

    # ------------------------------------------------------------------
    # Power profile
    # ------------------------------------------------------------------

    def _refresh_power(self) -> None:
        self._clear(self._power_box)
        pp = power_profiles()
        if pp is None or not pp.profiles:
            self._power_box.append(_label(
                _("power-profiles-daemon is not available (install power-profiles-daemon)."),
                "qc-dim", wrap=True,
            ))
            return
        buttons = Gtk.Box(spacing=0, halign=Gtk.Align.START)
        buttons.add_css_class("linked")
        group: Gtk.ToggleButton | None = None
        for profile in pp.profiles:
            btn = Gtk.ToggleButton(
                label=f"{_PROFILE_ICONS.get(profile, '')} {self._profile_label(profile)}"
            )
            btn.add_css_class("qc-profile")
            if group is not None:
                btn.set_group(group)
            group = group or btn
            btn.set_active(profile == pp.active)
            btn.connect("toggled", lambda b, p=profile: b.get_active() and p != pp.active and self._run(
                lambda: set_power_profile(p),
                _("Power profile: {profile}").format(profile=self._profile_label(p)),
                self._refresh_power,
            ))
            buttons.append(btn)
        self._power_box.append(buttons)
        if pp.degraded:
            self._power_box.append(_label(
                _("Performance is limited right now: {reason}").format(reason=pp.degraded),
                "qc-dim", wrap=True,
            ))

    @staticmethod
    def _profile_label(profile: str) -> str:
        label = PROFILE_LABELS.get(profile)
        return _(label) if label else profile

    # ------------------------------------------------------------------
    # Night light
    # ------------------------------------------------------------------

    def _build_night_light(self) -> None:
        self._clear(self._night_box)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("qc-card")
        self._night_box.append(card)

        if not hyprsunset_installed():
            card.append(_label(
                _(
                    "Night light uses hyprsunset, which is not installed. "
                    "Install it with: {command}"
                ).format(command="sudo pacman -S hyprsunset"),
                "qc-dim", wrap=True,
            ))
            return

        top = Gtk.Box(spacing=8)
        top.append(_label(_("Warmer colours to reduce blue light"), "qc-title", hexpand=True))
        self._night_switch = Gtk.Switch(active=hyprsunset_running(), valign=Gtk.Align.CENTER)
        top.append(self._night_switch)
        card.append(top)

        temp = Gtk.Box(spacing=8)
        temp.append(_label(_("Warm"), "qc-dim"))
        self._night_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, NIGHT_MIN, NIGHT_MAX, 100
        )
        self._night_scale.set_value(NIGHT_DEFAULT)
        self._night_scale.set_draw_value(False)
        self._night_scale.set_hexpand(True)
        temp.append(self._night_scale)
        temp.append(_label(_("Cool"), "qc-dim"))
        self._night_value = _label(f"{NIGHT_DEFAULT} K", "qc-percent")
        temp.append(self._night_value)
        card.append(temp)
        card.append(_label(
            _("Keeps running after you close the toolkit, until you turn it off."), "qc-dim"
        ))

        self._night_switch.connect("state-set", self._on_night_switch)
        self._night_scale.connect("value-changed", self._on_night_scale)

    def _kelvin(self) -> int:
        return clamp_temperature(int(self._night_scale.get_value()))

    def _on_night_switch(self, _switch, on: bool) -> bool:
        kelvin = self._kelvin()
        self._run(
            (lambda: night_light_on(kelvin)) if on else night_light_off,
            _("Night light on at {kelvin} K").format(kelvin=kelvin) if on else _("Night light off"),
            lambda: None,
        )
        return False

    def _on_night_scale(self, _scale) -> None:
        self._night_value.set_text(f"{self._kelvin()} K")
        if not self._night_switch.get_active():
            return
        # Apply when the slider stops moving
        if self._night_timer:
            GLib.source_remove(self._night_timer)
        self._night_timer = GLib.timeout_add(300, self._apply_night_temperature)

    def _apply_night_temperature(self) -> bool:
        self._night_timer = 0
        kelvin = self._kelvin()
        self._run(lambda: night_light_on(kelvin), _("Night light at {kelvin} K").format(kelvin=kelvin), lambda: None)
        return False
