"""Default applications backend (XDG MIME associations).

Each *category* (web browser, file manager, PDF viewer...) groups the MIME
types that should all open with the same application. Reading and writing
goes through a small provider interface; the real provider uses Gio, which
writes ``~/.config/mimeapps.list`` the same way ``xdg-mime default`` does.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from waybar_toolkit.i18n import N_, _


@dataclass(frozen=True)
class Category:
    """A group of MIME types that share one default application."""

    key: str
    label: str  # marked with N_(); translate with _() when shown
    icon: str
    mime_types: tuple[str, ...]  # the first one is the "primary" type

    @property
    def primary(self) -> str:
        return self.mime_types[0]


CATEGORIES: tuple[Category, ...] = (
    Category(
        "browser",
        N_("Web browser"),
        "🌐",
        (
            "x-scheme-handler/https",
            "x-scheme-handler/http",
            "text/html",
            "application/xhtml+xml",
        ),
    ),
    Category("mail", N_("Email"), "✉", ("x-scheme-handler/mailto",)),
    Category("files", N_("File manager"), "📁", ("inode/directory",)),
    Category(
        "text",
        N_("Text editor"),
        "📝",
        ("text/plain", "text/markdown", "application/json", "text/x-python"),
    ),
    Category("pdf", N_("PDF viewer"), "📄", ("application/pdf",)),
    Category(
        "image",
        N_("Image viewer"),
        "🖼",
        ("image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"),
    ),
    Category(
        "video",
        N_("Video player"),
        "🎬",
        ("video/mp4", "video/x-matroska", "video/webm", "video/quicktime"),
    ),
    Category(
        "audio",
        N_("Music player"),
        "🎵",
        ("audio/mpeg", "audio/flac", "audio/ogg", "audio/x-wav"),
    ),
    Category(
        "archive",
        N_("Archive manager"),
        "🗜",
        (
            "application/zip",
            "application/x-tar",
            "application/x-7z-compressed",
            "application/vnd.rar",
        ),
    ),
)


@dataclass(frozen=True)
class AppEntry:
    """An installed application (a .desktop file)."""

    app_id: str  # e.g. "org.kde.dolphin.desktop"
    name: str
    supported_types: tuple[str, ...] = ()

    def supports(self, mime: str) -> bool:
        return mime in self.supported_types


def display_labels(apps: Sequence[AppEntry]) -> list[str]:
    """Names for a dropdown; duplicates (native + Flatpak) get their id."""
    counts: dict[str, int] = {}
    for app in apps:
        counts[app.name] = counts.get(app.name, 0) + 1
    return [
        f"{a.name} ({a.app_id.removesuffix('.desktop')})"
        if counts[a.name] > 1
        else a.name
        for a in apps
    ]


class AppProvider(Protocol):
    """What the backend needs from the system (Gio in production)."""

    def apps_for_type(self, mime: str) -> list[AppEntry]: ...

    def default_for_type(self, mime: str) -> str | None: ...

    def set_default(self, app_id: str, mime: str) -> None: ...

    def app_info(self, app_id: str) -> AppEntry | None: ...


class DefaultAppsError(RuntimeError):
    """Raised when a default application cannot be changed."""


@dataclass
class CategoryState:
    """Current state of one category, ready for the UI."""

    category: Category
    candidates: list[AppEntry]
    current: str | None  # app id that opens the primary type, if any
    mixed: bool  # True when the category's types open with different apps


class DefaultAppsBackend:
    """Read and change default applications per category."""

    def __init__(self, provider: AppProvider | None = None) -> None:
        self._provider = provider if provider is not None else GioAppProvider()

    def get_state(self, category: Category) -> CategoryState:
        candidates: dict[str, AppEntry] = {}
        for mime in category.mime_types:
            for app in self._provider.apps_for_type(mime):
                candidates.setdefault(app.app_id, app)

        defaults = [self._provider.default_for_type(m) for m in category.mime_types]
        current = defaults[0]
        # A default can be an app that does not list the type itself (set by
        # hand in mimeapps.list); keep it selectable so the UI tells the truth.
        if current is not None and current not in candidates:
            info = self._provider.app_info(current)
            if info is not None:
                candidates[current] = info
        # Only types that some app handles count towards "mixed"
        assigned = {d for d in defaults if d is not None}
        mixed = len(assigned) > 1 or (current is None and bool(assigned))

        ordered = sorted(candidates.values(), key=lambda a: a.name.casefold())
        return CategoryState(category, ordered, current, mixed)

    def get_all(self, categories: Sequence[Category] = CATEGORIES) -> list[CategoryState]:
        return [self.get_state(c) for c in categories]

    def set_default(self, category: Category, app: AppEntry) -> list[str]:
        """Make ``app`` the default for every type in ``category`` it handles.

        The primary type is always set. Returns the MIME types changed.
        """
        targets = [
            m
            for m in category.mime_types
            if m == category.primary or app.supports(m)
        ]
        for mime in targets:
            try:
                self._provider.set_default(app.app_id, mime)
            except Exception as exc:  # Gio raises GLib.Error
                raise DefaultAppsError(
                    _("Could not set {app} for {mime}: {error}").format(
                        app=app.name, mime=mime, error=exc
                    )
                ) from exc
        return targets


def overriding_mimeapps_files(
    config_home: Path | None = None, desktop: str | None = None
) -> list[Path]:
    """Desktop-specific mimeapps lists that take precedence over ours.

    Per the XDG spec, ``$XDG_CONFIG_HOME/<desktop>-mimeapps.list`` (e.g.
    ``hyprland-mimeapps.list``) wins over ``mimeapps.list``, so a choice made
    here could be silently ignored while such a file exists.
    """
    if config_home is None:
        config_home = Path(
            os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
        )
    if desktop is None:
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    found = []
    for name in desktop.split(":"):
        if not name:
            continue
        path = config_home / f"{name.lower()}-mimeapps.list"
        if path.is_file():
            found.append(path)
    return found


class GioAppProvider:
    """AppProvider backed by Gio (reads/writes the XDG mimeapps lists)."""

    def __init__(self) -> None:
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        self._gio: Any = Gio

    def _entry(self, info: Any) -> AppEntry:
        types: tuple[str, ...] = ()
        get_types = getattr(info, "get_supported_types", None)
        if get_types is not None:
            types = tuple(get_types() or ())
        return AppEntry(info.get_id() or "", info.get_display_name(), types)

    def apps_for_type(self, mime: str) -> list[AppEntry]:
        # NoDisplay apps (imv, kitty-open...) are hidden from menus but are
        # legitimate handlers, so they are not filtered out here.
        return [
            self._entry(info)
            for info in self._gio.AppInfo.get_all_for_type(mime)
            if info.get_id()
        ]

    def default_for_type(self, mime: str) -> str | None:
        info = self._gio.AppInfo.get_default_for_type(mime, False)
        return info.get_id() if info is not None else None

    def set_default(self, app_id: str, mime: str) -> None:
        info = self._gio.DesktopAppInfo.new(app_id)
        if info is None:
            raise DefaultAppsError(
                _("Application not found: {app_id}").format(app_id=app_id)
            )
        info.set_as_default_for_type(mime)

    def app_info(self, app_id: str) -> AppEntry | None:
        info = self._gio.DesktopAppInfo.new(app_id)
        return self._entry(info) if info is not None else None
