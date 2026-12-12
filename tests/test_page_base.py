from __future__ import annotations

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402


@pytest.fixture
def display():
    try:
        Gtk.init()
    except Exception:  # pragma: no cover - no display available
        pytest.skip("no display")
    disp = Gdk.Display.get_default()
    if disp is None:
        pytest.skip("no display")
    return disp


def test_install_css_once_per_display(display, monkeypatch: pytest.MonkeyPatch) -> None:
    from waybar_toolkit.utils import page

    monkeypatch.setattr(page, "_installed", {})
    added = []
    monkeypatch.setattr(
        page.Gtk.StyleContext,
        "add_provider_for_display",
        lambda *a: added.append(a),
    )
    css = ".x { color: red; }"
    assert page.install_css(css, display)
    assert not page.install_css(css, display)
    assert page.install_css(".y { color: blue; }", display)
    assert not page.install_css("   ", display)
    assert len(added) == 2


def test_every_utility_page_uses_the_base_class() -> None:
    pytest.importorskip("gi.repository.Gtk")
    from waybar_toolkit.main_window import UTILITIES
    from waybar_toolkit.utils.page import Page

    for utility in UTILITIES:
        assert issubclass(utility.page, Page), utility.key
        assert utility.page.TITLE
        assert utility.page.CSS.strip(), utility.key
