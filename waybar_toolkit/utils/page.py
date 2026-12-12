"""Base class for the utility pages shown inside the hub window.

Pages are rebuilt every time they are opened, so each one used to add a
new ``Gtk.CssProvider`` to the display on every visit. :func:`install_css`
adds each stylesheet once per display instead.
"""

from __future__ import annotations

import hashlib

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

# display name -> digests of the stylesheets already installed on it.
# Keyed by name, not id(): PyGObject may hand out a new wrapper object for
# the same display on every call.
_installed: dict[str, set[str]] = {}


def install_css(css: str, display: Gdk.Display | None = None) -> bool:
    """Add ``css`` to ``display`` (default display) unless it is already there.

    Returns True if a provider was added, False if it was installed before
    or there is no display.
    """
    display = display or Gdk.Display.get_default()
    if display is None or not css.strip():
        return False
    digest = hashlib.sha1(css.encode("utf-8")).hexdigest()
    done = _installed.setdefault(display.get_name(), set())
    if digest in done:
        return False
    provider = Gtk.CssProvider()
    provider.load_from_string(css)
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    done.add(digest)
    return True


class Page(Gtk.Box):
    """A utility page: vertical box with a title, a preferred size and CSS.

    Subclasses set ``TITLE`` (shown in the nav bar), ``DEFAULT_SIZE`` (the
    hub window uses the largest one) and optionally ``CSS``.
    """

    TITLE = ""
    DEFAULT_SIZE: tuple[int, int] = (760, 600)
    CSS = ""

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._app = app
        install_css(self.CSS)
