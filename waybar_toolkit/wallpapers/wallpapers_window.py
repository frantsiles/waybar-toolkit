"""Wallpapers page — thumbnails of a folder, applied live with hyprpaper."""

from __future__ import annotations

import logging
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from waybar_toolkit.utils.background import LatestRequest, run_in_background  # noqa: E402
from waybar_toolkit.wallpapers.backend import (  # noqa: E402
    ALL_MONITORS,
    FIT_MODES,
    WallpaperError,
    active_wallpapers,
    assignments_for,
    conf_path,
    hyprpaper_installed,
    list_images,
    load_folder,
    monitor_names,
    parse_conf,
    save_conf,
    save_folder,
    set_wallpaper,
)

logger = logging.getLogger(__name__)

THUMB_W, THUMB_H = 200, 120

CSS = """
.wp-thumb {
    padding: 4px;
    border-radius: 10px;
    border: 2px solid transparent;
}
.wp-thumb picture { border-radius: 8px; }
.wp-active { border-color: @accent_bg_color; }
.wp-name { font-size: 11px; color: alpha(@window_fg_color, 0.75); }
.wp-current { font-size: 11px; color: alpha(@window_fg_color, 0.65); }
.status-bar { font-size: 11px; color: alpha(@window_fg_color, 0.6); }
"""


def _short(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home + "/") else path


class WallpapersPage(Gtk.Box):
    """Pick a wallpaper per monitor (or for all), live; save to hyprpaper.conf."""

    TITLE = "Wallpapers"
    DEFAULT_SIZE = (860, 680)

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self._folder = load_folder()
        self._monitors = [ALL_MONITORS, *monitor_names()]
        try:
            self._assign = parse_conf(conf_path().read_text(encoding="utf-8"))
        except OSError:
            self._assign = {}
        self._unsaved = False
        self._thumbs: dict[str, Gtk.Button] = {}
        self._loads = LatestRequest()

        # Toolbar ------------------------------------------------------
        bar = Gtk.Box(spacing=8)
        for side in ("start", "end", "top"):
            getattr(bar, f"set_margin_{side}")(12)
        bar.set_margin_bottom(6)

        self._folder_btn = Gtk.Button()
        self._folder_btn.set_tooltip_text("Choose the wallpapers folder")
        self._folder_btn.connect("clicked", self._on_choose_folder)
        bar.append(self._folder_btn)

        reload_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        reload_btn.set_tooltip_text("Reload folder")
        reload_btn.connect("clicked", lambda *_: self._load_folder())
        bar.append(reload_btn)

        spacer = Gtk.Box(hexpand=True)
        bar.append(spacer)

        bar.append(Gtk.Label(label="Monitor:"))
        self._monitor_dd = Gtk.DropDown.new_from_strings(
            ["All monitors", *self._monitors[1:]]
        )
        self._monitor_dd.connect("notify::selected", lambda *_: self._highlight())
        bar.append(self._monitor_dd)

        bar.append(Gtk.Label(label="Fit:"))
        self._fit_dd = Gtk.DropDown.new_from_strings(list(FIT_MODES))
        bar.append(self._fit_dd)
        self.append(bar)

        self._current = Gtk.Label(xalign=0)
        self._current.add_css_class("wp-current")
        self._current.set_wrap(True)
        self._current.set_margin_start(12)
        self._current.set_margin_end(12)
        self._current.set_margin_bottom(6)
        self.append(self._current)
        self.append(Gtk.Separator())

        # Grid ---------------------------------------------------------
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._grid = Gtk.FlowBox()
        self._grid.set_selection_mode(Gtk.SelectionMode.NONE)
        self._grid.set_homogeneous(True)
        self._grid.set_max_children_per_line(6)
        self._grid.set_min_children_per_line(2)
        self._grid.set_row_spacing(6)
        self._grid.set_column_spacing(6)
        for side in ("start", "end", "top", "bottom"):
            getattr(self._grid, f"set_margin_{side}")(10)
        scroll.set_child(self._grid)
        self.append(scroll)

        # Bottom bar ---------------------------------------------------
        self.append(Gtk.Separator())
        bottom = Gtk.Box(spacing=8)
        for side in ("start", "end", "top", "bottom"):
            getattr(bottom, f"set_margin_{side}")(8)
        self._status = Gtk.Label(xalign=0, hexpand=True)
        self._status.add_css_class("status-bar")
        self._status.set_wrap(True)
        bottom.append(self._status)
        self._save_btn = Gtk.Button(label="Make permanent")
        self._save_btn.add_css_class("suggested-action")
        self._save_btn.set_tooltip_text(f"Save to {_short(str(conf_path()))} (backed up first)")
        self._save_btn.set_sensitive(False)
        self._save_btn.connect("clicked", self._on_save)
        bottom.append(self._save_btn)
        self.append(bottom)

        if not hyprpaper_installed():
            self._status.set_text("hyprpaper is not installed: sudo pacman -S hyprpaper")
        self._load_folder()

    # ------------------------------------------------------------------
    # Folder and thumbnails
    # ------------------------------------------------------------------

    def _load_folder(self) -> None:
        self._folder_btn.set_label(f"📁 {_short(str(self._folder))}")
        while (child := self._grid.get_first_child()) is not None:
            self._grid.remove(child)
        self._thumbs.clear()

        images = list_images(self._folder)
        if not images:
            empty = Gtk.Label(label="No images in this folder (jpg, png, webp, jxl, bmp).")
            empty.add_css_class("dim-label")
            empty.set_margin_top(40)
            self._grid.append(empty)
        token = self._loads.begin()
        for path in images:
            self._grid.append(self._thumb(path, token))
        self._highlight()
        if not self._status.get_text().startswith("hyprpaper is not"):
            self._status.set_text(f"{len(images)} images · click one to apply it")

    def _thumb(self, path: Path, token: int) -> Gtk.Widget:
        btn = Gtk.Button()
        btn.add_css_class("flat")
        btn.add_css_class("wp-thumb")
        btn.set_tooltip_text(str(path))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        picture = Gtk.Picture()
        picture.set_size_request(THUMB_W, THUMB_H)
        picture.set_content_fit(Gtk.ContentFit.COVER)
        picture.set_can_shrink(True)
        box.append(picture)
        name = Gtk.Label(label=path.name)
        name.add_css_class("wp-name")
        name.set_ellipsize(3)  # Pango.EllipsizeMode.END
        name.set_max_width_chars(24)
        box.append(name)
        btn.set_child(box)
        btn.connect("clicked", lambda *_: self._apply(path))
        self._thumbs[str(path)] = btn

        def _load() -> GdkPixbuf.Pixbuf | None:
            try:
                return GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), THUMB_W * 2, -1, True)
            except GLib.Error:
                return None

        def _done(pixbuf: GdkPixbuf.Pixbuf | None) -> None:
            if pixbuf is not None and self._loads.is_current(token):
                picture.set_paintable(Gdk.Texture.new_for_pixbuf(pixbuf))

        run_in_background(_load, _done, GLib.idle_add)
        return btn

    def _on_choose_folder(self, _btn) -> None:
        dialog = Gtk.FileDialog(title="Wallpapers folder")
        dialog.set_initial_folder(Gio.File.new_for_path(str(self._folder)))

        def _done(dlg, res) -> None:
            try:
                folder = dlg.select_folder_finish(res)
            except GLib.Error:
                return
            if folder is None or folder.get_path() is None:
                return
            self._folder = Path(folder.get_path())
            try:
                save_folder(self._folder)
            except OSError as exc:
                logger.warning("Could not remember folder: %s", exc)
            self._load_folder()

        dialog.select_folder(self.get_root(), None, _done)

    # ------------------------------------------------------------------
    # Apply / save
    # ------------------------------------------------------------------

    def _selected_monitor(self) -> str:
        return self._monitors[self._monitor_dd.get_selected()]

    def _highlight(self) -> None:
        active = active_wallpapers()
        monitor = self._selected_monitor()
        shown = set(active.values()) if monitor == ALL_MONITORS else {active.get(monitor, "")}
        for key, btn in self._thumbs.items():
            if key in shown:
                btn.add_css_class("wp-active")
            else:
                btn.remove_css_class("wp-active")
        if active:
            self._current.set_text(
                "Now: " + " · ".join(f"{m}: {Path(p).name}" for m, p in sorted(active.items()))
            )
        else:
            self._current.set_text("hyprpaper is not reporting any wallpaper.")

    def _apply(self, path: Path) -> None:
        monitor = self._selected_monitor()
        fit = FIT_MODES[self._fit_dd.get_selected()]
        try:
            set_wallpaper(path, monitor, fit)
        except (WallpaperError, ValueError) as exc:
            self._status.set_text(f"✘ {exc}")
            return
        self._assign = assignments_for(path, monitor, fit, self._assign)
        self._unsaved = True
        self._save_btn.set_sensitive(True)
        where = "all monitors" if monitor == ALL_MONITORS else monitor
        self._status.set_text(f"✔ {path.name} on {where} · not saved yet")
        GLib.timeout_add(300, lambda: (self._highlight(), False)[1])

    def _on_save(self, _btn) -> None:
        try:
            backup = save_conf(self._assign)
        except OSError as exc:
            self._status.set_text(f"✘ Could not save: {exc}")
            return
        self._unsaved = False
        self._save_btn.set_sensitive(False)
        extra = f" (backup: {backup.name})" if backup else ""
        self._status.set_text(f"✔ Saved to {_short(str(conf_path()))}{extra}")
