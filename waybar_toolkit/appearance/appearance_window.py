"""Appearance page — GTK theme, light/dark, icons, cursor and fonts."""

from __future__ import annotations

import logging
import shutil
import subprocess

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from waybar_toolkit.appearance import backend as ab  # noqa: E402
from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.utils.background import run_in_background  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.ap-section { font-weight: bold; font-size: 14px; padding-top: 10px; }
.ap-card {
    border-radius: 10px;
    padding: 4px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.ap-row { padding: 8px 0; }
.ap-label { font-size: 13px; }
.ap-hint { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""

_SCHEMES = (
    (ab.DARK, N_("Dark")),
    (ab.LIGHT, N_("Light")),
    (ab.DEFAULT, N_("App default")),
)


class AppearancePage(Page):
    """Look of GTK apps and the cursor, applied live and saved."""

    TITLE = N_("Appearance")
    DEFAULT_SIZE = (680, 600)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        self._original = ab.read_current()  # for Revert
        self._applied = self._original  # what the system has now
        self._loading = True

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        for side in ("start", "end", "bottom"):
            getattr(body, f"set_margin_{side}")(16)
        body.set_margin_top(6)
        scroll.set_child(body)
        self.append(scroll)

        cur = self._original
        self._gtk_theme = self._dropdown(ab.list_gtk_themes(), cur.gtk_theme)
        self._scheme = Gtk.DropDown.new_from_strings([_(label) for _code, label in _SCHEMES])
        codes = [code for code, _label in _SCHEMES]
        self._scheme.set_selected(codes.index(cur.color_scheme) if cur.color_scheme in codes else 2)
        self._scheme.connect("notify::selected", self._changed)
        body.append(self._section(_("Theme")))
        body.append(self._card([
            (_("GTK 3 theme"), _("Look of GTK 3 apps (GTK 4 apps use their own, following light/dark)"),
             self._gtk_theme),
            (_("Style"), _("Light or dark for apps that support it"), self._scheme),
        ]))

        self._icons = self._dropdown(ab.list_icon_themes(), cur.icon_theme)
        body.append(self._section(_("Icons")))
        body.append(self._card([(_("Icon theme"), None, self._icons)]))

        self._cursor = self._dropdown(ab.list_cursor_themes(), cur.cursor_theme)
        self._cursor_size = Gtk.SpinButton.new_with_range(16, 96, 4)
        self._cursor_size.set_value(cur.cursor_size)
        self._cursor_size.set_valign(Gtk.Align.CENTER)
        self._cursor_size.connect("value-changed", self._changed)
        body.append(self._section(_("Cursor")))
        body.append(self._card([
            (_("Cursor theme"), _("Also saved in Hyprland's config so it stays after a restart"),
             self._cursor),
            (_("Cursor size"), None, self._cursor_size),
        ]))

        self._font = self._font_button(cur.font)
        self._mono = self._font_button(cur.monospace_font)
        body.append(self._section(_("Fonts")))
        body.append(self._card([
            (_("Interface font"), None, self._font),
            (_("Monospace font"), _("Terminals and code"), self._mono),
        ]))

        if shutil.which("nwg-look"):
            more = Gtk.Button(label=_("More options in nwg-look…"))
            more.set_halign(Gtk.Align.START)
            more.set_margin_top(10)
            more.connect("clicked", self._on_nwg_look)
            body.append(more)

        self.append(Gtk.Separator())
        bar = Gtk.Box(spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(bar, f"set_margin_{side}")(8)
        self._status = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self._status.add_css_class("status-bar")
        bar.append(self._status)
        self._revert_btn = Gtk.Button(label=_("Revert"))
        self._revert_btn.set_tooltip_text(_("Go back to how it was when you opened this page"))
        self._revert_btn.connect("clicked", self._on_revert)
        bar.append(self._revert_btn)
        self._apply_btn = Gtk.Button(label=_("Apply"))
        self._apply_btn.add_css_class("suggested-action")
        self._apply_btn.set_tooltip_text(_("Apply now to running apps and save it"))
        self._apply_btn.connect("clicked", self._on_apply)
        bar.append(self._apply_btn)
        self.append(bar)

        self._loading = False
        self._update()

    # ------------------------------------------------------------------
    # Widgets
    # ------------------------------------------------------------------

    @staticmethod
    def _section(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("ap-section")
        return label

    @staticmethod
    def _card(rows: list[tuple[str, str | None, Gtk.Widget]]) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("ap-card")
        for i, (title, hint, widget) in enumerate(rows):
            if i:
                card.append(Gtk.Separator())
            row = Gtk.Box(spacing=12)
            row.add_css_class("ap-row")
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            label = Gtk.Label(label=title, xalign=0)
            label.add_css_class("ap-label")
            text.append(label)
            if hint:
                h = Gtk.Label(label=hint, xalign=0, wrap=True)
                h.add_css_class("ap-hint")
                text.append(h)
            row.append(text)
            widget.set_valign(Gtk.Align.CENTER)
            row.append(widget)
            card.append(row)
        return card

    def _dropdown(self, names: list[str], current: str) -> Gtk.DropDown:
        if current and current not in names:
            names = [current, *names]  # keep a value we couldn't find on disk
        dropdown = Gtk.DropDown.new_from_strings(names or [current])
        dropdown.names = names or [current]  # type: ignore[attr-defined]
        if current in dropdown.names:  # type: ignore[attr-defined]
            dropdown.set_selected(dropdown.names.index(current))  # type: ignore[attr-defined]
        dropdown.set_size_request(220, -1)
        dropdown.connect("notify::selected", self._changed)
        return dropdown

    def _font_button(self, current: str) -> Gtk.FontDialogButton:
        button = Gtk.FontDialogButton(dialog=Gtk.FontDialog())
        button.set_font_desc(Pango.FontDescription.from_string(current))
        button.set_use_font(True)
        button.set_level(Gtk.FontLevel.FONT)
        button.connect("notify::font-desc", self._changed)
        return button

    @staticmethod
    def _selected(dropdown: Gtk.DropDown) -> str:
        names = dropdown.names  # type: ignore[attr-defined]
        index = dropdown.get_selected()
        return names[index] if index < len(names) else names[0]

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def _chosen(self) -> ab.Appearance:
        return ab.Appearance(
            gtk_theme=self._selected(self._gtk_theme),
            icon_theme=self._selected(self._icons),
            cursor_theme=self._selected(self._cursor),
            cursor_size=int(self._cursor_size.get_value()),
            font=self._font.get_font_desc().to_string(),
            monospace_font=self._mono.get_font_desc().to_string(),
            color_scheme=_SCHEMES[self._scheme.get_selected()][0],
        )

    def _show(self, value: ab.Appearance) -> None:
        self._loading = True
        for dropdown, name in ((self._gtk_theme, value.gtk_theme), (self._icons, value.icon_theme),
                               (self._cursor, value.cursor_theme)):
            names = dropdown.names  # type: ignore[attr-defined]
            if name in names:
                dropdown.set_selected(names.index(name))
        codes = [code for code, _label in _SCHEMES]
        self._scheme.set_selected(codes.index(value.color_scheme) if value.color_scheme in codes else 2)
        self._cursor_size.set_value(value.cursor_size)
        self._font.set_font_desc(Pango.FontDescription.from_string(value.font))
        self._mono.set_font_desc(Pango.FontDescription.from_string(value.monospace_font))
        self._loading = False
        self._update()

    def _changed(self, *_args) -> None:
        if not self._loading:
            self._update()

    def _update(self) -> None:
        chosen = self._chosen()
        self._apply_btn.set_sensitive(chosen != self._applied)
        self._revert_btn.set_sensitive(self._applied != self._original or chosen != self._original)
        if chosen != self._applied:
            self._status.set_text(_("Changes not applied yet"))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _run_apply(self, target: ab.Appearance, done_msg: str) -> None:
        previous = self._applied
        self._apply_btn.set_sensitive(False)
        self._revert_btn.set_sensitive(False)
        self._status.set_text(_("Applying…"))

        def work() -> ab.ApplyResult:
            return ab.apply(target, previous)

        def done(result: ab.ApplyResult) -> bool:
            self._applied = target
            if result.errors:
                self._status.set_text("✘ " + "; ".join(result.errors))
            else:
                msg = done_msg
                if result.changed:
                    msg += " " + _("Saved in: {files}").format(files=", ".join(result.changed))
                if result.backup is not None:
                    msg += " " + _("(backup: {name})").format(name=result.backup.name)
                self._status.set_text(msg)
            self._update()
            return False

        run_in_background(work, done, GLib.idle_add)

    def _on_apply(self, *_args) -> None:
        self._run_apply(self._chosen(), _("✔ Applied."))

    def _on_revert(self, *_args) -> None:
        self._show(self._original)
        if self._applied != self._original:
            self._run_apply(self._original, _("✔ Back to how it was."))

    def _on_nwg_look(self, *_args) -> None:
        try:
            subprocess.Popen(["nwg-look"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            self._status.set_text("✘ " + str(exc))
