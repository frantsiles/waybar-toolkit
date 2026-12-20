"""Waybar page tab: edit style.css, check it and apply it live."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from waybar_toolkit.i18n import _  # noqa: E402
from waybar_toolkit.waybar import style_backend as sb  # noqa: E402
from waybar_toolkit.waybar.config_backend import WaybarConfig  # noqa: E402

CSS = """
.style-editor { font-family: monospace; font-size: 12px; }
.style-issues { font-size: 11px; color: @warning_color; }
.style-ok { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""

# GTK 4 rejects these, but Waybar (GTK 3) understands them
_GTK3_ONLY = ("-gtk-icon-effect", "-gtk-icon-shadow", "-gtk-outline", "OpenType tag", "-GtkWidget")


def css_issues(css: str) -> list[tuple[int, str]]:
    """(line, message) of CSS problems GTK finds, minus GTK 3-only noise."""
    issues: list[tuple[int, str]] = []
    provider = Gtk.CssProvider()

    def _on_error(_provider, section, error) -> None:
        if not any(token in error.message for token in _GTK3_ONLY):
            issues.append((section.get_start_location().lines + 1, error.message))

    provider.connect("parsing-error", _on_error)
    provider.load_from_string(css)
    return issues


class StyleView(Gtk.Box):
    """A text editor for style.css with check, save & apply and revert."""

    def __init__(
        self,
        get_config: Callable[[], WaybarConfig | None],
        set_status: Callable[[str], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._get_config = get_config
        self._set_status = set_status
        self._path: Path | None = None
        self._saved = ""
        self._check_id = 0
        for side in ("start", "end", "top", "bottom"):
            getattr(self, f"set_margin_{side}")(12 if side in ("start", "end") else 8)

        tools = Gtk.Box(spacing=8)
        self._path_label = Gtk.Label(xalign=0, hexpand=True)
        self._path_label.add_css_class("dim-label")
        tools.append(self._path_label)
        self._module_pick = Gtk.DropDown.new_from_strings([""])
        self._module_pick.set_tooltip_text(_("Module to style"))
        tools.append(self._module_pick)
        rule_btn = Gtk.Button(label=_("Add rule"))
        rule_btn.set_tooltip_text(_("Go to the module's CSS rule, adding one if it has none"))
        rule_btn.connect("clicked", self._on_add_rule)
        tools.append(rule_btn)
        self.append(tools)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        self._buffer = Gtk.TextBuffer()
        self._buffer.connect("changed", self._on_changed)
        self._view = Gtk.TextView(buffer=self._buffer, monospace=True)
        self._view.add_css_class("style-editor")
        self._view.set_wrap_mode(Gtk.WrapMode.NONE)
        self._view.set_left_margin(8)
        self._view.set_top_margin(6)
        scroll.set_child(self._view)
        self.append(scroll)

        bottom = Gtk.Box(spacing=8)
        self._issues = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        bottom.append(self._issues)
        self._revert_btn = Gtk.Button(label=_("Discard changes"))
        self._revert_btn.connect("clicked", lambda *_args: self.load())
        bottom.append(self._revert_btn)
        self._undo_btn = Gtk.Button(label=_("Restore previous"))
        self._undo_btn.set_tooltip_text(_("Put back the style.css from before the last save"))
        self._undo_btn.connect("clicked", self._on_restore_previous)
        bottom.append(self._undo_btn)
        self._save_btn = Gtk.Button(label=_("Save & apply"))
        self._save_btn.add_css_class("suggested-action")
        self._save_btn.set_tooltip_text(_("Write style.css (a backup is made first) and reload Waybar"))
        self._save_btn.connect("clicked", self._on_save)
        bottom.append(self._save_btn)
        self.append(bottom)

    # ------------------------------------------------------------------
    def load(self) -> None:
        config = self._get_config()
        if config is None:
            self._path = None
            self._path_label.set_text(_("No Waybar config loaded"))
            self._buffer.set_text("")
            self._update_state()
            return
        self._path = sb.style_path(config.path)
        self._path_label.set_text(str(self._path).replace(str(Path.home()), "~", 1))
        self._saved = sb.read_style(self._path)
        self._buffer.set_text(self._saved)
        self.refresh_modules()
        self._update_state()

    def refresh_modules(self) -> None:
        """Offer every module of the bar (call after the bar changed)."""
        config = self._get_config()
        names = sorted(config.module_names()) if config else []
        if names == getattr(self, "_modules", None):
            return
        previous = getattr(self, "_modules", [])
        newest = [n for n in names if n not in previous]
        self._modules = names
        self._module_pick.set_model(Gtk.StringList.new(names or [""]))
        if newest and previous:
            self._module_pick.set_selected(names.index(newest[-1]))

    def _text(self) -> str:
        start, end = self._buffer.get_bounds()
        return self._buffer.get_text(start, end, True)

    def _on_changed(self, _buffer) -> None:
        if self._check_id:
            GLib.source_remove(self._check_id)
        self._check_id = GLib.timeout_add(400, self._check)
        self._update_buttons()

    def _check(self) -> bool:
        self._check_id = 0
        self._update_state()
        return False

    def is_dirty(self) -> bool:
        """Unsaved edits in the editor."""
        return self._path is not None and self._text() != self._saved

    def _update_buttons(self) -> None:
        dirty = self.is_dirty()
        self._save_btn.set_sensitive(dirty)
        self._revert_btn.set_sensitive(dirty)
        self._undo_btn.set_sensitive(bool(self._path and sb.list_backups(self._path)))

    def _update_state(self) -> None:
        self._update_buttons()
        issues = css_issues(self._text()) if self._path else []
        for cls in ("style-issues", "style-ok"):
            self._issues.remove_css_class(cls)
        if issues:
            shown = "; ".join(_("line {line}: {message}").format(line=line, message=msg)
                              for line, msg in issues[:3])
            more = len(issues) - 3
            if more > 0:
                shown += " " + _("(+{count} more)").format(count=more)
            self._issues.set_text("⚠ " + shown)
            self._issues.add_css_class("style-issues")
        else:
            self._issues.set_text(_("✔ No CSS problems found") if self._path else "")
            self._issues.add_css_class("style-ok")

    # ------------------------------------------------------------------
    def _on_add_rule(self, *_args) -> None:
        names = getattr(self, "_modules", [])
        index = self._module_pick.get_selected()
        if not names or index >= len(names):
            return
        new, offset = sb.add_rule(self._text(), names[index])
        if new != self._text():
            self._buffer.set_text(new)
        self._buffer.place_cursor(self._buffer.get_iter_at_offset(offset))
        mark = self._buffer.get_insert()
        # After the new text is laid out, or the scroll lands short
        GLib.idle_add(lambda: (self._view.scroll_to_mark(mark, 0.2, False, 0, 0), False)[1])
        self._view.grab_focus()

    def _on_save(self, *_args) -> None:
        if self._path is None:
            return
        text = self._text()
        try:
            backup = sb.save_style(self._path, text)
        except OSError as exc:
            self._set_status("✘ " + _("Could not save: {error}").format(error=exc))
            return
        self._saved = text
        self._update_buttons()
        reloaded = sb.reload_waybar()
        msg = _("✔ style.css saved") if reloaded else _("✔ style.css saved (Waybar is not running)")
        if backup is not None:
            msg += " — " + _("backup: {name}").format(name=backup.name)
        self._set_status(msg)

    def _on_restore_previous(self, *_args) -> None:
        if self._path is None:
            return
        backups = sb.list_backups(self._path)
        if not backups:
            return
        try:
            previous = backups[0].read_text(encoding="utf-8")
        except OSError as exc:
            self._set_status("✘ " + str(exc))
            return
        self._buffer.set_text(previous)
        self._set_status(_("Loaded {name} — Save & apply to use it").format(name=backups[0].name))
