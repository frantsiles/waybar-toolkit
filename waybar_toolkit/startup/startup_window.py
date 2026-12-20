"""Startup Apps page — what Hyprland launches when the session starts."""

from __future__ import annotations

import logging
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.startup import backend as sb  # noqa: E402
from waybar_toolkit.utils.background import run_in_background  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.su-intro { font-size: 11px; color: alpha(@window_fg_color, 0.65); }
.su-card {
    border-radius: 10px;
    padding: 2px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.su-row { padding: 6px 0; }
.su-cmd { font-family: monospace; font-size: 12px; }
.su-off { color: alpha(@window_fg_color, 0.45); }
.su-state { font-size: 10px; color: alpha(@window_fg_color, 0.6); }
.su-dot { font-size: 12px; min-width: 16px; }
.su-running { color: @success_color; }
.su-stopped { color: alpha(@window_fg_color, 0.35); }
.su-empty { font-size: 12px; color: alpha(@window_fg_color, 0.55); padding: 16px; }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""

_STATE_TEXT = {
    sb.RUNNING: N_("running"),
    sb.STOPPED: N_("not running"),
    sb.ONE_SHOT: N_("runs once"),
    sb.UNKNOWN: N_("uses a variable — status unknown"),
}
_DOT = {sb.RUNNING: "●", sb.STOPPED: "○", sb.ONE_SHOT: "↻", sb.UNKNOWN: "?"}


def _home(path: Path) -> str:
    return str(path).replace(str(Path.home()), "~", 1)


class StartupPage(Page):
    """Turn startup programs on/off, add or remove them, start/stop now."""

    TITLE = N_("Startup Apps")
    DEFAULT_SIZE = (760, 600)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        self._path, self._fmt = sb.config_file()
        self._orig = ""
        self._text = ""
        self._states: dict[str, str] = {}  # command label -> state

        intro = Gtk.Label(
            label=_(
                "Programs Hyprland starts when you log in, from {file}. "
                "The switch decides whether it starts next time (turning it off "
                "comments the line out); Start and Stop act right now."
            ).format(file=_home(self._path)),
            xalign=0,
        )
        intro.add_css_class("su-intro")
        intro.set_wrap(True)
        for side in ("start", "end", "top"):
            getattr(intro, f"set_margin_{side}")(14 if side != "top" else 10)
        self.append(intro)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("start", "end", "top", "bottom"):
            getattr(body, f"set_margin_{side}")(14 if side != "top" else 10)
        self._card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._card.add_css_class("su-card")
        body.append(self._card)

        add_box = Gtk.Box(spacing=8)
        self._entry = Gtk.Entry(hexpand=True)
        self._entry.set_placeholder_text(_("Command to start at login, e.g. nm-applet --indicator"))
        self._entry.connect("activate", self._on_add)
        add_box.append(self._entry)
        add_btn = Gtk.Button(label=_("Add"))
        add_btn.connect("clicked", self._on_add)
        add_box.append(add_btn)
        body.append(add_box)
        scroll.set_child(body)
        self.append(scroll)

        self.append(Gtk.Separator())
        bar = Gtk.Box(spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(bar, f"set_margin_{side}")(8)
        self._status = Gtk.Label(xalign=0, hexpand=True)
        self._status.add_css_class("status-bar")
        self._status.set_wrap(True)
        bar.append(self._status)

        refresh = Gtk.Button(icon_name="view-refresh-symbolic")
        refresh.set_tooltip_text(_("Reload the config and the running state"))
        refresh.connect("clicked", lambda *_args: self._load())
        bar.append(refresh)
        self._discard_btn = Gtk.Button(label=_("Discard"))
        self._discard_btn.set_tooltip_text(_("Forget unsaved changes"))
        self._discard_btn.connect("clicked", self._on_discard)
        bar.append(self._discard_btn)
        self._save_btn = Gtk.Button(label=_("Save"))
        self._save_btn.add_css_class("suggested-action")
        self._save_btn.set_tooltip_text(_("Write the changes to your Hyprland config (a backup is made first)"))
        self._save_btn.connect("clicked", self._on_save)
        bar.append(self._save_btn)
        self.append(bar)

        self._load()

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def _load(self) -> None:
        try:
            text = self._path.read_text(encoding="utf-8")
        except OSError as exc:
            self._orig = self._text = ""
            self._render()
            self._status.set_text("✘ " + _("Could not read {file}: {error}").format(
                file=_home(self._path), error=exc.strerror or exc))
            return
        self._orig = self._text = text
        self._render()
        self._refresh_states()

    def _refresh_states(self) -> None:
        entries = sb.parse(self._text, self._fmt).entries

        def work() -> dict[str, str]:
            by_line = sb.states(entries)
            return {e.label: by_line[e.line] for e in entries}

        def done(result: dict[str, str]) -> bool:
            self._states = result
            self._render()
            return False

        run_in_background(work, done, GLib.idle_add)

    # ------------------------------------------------------------------
    # Rows
    # ------------------------------------------------------------------

    def _render(self) -> None:
        while (child := self._card.get_first_child()) is not None:
            self._card.remove(child)
        auto = sb.parse(self._text, self._fmt)
        if not auto.entries:
            empty = Gtk.Label(label=_("Nothing starts with Hyprland yet. Add a command below."))
            empty.add_css_class("su-empty")
            empty.set_wrap(True)
            self._card.append(empty)
        for i, entry in enumerate(auto.entries):
            if i:
                self._card.append(Gtk.Separator())
            self._card.append(self._row(entry))
        dirty = self._text != self._orig
        self._save_btn.set_sensitive(dirty)
        self._discard_btn.set_sensitive(dirty)
        running = sum(1 for e in auto.entries if self._states.get(e.label) == sb.RUNNING)
        enabled = sum(1 for e in auto.entries if e.enabled)
        summary = _("{enabled} of {total} start at login · {running} running now").format(
            enabled=enabled, total=len(auto.entries), running=running)
        if dirty:
            summary = _("Unsaved changes") + " · " + summary
        self._status.set_text(summary)

    def _row(self, entry: sb.Entry) -> Gtk.Widget:
        state = self._states.get(entry.label)
        row = Gtk.Box(spacing=10)
        row.add_css_class("su-row")

        dot = Gtk.Label(label=_DOT.get(state, "·"))
        dot.add_css_class("su-dot")
        dot.add_css_class("su-running" if state == sb.RUNNING else "su-stopped")
        row.append(dot)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        cmd = Gtk.Label(label=entry.label, xalign=0)
        cmd.add_css_class("su-cmd")
        cmd.set_ellipsize(Pango.EllipsizeMode.END)
        cmd.set_tooltip_text(entry.label)
        if not entry.enabled:
            cmd.add_css_class("su-off")
        text.append(cmd)
        parts = [_(_STATE_TEXT[state])] if state in _STATE_TEXT else []
        if not entry.enabled:
            parts.insert(0, _("off at login"))
        hint = Gtk.Label(label=" · ".join(parts), xalign=0)
        hint.add_css_class("su-state")
        text.append(hint)
        row.append(text)

        if entry.command is not None and state in (sb.RUNNING, sb.STOPPED):
            if state == sb.RUNNING:
                act = Gtk.Button(label=_("Stop"))
                act.set_tooltip_text(_("Stop it now (it still starts at the next login if the switch is on)"))
                act.connect("clicked", lambda *_args, c=entry.command: self._stop(c))
            else:
                act = Gtk.Button(label=_("Start"))
                act.set_tooltip_text(_("Start it now"))
                act.connect("clicked", lambda *_args, c=entry.command: self._start(c))
            act.set_valign(Gtk.Align.CENTER)
            row.append(act)
        elif entry.command is not None and state == sb.ONE_SHOT:
            act = Gtk.Button(label=_("Run"))
            act.set_tooltip_text(_("Run it once now"))
            act.set_valign(Gtk.Align.CENTER)
            act.connect("clicked", lambda *_args, c=entry.command: self._start(c))
            row.append(act)

        switch = Gtk.Switch(active=entry.enabled, valign=Gtk.Align.CENTER)
        switch.set_tooltip_text(_("Start at login"))
        switch.connect("state-set", lambda _sw, on, e=entry: self._toggle(e, on))
        row.append(switch)

        remove = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER)
        remove.add_css_class("flat")
        remove.set_tooltip_text(_("Remove from startup"))
        remove.connect("clicked", lambda *_args, e=entry: self._remove(e))
        row.append(remove)
        return row

    # ------------------------------------------------------------------
    # Edits (in memory until Save)
    # ------------------------------------------------------------------

    def _edit(self, new_text: str) -> None:
        self._text = new_text
        GLib.idle_add(lambda: (self._render(), False)[1])

    def _toggle(self, entry: sb.Entry, on: bool) -> bool:
        if on != entry.enabled:
            self._edit(sb.set_enabled(self._text, entry, on, self._fmt))
        return False

    def _remove(self, entry: sb.Entry) -> None:
        self._edit(sb.remove(self._text, entry))

    def _on_add(self, *_args) -> None:
        command = self._entry.get_text().strip()
        error = sb.validate_command(command)
        if error:
            self._status.set_text("✘ " + error)
            return
        if any(e.command == command for e in sb.parse(self._text, self._fmt).entries):
            self._status.set_text("✘ " + _("That command is already in the list."))
            return
        self._entry.set_text("")
        self._edit(sb.add(self._text, command, self._fmt))
        self._refresh_states()

    def _on_discard(self, _btn) -> None:
        self._text = self._orig
        self._render()

    def _on_save(self, _btn) -> None:
        try:
            on_disk = self._path.read_text(encoding="utf-8") if self._path.exists() else ""
            if on_disk != self._orig:
                self._status.set_text("✘ " + _(
                    "{file} changed outside the toolkit; press Refresh and redo your changes."
                ).format(file=_home(self._path)))
                return
            if self._path.exists():
                backup = sb.save(self._path, self._text)
            else:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._path.write_text(self._text, encoding="utf-8")
                backup = None
        except OSError as exc:
            self._status.set_text("✘ " + _("Could not save: {error}").format(error=exc))
            return
        self._orig = self._text
        self._render()
        msg = _("✔ Saved to {file}; applies at the next login.").format(file=_home(self._path))
        if backup is not None:
            msg += " " + _("Backup: {name}").format(name=backup.name)
        self._status.set_text(msg)

    # ------------------------------------------------------------------
    # Right now
    # ------------------------------------------------------------------

    def _start(self, command: str) -> None:
        try:
            sb.start_now(command)
        except OSError as exc:
            self._status.set_text("✘ " + _("Could not start: {error}").format(error=exc))
            return
        self._status.set_text(_("Started {command}").format(command=command))
        GLib.timeout_add(900, lambda: (self._refresh_states(), False)[1])

    def _stop(self, command: str) -> None:
        def work() -> int:
            return sb.stop_now(command)

        def done(count: int) -> bool:
            self._status.set_text(_("Stopped {command}").format(command=command) if count
                                  else _("{command} was not running").format(command=command))
            GLib.timeout_add(700, lambda: (self._refresh_states(), False)[1])
            return False

        run_in_background(work, done, GLib.idle_add)
