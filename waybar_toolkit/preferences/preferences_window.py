"""Settings page — preferences of Waybar Toolkit itself (language…)."""

from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from waybar_toolkit.i18n import AUTO, LANGUAGES, N_, _, set_language, system_language  # noqa: E402
from waybar_toolkit.settings import SETTINGS_FILE, load_settings, save_setting  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.pref-section { font-weight: bold; font-size: 14px; padding-top: 10px; }
.pref-card {
    border-radius: 10px;
    padding: 10px 12px;
    background-color: alpha(@window_fg_color, 0.04);
    border: 1px solid alpha(@window_fg_color, 0.08);
}
.pref-label { font-size: 13px; }
.pref-hint { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""


class PreferencesPage(Page):
    """Language and other app preferences."""

    TITLE = N_("Settings")
    DEFAULT_SIZE = (620, 420)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("start", "end", "bottom"):
            getattr(body, f"set_margin_{side}")(16)
        body.set_margin_top(8)
        self.append(body)

        header = Gtk.Label(label=_("Language"), xalign=0)
        header.add_css_class("pref-section")
        body.append(header)

        card = Gtk.Box(spacing=12)
        card.add_css_class("pref-card")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        label = Gtk.Label(label=_("Interface language"), xalign=0)
        label.add_css_class("pref-label")
        text.append(label)
        hint = Gtk.Label(
            label=_("Automatic follows the system language ({lang}).").format(
                lang=LANGUAGES[system_language()]
            ),
            xalign=0,
        )
        hint.add_css_class("pref-hint")
        hint.set_wrap(True)
        text.append(hint)
        card.append(text)

        self._codes = [AUTO, *LANGUAGES]
        names = [_("Automatic"), *LANGUAGES.values()]
        self._dropdown = Gtk.DropDown.new_from_strings(names)
        self._dropdown.set_valign(Gtk.Align.CENTER)
        current = load_settings().get("language", AUTO)
        self._dropdown.set_selected(self._codes.index(current) if current in self._codes else 0)
        self._dropdown.connect("notify::selected", self._on_language)
        card.append(self._dropdown)
        body.append(card)

        saved = Gtk.Label(
            label=_("Saved in {path}").format(path=str(SETTINGS_FILE).replace(str(SETTINGS_FILE.home()), "~")),
            xalign=0,
        )
        saved.add_css_class("pref-hint")
        body.append(saved)

    def _on_language(self, dropdown: Gtk.DropDown, _pspec) -> None:
        code = self._codes[dropdown.get_selected()]
        try:
            save_setting("language", code)
        except OSError as exc:
            logger.warning("Could not save the language: %s", exc)
        set_language(code)
        root = self.get_root()
        retranslate = getattr(root, "retranslate", None)
        if callable(retranslate):
            retranslate()
