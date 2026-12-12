"""Default Apps window — pick which application opens each kind of file."""

from __future__ import annotations

import logging

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from waybar_toolkit.defaults.backend import (  # noqa: E402
    CATEGORIES,
    AppEntry,
    CategoryState,
    DefaultAppsBackend,
    DefaultAppsError,
    display_labels,
    overriding_mimeapps_files,
)
from waybar_toolkit.i18n import N_, _  # noqa: E402
from waybar_toolkit.utils.page import Page  # noqa: E402

logger = logging.getLogger(__name__)

CSS = """
.defaults-icon {
    font-size: 22px;
    min-width: 36px;
}
.defaults-label {
    font-size: 13px;
    font-weight: bold;
}
.defaults-types {
    font-size: 10px;
    color: alpha(@window_fg_color, 0.55);
}
.defaults-mixed {
    font-size: 10px;
    color: @warning_color;
}
.status-bar {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.6);
}
"""

_NONE_LABEL = N_("— None —")


class DefaultAppsPage(Page):
    """One row per category with a dropdown of the apps that can handle it."""

    TITLE = N_("Default Apps")
    DEFAULT_SIZE = (620, 600)
    CSS = CSS

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(app)


        self._backend = DefaultAppsBackend()
        self._build_ui()
        self._load()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root.set_vexpand(True)
        self.append(root)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.set_margin_start(12)
        header.set_margin_end(12)
        header.set_margin_top(8)
        header.set_margin_bottom(8)
        title = Gtk.Label(label=_("Choose which app opens each kind of file or link"))
        title.set_halign(Gtk.Align.START)
        title.set_hexpand(True)
        title.add_css_class("dim-label")
        header.append(title)
        refresh = Gtk.Button(label=_("⟳ Refresh"))
        refresh.connect("clicked", lambda *_args: self._load())
        header.append(refresh)
        root.append(header)

        self._warning = Gtk.Label()
        self._warning.add_css_class("defaults-mixed")
        self._warning.set_wrap(True)
        self._warning.set_xalign(0)
        self._warning.set_margin_start(12)
        self._warning.set_margin_end(12)
        self._warning.set_visible(False)
        root.append(self._warning)

        root.append(Gtk.Separator())

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        self._list = Gtk.ListBox()
        self._list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._list.add_css_class("boxed-list")
        self._list.set_margin_start(12)
        self._list.set_margin_end(12)
        self._list.set_margin_top(12)
        self._list.set_margin_bottom(12)
        scroll.set_child(self._list)
        root.append(scroll)

        root.append(Gtk.Separator())
        self._status = Gtk.Label(label="")
        self._status.add_css_class("status-bar")
        self._status.set_halign(Gtk.Align.START)
        self._status.set_margin_start(12)
        self._status.set_margin_end(12)
        self._status.set_margin_top(6)
        self._status.set_margin_bottom(6)
        root.append(self._status)

    def _build_row(self, state: CategoryState) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.set_margin_start(10)
        row.set_margin_end(10)
        row.set_margin_top(8)
        row.set_margin_bottom(8)

        icon = Gtk.Label(label=state.category.icon)
        icon.add_css_class("defaults-icon")
        row.append(icon)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)
        label = Gtk.Label(label=_(state.category.label), xalign=0)
        label.add_css_class("defaults-label")
        text.append(label)
        types = Gtk.Label(label=", ".join(state.category.mime_types), xalign=0)
        types.add_css_class("defaults-types")
        types.set_wrap(True)
        text.append(types)
        mixed = Gtk.Label(
            label=_(
                "⚠ Some of these types open with a different app — "
                "pick one to unify them"
            ),
            xalign=0,
        )
        mixed.add_css_class("defaults-mixed")
        mixed.set_wrap(True)
        mixed.set_visible(state.mixed)
        text.append(mixed)
        row.append(text)

        # Dropdown entries: candidates, plus the current default or "None"
        # when it is not among them, so the shown value is always truthful.
        options: list[AppEntry | None] = list(state.candidates)
        labels = display_labels(state.candidates)
        ids = [a.app_id for a in state.candidates]
        if state.current is None:
            options.insert(0, None)
            labels.insert(0, _(_NONE_LABEL))
            selected = 0
        elif state.current in ids:
            selected = ids.index(state.current)
        else:
            options.insert(0, None)
            labels.insert(0, state.current)
            selected = 0

        dropdown = Gtk.DropDown.new_from_strings(labels)
        dropdown.set_valign(Gtk.Align.CENTER)
        dropdown.set_size_request(220, -1)
        dropdown.set_sensitive(bool(state.candidates))
        dropdown.set_selected(selected)
        # Connect after set_selected so building the row changes nothing
        dropdown.connect(
            "notify::selected", self._on_selected, state, options, mixed
        )
        row.append(dropdown)
        return row

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------

    def _load(self) -> None:
        while (child := self._list.get_first_child()) is not None:
            self._list.remove(child)

        try:
            states = self._backend.get_all(CATEGORIES)
        except Exception:
            logger.exception("Could not read default applications")
            self._set_status("✘ " + _("Could not read default applications"))
            return

        for state in states:
            self._list.append(self._build_row(state))

        overriding = overriding_mimeapps_files()
        if overriding:
            names = ", ".join(str(p) for p in overriding)
            self._warning.set_text(
                _(
                    "⚠ {names} exists and takes precedence over mimeapps.list; "
                    "entries there may override the choices made here."
                ).format(names=names)
            )
        self._warning.set_visible(bool(overriding))
        self._set_status(_("{count} categories loaded").format(count=len(states)))

    def _on_selected(
        self,
        dropdown: Gtk.DropDown,
        _param,
        state: CategoryState,
        options: list[AppEntry | None],
        mixed_label: Gtk.Label,
    ) -> None:
        app = options[dropdown.get_selected()]
        if app is None:
            return  # "None" / unknown placeholder: nothing to apply
        try:
            changed = self._backend.set_default(state.category, app)
        except DefaultAppsError as exc:
            self._set_status(f"✘ {exc}")
            return
        unchanged = len(state.category.mime_types) - len(changed)
        mixed_label.set_visible(self._backend.get_state(state.category).mixed)
        msg = f"✔ {_(state.category.label)} → {app.name}"
        if unchanged:
            msg += " " + _("({count} type(s) not supported by this app)").format(
                count=unchanged
            )
        self._set_status(msg)

    def _set_status(self, msg: str) -> None:
        self._status.set_text(msg)
