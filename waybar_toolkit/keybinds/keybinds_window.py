"""Keybinds page — searchable list of the running Hyprland's keybinds."""

from __future__ import annotations

import logging
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.keybinds.backend import (  # noqa: E402
    CATEGORIES,
    Keybind,
    KeybindsError,
    get_binds,
    group_by_category,
    to_markdown,
)
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
/* Only theme colors, so the page follows the user's GTK theme and accent */
.kb-row {
    padding: 7px 10px;
    border-radius: 8px;
}
.kb-row:hover {
    background-color: alpha(@window_fg_color, 0.04);
}
.keycap {
    font-family: monospace;
    font-size: 11px;
    font-weight: bold;
    min-width: 14px;
    padding: 2px 8px;
    border-radius: 6px;
    color: @window_fg_color;
    background-color: alpha(@window_fg_color, 0.06);
    border: 1px solid alpha(@window_fg_color, 0.12);
    border-bottom-width: 2px;
}
.keycap-plus {
    font-size: 10px;
    color: alpha(@window_fg_color, 0.35);
}
.kb-category-row {
    margin: 18px 10px 4px 10px;
    padding-bottom: 6px;
    border-bottom: 1px solid alpha(@window_fg_color, 0.08);
}
.kb-category {
    font-weight: bold;
    font-size: 12px;
    letter-spacing: 0.04em;
    color: @accent_color;
}
.kb-count {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.45);
}
.kb-summary {
    font-size: 13px;
    color: @window_fg_color;
}
.kb-missing {
    font-size: 13px;
    font-style: italic;
    color: alpha(@window_fg_color, 0.5);
}
.kb-flags {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.5);
}
.kb-hint {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.65);
}
.status-bar {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.6);
}
"""

_ALL = N_("All categories")
_DESCRIPTION_HINT = N_(
    "{missing} of {total} keybinds have no description, so Hyprland cannot "
    "say what they do. Add one in hyprland.lua: "
    'hl.bind(keys, dispatcher, {{ description = "Open terminal" }})'
)


class KeybindsPage(Page):
    """Keybinds grouped by category, with search and Markdown export."""

    TITLE = N_("Keybinds")
    DEFAULT_SIZE = (760, 600)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)

        self._binds: list[Keybind] = []
        self._build_ui()
        self._load()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        toolbar.set_margin_start(12)
        toolbar.set_margin_end(12)
        toolbar.set_margin_top(10)
        toolbar.set_margin_bottom(6)

        self._search = Gtk.SearchEntry(placeholder_text=_("Search keys or actions…"))
        self._search.set_hexpand(True)
        self._search.connect("search-changed", lambda *_args: self._rebuild())
        toolbar.append(self._search)

        self._category = Gtk.DropDown.new_from_strings(
            [_(_ALL), *(_(c) for c in CATEGORIES)]
        )
        self._category.connect("notify::selected", lambda *_args: self._rebuild())
        toolbar.append(self._category)

        self._missing_only = Gtk.CheckButton(label=_("Without description"))
        self._missing_only.connect("toggled", lambda *_args: self._rebuild())
        toolbar.append(self._missing_only)

        refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh.set_tooltip_text(_("Reload keybinds from Hyprland"))
        refresh.connect("clicked", lambda *_args: self._load())
        toolbar.append(refresh)

        export = Gtk.Button(label=_("Export…"))
        export.set_tooltip_text(_("Save a Markdown cheatsheet"))
        export.connect("clicked", self._on_export)
        toolbar.append(export)

        self.append(toolbar)

        self._hint = Gtk.Label(xalign=0)
        self._hint.add_css_class("kb-hint")
        self._hint.set_wrap(True)
        self._hint.set_selectable(True)
        self._hint.set_margin_start(12)
        self._hint.set_margin_end(12)
        self._hint.set_margin_bottom(6)
        self._hint.set_visible(False)
        self.append(self._hint)

        self.append(Gtk.Separator())

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        self._list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self._list.set_margin_start(8)
        self._list.set_margin_end(8)
        self._list.set_margin_bottom(12)
        scroll.set_child(self._list)
        self.append(scroll)

        self.append(Gtk.Separator())
        self._status = Gtk.Label(xalign=0)
        self._status.add_css_class("status-bar")
        self._status.set_margin_start(12)
        self._status.set_margin_top(6)
        self._status.set_margin_bottom(6)
        self.append(self._status)

    def _keycaps(self, bind: Keybind) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        box.set_size_request(240, -1)
        box.set_valign(Gtk.Align.CENTER)
        parts = [*bind.modifiers, bind.display_key_label]
        for i, part in enumerate(parts):
            if i:
                plus = Gtk.Label(label="+")
                plus.add_css_class("keycap-plus")
                box.append(plus)
            cap = Gtk.Label(label=part)
            cap.add_css_class("keycap")
            box.append(cap)
        return box

    def _row(self, bind: Keybind) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        row.add_css_class("kb-row")
        row.append(self._keycaps(bind))

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)
        text.set_valign(Gtk.Align.CENTER)
        summary = Gtk.Label(label=bind.display_summary, xalign=0)
        summary.set_wrap(True)
        summary.add_css_class("kb-summary" if bind.has_description else "kb-missing")
        text.append(summary)
        # The description says what the bind does; the dispatcher behind it
        # (e.g. "exec_cmd") is technical, so it only goes in the tooltip.
        if bind.has_description:
            row.set_tooltip_text(
                _("Hyprland dispatcher: {name}").format(
                    name=f"{bind.dispatcher} {bind.arg}".strip()
                )
            )
        details = []
        if bind.submap:
            details.append(_("submap: {name}").format(name=bind.submap))
        details.extend(bind.display_flags)
        if details:
            flags = Gtk.Label(label=" · ".join(details), xalign=0)
            flags.set_wrap(True)
            flags.add_css_class("kb-flags")
            text.append(flags)
        row.append(text)
        return row

    def _category_header(self, category: str, count: int) -> Gtk.Widget:
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("kb-category-row")
        name = Gtk.Label(label=_(category), xalign=0)
        name.add_css_class("kb-category")
        header.append(name)
        number = Gtk.Label(label=str(count), xalign=0)
        number.add_css_class("kb-count")
        header.append(number)
        return header

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------

    def _load(self) -> None:
        try:
            self._binds = get_binds()
        except KeybindsError as exc:
            logger.warning("%s", exc)
            self._binds = []
            self._status.set_text(f"✘ {exc}")
            self._rebuild(keep_status=True)
            return
        missing = sum(not b.has_description for b in self._binds)
        if missing:
            self._hint.set_text(
                _(_DESCRIPTION_HINT).format(missing=missing, total=len(self._binds))
            )
        self._hint.set_visible(bool(missing))
        self._rebuild()

    def _visible_binds(self) -> list[Keybind]:
        query = self._search.get_text()
        selected = self._category.get_selected()
        category = None if selected == 0 else CATEGORIES[selected - 1]
        missing_only = self._missing_only.get_active()
        return [
            b
            for b in self._binds
            if b.matches(query)
            and (category is None or b.category == category)
            and (not missing_only or not b.has_description)
        ]

    def _rebuild(self, keep_status: bool = False) -> None:
        while (child := self._list.get_first_child()) is not None:
            self._list.remove(child)

        visible = self._visible_binds()
        for category, items in group_by_category(visible):
            self._list.append(self._category_header(category, len(items)))
            for bind in items:
                self._list.append(self._row(bind))

        if not visible and self._binds:
            empty = Gtk.Label(label=_("No keybinds match."))
            empty.add_css_class("dim-label")
            empty.set_margin_top(24)
            self._list.append(empty)

        if not keep_status:
            self._status.set_text(
                _("{shown} of {total} keybinds").format(
                    shown=len(visible), total=len(self._binds)
                )
            )

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _on_export(self, _btn) -> None:
        dialog = Gtk.FileDialog(title=_("Export keybinds"))
        dialog.set_initial_name("hyprland-keybinds.md")
        dialog.set_initial_folder(Gio.File.new_for_path(str(Path.home())))
        dialog.save(self.get_root(), None, self._on_export_done)

    def _on_export_done(self, dialog: Gtk.FileDialog, result) -> None:
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return  # cancelled
        path = file.get_path() if file is not None else None
        if not path:
            return
        try:
            Path(path).write_text(to_markdown(self._binds), encoding="utf-8")
        except OSError as exc:
            self._status.set_text("✘ " + _("Could not save: {error}").format(error=exc))
            return
        self._status.set_text(
            "✔ "
            + _("Exported {count} keybinds to {path}").format(
                count=len(self._binds), path=path
            )
        )
