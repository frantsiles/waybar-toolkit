"""Waybar page tab: catalog of ready-made modules."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.waybar import catalog as wc  # noqa: E402
from waybar_toolkit.waybar.config_backend import ALIGN_KEYS, WaybarConfig  # noqa: E402

COLUMN_LABELS = {
    "modules-left": N_("Left"),
    "modules-center": N_("Center"),
    "modules-right": N_("Right"),
}

CSS = """
.cat-section { font-weight: bold; font-size: 13px; padding: 10px 0 4px 0; }
.cat-row { padding: 6px 4px; }
.cat-title { font-size: 13px; }
.cat-module { font-family: monospace; font-size: 11px; color: alpha(@window_fg_color, 0.55); }
.cat-desc { font-size: 11px; color: alpha(@window_fg_color, 0.65); }
.cat-badge {
    font-size: 10px; padding: 1px 6px; border-radius: 6px;
    background-color: alpha(@accent_bg_color, 0.25);
}
.cat-missing { font-size: 10px; color: @warning_color; }
"""


class CatalogView(Gtk.Box):
    """Search templates and add them to a column of the current bar."""

    def __init__(
        self,
        get_config: Callable[[], WaybarConfig | None],
        on_added: Callable[[str, str, bool], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._get_config = get_config
        self._on_added = on_added
        for side in ("start", "end", "top"):
            getattr(self, f"set_margin_{side}")(12 if side != "top" else 8)

        top = Gtk.Box(spacing=8)
        self._search = Gtk.SearchEntry(hexpand=True)
        self._search.set_placeholder_text(_("Search modules (battery, network, clock…)"))
        self._search.connect("search-changed", lambda *_args: self.refresh())
        top.append(self._search)
        self._only_new = Gtk.CheckButton(label=_("Hide modules already in the bar"))
        self._only_new.connect("toggled", lambda *_args: self.refresh())
        top.append(self._only_new)
        self.append(top)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._list.set_margin_bottom(8)
        scroll.set_child(self._list)
        self.append(scroll)
        self.refresh()

    def refresh(self) -> None:
        while (child := self._list.get_first_child()) is not None:
            self._list.remove(child)
        config = self._get_config()
        used = config.module_names() if config else set()
        query = self._search.get_text().strip()
        shown = 0
        for category in wc.CATEGORIES:
            items = [
                t for t in wc.TEMPLATES
                if t.category == category and wc.matches(t, query, _)
                and not (self._only_new.get_active() and t.module in used)
            ]
            if not items:
                continue
            header = Gtk.Label(label=_(category), xalign=0)
            header.add_css_class("cat-section")
            self._list.append(header)
            for template in items:
                self._list.append(self._row(template, template.module in used, config is not None))
                shown += 1
        if not shown:
            empty = Gtk.Label(label=_("No module matches."), xalign=0)
            empty.add_css_class("cat-desc")
            self._list.append(empty)

    def _row(self, template: wc.Template, in_bar: bool, can_add: bool) -> Gtk.Widget:
        row = Gtk.Box(spacing=10)
        row.add_css_class("cat-row")
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        title_line = Gtk.Box(spacing=6)
        title = Gtk.Label(label=_(template.title), xalign=0)
        title.add_css_class("cat-title")
        title_line.append(title)
        module = Gtk.Label(label=template.module, xalign=0)
        module.add_css_class("cat-module")
        title_line.append(module)
        if in_bar:
            badge = Gtk.Label(label=_("in your bar"))
            badge.add_css_class("cat-badge")
            title_line.append(badge)
        text.append(title_line)
        desc = Gtk.Label(label=_(template.description), xalign=0, wrap=True)
        desc.add_css_class("cat-desc")
        text.append(desc)
        if not template.available():
            missing = Gtk.Label(label="⚠ " + _(template.requirement), xalign=0)
            missing.add_css_class("cat-missing")
            text.append(missing)
        row.append(text)

        column = Gtk.DropDown.new_from_strings([_(COLUMN_LABELS[k]) for k in ALIGN_KEYS])
        column.set_selected(ALIGN_KEYS.index(template.default_column))
        column.set_valign(Gtk.Align.CENTER)
        column.set_tooltip_text(_("Column"))
        row.append(column)
        add = Gtk.Button(label=_("Add another") if in_bar else _("Add"))
        add.set_valign(Gtk.Align.CENTER)
        add.set_sensitive(can_add)
        add.connect("clicked", lambda *_args, t=template, c=column: self._add(t, ALIGN_KEYS[c.get_selected()]))
        row.append(add)
        return row

    def _add(self, template: wc.Template, align: str) -> None:
        config = self._get_config()
        if config is None:
            return
        name = wc.free_name(template.module, config.module_names())
        created = False
        if not config.has_definition(name):
            config.set_definition(name, template.settings)
            created = True
        config.set_modules(align, [*config.get_modules(align), name])
        self._on_added(name, align, created)
        self.refresh()
