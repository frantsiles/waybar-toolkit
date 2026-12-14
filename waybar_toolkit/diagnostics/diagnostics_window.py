"""Diagnostics page — common session problems, with one-click fixes."""

from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.diagnostics import backend as db  # noqa: E402
from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.utils.background import run_in_background  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.dg-summary { font-size: 16px; font-weight: bold; }
.dg-section { font-weight: bold; font-size: 14px; padding-top: 10px; }
.dg-card {
    border-radius: 10px;
    padding: 10px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.dg-card.dg-error { border-color: alpha(@error_color, 0.6); }
.dg-card.dg-warn { border-color: alpha(@warning_color, 0.6); }
.dg-mark { font-size: 16px; font-weight: bold; min-width: 22px; }
.dg-mark-error { color: @error_color; }
.dg-mark-warn { color: @warning_color; }
.dg-mark-ok { color: @success_color; }
.dg-mark-info, .dg-mark-unknown { color: alpha(@window_fg_color, 0.6); }
.dg-title { font-size: 13px; }
.dg-detail { font-size: 11px; color: alpha(@window_fg_color, 0.7); }
.dg-command { font-family: monospace; font-size: 11px; padding: 4px 8px; border-radius: 6px;
              background-color: alpha(@window_fg_color, 0.07); }
.dg-ok-row { padding: 3px 0; }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""

_MARKS = {db.OK: "✔", db.INFO: "ℹ", db.WARN: "⚠", db.ERROR: "✘", db.UNKNOWN: "?"}

_AREAS = {
    "screens": N_("Screens"),
    "radios": N_("Wi-Fi and Bluetooth"),
    "network": N_("Network"),
    "suspend": N_("Sleep & wake"),
    "gpu": N_("Graphics"),
    "units": N_("Services"),
    "session": N_("Session"),
    "disk": N_("Disk space"),
    "system": N_("System"),
}


class DiagnosticsPage(Page):
    """Checks the things that usually go wrong and fixes what it can."""

    TITLE = N_("Diagnostics")
    DEFAULT_SIZE = (680, 600)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        self._findings: list[db.Finding] = []
        self._busy = False

        head = Gtk.Box(spacing=8)
        for side in ("start", "end", "top"):
            getattr(head, f"set_margin_{side}")(16)
        head.set_margin_bottom(6)
        self._summary = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self._summary.add_css_class("dg-summary")
        head.append(self._summary)
        self._copy_btn = Gtk.Button(label=_("Copy report"))
        self._copy_btn.set_tooltip_text(_("Copy the results as text, to paste in a chat or an issue"))
        self._copy_btn.connect("clicked", self._on_copy)
        head.append(self._copy_btn)
        self._refresh_btn = Gtk.Button(label=_("Check again"))
        self._refresh_btn.add_css_class("suggested-action")
        self._refresh_btn.connect("clicked", lambda *_a: self._run())
        head.append(self._refresh_btn)
        self.append(head)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("start", "end", "bottom"):
            getattr(self._body, f"set_margin_{side}")(16)
        scroll.set_child(self._body)
        self.append(scroll)

        self.append(Gtk.Separator())
        self._status = Gtk.Label(xalign=0, wrap=True)
        self._status.add_css_class("status-bar")
        for side in ("start", "end", "top", "bottom"):
            getattr(self._status, f"set_margin_{side}")(8)
        self.append(self._status)

        self._run()

    # ------------------------------------------------------------------

    def _run(self, message: str | None = None) -> None:
        if self._busy:
            return
        self._busy = True
        self._refresh_btn.set_sensitive(False)
        self._summary.set_text(_("Checking…"))

        def work() -> list[db.Finding]:
            try:
                return db.run_all()
            except Exception as exc:  # noqa: BLE001
                logger.exception("diagnostics")
                return [db.Finding("system", db.UNKNOWN, str(exc))]

        def done(findings: list[db.Finding]) -> bool:
            self._busy = False
            self._refresh_btn.set_sensitive(True)
            self._findings = findings
            self._show(findings)
            if message is not None:
                self._status.set_text(message)
            return False

        run_in_background(work, done, GLib.idle_add)

    def _show(self, findings: list[db.Finding]) -> None:
        child = self._body.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._body.remove(child)
            child = nxt

        problems = [f for f in findings if f.level in (db.ERROR, db.WARN, db.UNKNOWN)]
        notes = [f for f in findings if f.level == db.INFO]
        fine = [f for f in findings if f.level == db.OK]

        if problems:
            self._summary.set_text(_("{n} things to look at").format(n=len(problems)) if len(problems) > 1
                                   else _("1 thing to look at"))
        else:
            self._summary.set_text(_("✔ Everything looks fine"))

        for f in problems + notes:
            self._body.append(self._card(f))

        if fine:
            expander = Gtk.Expander(label=_("Working fine ({n})").format(n=len(fine)))
            expander.set_expanded(not problems and not notes)
            expander.set_margin_top(6)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            box.set_margin_start(6)
            box.set_margin_top(4)
            for f in fine:
                row = Gtk.Box(spacing=8)
                row.add_css_class("dg-ok-row")
                mark = Gtk.Label(label=_MARKS[f.level])
                mark.add_css_class("dg-mark-ok")
                row.append(mark)
                area = Gtk.Label(label=_(_AREAS.get(f.area, f.area)) + ":")
                area.add_css_class("dg-detail")
                row.append(area)
                text = Gtk.Label(label=f.title, xalign=0, wrap=True, hexpand=True)
                text.add_css_class("dg-title")
                row.append(text)
                box.append(row)
            expander.set_child(box)
            self._body.append(expander)

    def _card(self, f: db.Finding) -> Gtk.Widget:
        card = Gtk.Box(spacing=10)
        card.add_css_class("dg-card")
        if f.level in (db.ERROR, db.WARN):
            card.add_css_class(f"dg-{f.level}")
        mark = Gtk.Label(label=_MARKS[f.level], valign=Gtk.Align.START)
        mark.add_css_class("dg-mark")
        mark.add_css_class(f"dg-mark-{f.level}")
        card.append(mark)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        area = Gtk.Label(label=_(_AREAS.get(f.area, f.area)), xalign=0)
        area.add_css_class("dg-detail")
        text.append(area)
        title = Gtk.Label(label=f.title, xalign=0, wrap=True, selectable=True)
        title.add_css_class("dg-title")
        text.append(title)
        if f.detail:
            detail = Gtk.Label(label=f.detail, xalign=0, wrap=True)
            detail.add_css_class("dg-detail")
            text.append(detail)
        if f.command:
            line = Gtk.Box(spacing=6)
            cmd = Gtk.Label(label=f.command, xalign=0, wrap=True, selectable=True, hexpand=True)
            cmd.add_css_class("dg-command")
            line.append(cmd)
            copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER)
            copy.set_tooltip_text(_("Copy command"))
            copy.connect("clicked", lambda *_a, c=f.command: self._copy(c, _("Command copied")))
            line.append(copy)
            text.append(line)
        card.append(text)

        if f.fixes:
            buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.CENTER)
            for fix in f.fixes:
                btn = Gtk.Button(label=fix.label)
                btn.connect("clicked", self._on_fix, fix)
                buttons.append(btn)
            card.append(buttons)
        return card

    # ------------------------------------------------------------------

    def _on_fix(self, button: Gtk.Button, fix: db.Fix) -> None:
        button.set_sensitive(False)
        self._status.set_text(_("Working on it…"))

        def work() -> str | None:
            try:
                return db.apply_fix(fix)
            except Exception as exc:  # noqa: BLE001
                logger.exception("fix %s", fix)
                return str(exc)

        def done(error: str | None) -> bool:
            msg = ("✘ " + error) if error else _("✔ Done.")
            # Give Wi-Fi / services a moment before checking again
            GLib.timeout_add(1500, lambda: (self._run(msg), False)[1])
            self._status.set_text(msg)
            return False

        run_in_background(work, done, GLib.idle_add)

    def _copy(self, text: str, message: str) -> None:
        self.get_clipboard().set(text)
        self._status.set_text(message)

    def _on_copy(self, *_args) -> None:
        if self._findings:
            self._copy(db.report(self._findings), _("Report copied to the clipboard"))
