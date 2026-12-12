from __future__ import annotations

from pathlib import Path

import pytest

from waybar_toolkit.defaults.backend import (
    CATEGORIES,
    AppEntry,
    Category,
    DefaultAppsBackend,
    DefaultAppsError,
    display_labels,
    overriding_mimeapps_files,
)

BROWSER = Category(
    "browser", "Web browser", "🌐", ("x-scheme-handler/https", "text/html")
)

EDGE = AppEntry("microsoft-edge.desktop", "Microsoft Edge", BROWSER.mime_types)
WOLF = AppEntry(
    "librewolf.desktop", "LibreWolf", ("x-scheme-handler/https",)
)


class FakeProvider:
    def __init__(
        self,
        apps: dict[str, list[AppEntry]],
        defaults: dict[str, str | None],
        fail_on: str | None = None,
    ) -> None:
        self.apps = apps
        self.defaults = dict(defaults)
        self.fail_on = fail_on
        self.calls: list[tuple[str, str]] = []
        self.known: dict[str, AppEntry] = {}

    def apps_for_type(self, mime: str) -> list[AppEntry]:
        return self.apps.get(mime, [])

    def default_for_type(self, mime: str) -> str | None:
        return self.defaults.get(mime)

    def set_default(self, app_id: str, mime: str) -> None:
        if mime == self.fail_on:
            raise RuntimeError("boom")
        self.calls.append((app_id, mime))
        self.defaults[mime] = app_id

    def app_info(self, app_id: str) -> AppEntry | None:
        return self.known.get(app_id)


def test_state_merges_candidates_sorted_by_name() -> None:
    provider = FakeProvider(
        {"x-scheme-handler/https": [WOLF, EDGE], "text/html": [EDGE]},
        {"x-scheme-handler/https": EDGE.app_id, "text/html": EDGE.app_id},
    )
    state = DefaultAppsBackend(provider).get_state(BROWSER)

    assert [a.name for a in state.candidates] == ["LibreWolf", "Microsoft Edge"]
    assert state.current == EDGE.app_id
    assert state.mixed is False


def test_current_default_is_listed_even_if_it_does_not_claim_the_type() -> None:
    kitty = AppEntry("kitty-open.desktop", "kitty URL Launcher")
    provider = FakeProvider(
        {"x-scheme-handler/https": [EDGE]},
        {"x-scheme-handler/https": kitty.app_id},
    )
    provider.known[kitty.app_id] = kitty

    state = DefaultAppsBackend(provider).get_state(BROWSER)

    assert state.current == kitty.app_id
    assert kitty in state.candidates


def test_unknown_current_default_is_not_invented() -> None:
    provider = FakeProvider({}, {"x-scheme-handler/https": "gone.desktop"})
    state = DefaultAppsBackend(provider).get_state(BROWSER)
    assert state.current == "gone.desktop"
    assert state.candidates == []


@pytest.mark.parametrize(
    ("defaults", "mixed"),
    [
        ({"x-scheme-handler/https": "a", "text/html": "b"}, True),
        ({"x-scheme-handler/https": "a", "text/html": None}, False),
        ({"x-scheme-handler/https": None, "text/html": "b"}, True),
        ({}, False),
    ],
)
def test_mixed_detection(defaults: dict[str, str | None], mixed: bool) -> None:
    provider = FakeProvider({}, defaults)
    assert DefaultAppsBackend(provider).get_state(BROWSER).mixed is mixed


def test_set_default_only_touches_supported_types_plus_primary() -> None:
    provider = FakeProvider({}, {})
    backend = DefaultAppsBackend(provider)

    assert backend.set_default(BROWSER, EDGE) == list(BROWSER.mime_types)
    provider.calls.clear()

    # LibreWolf (in this fake) does not declare text/html → left alone
    assert backend.set_default(BROWSER, WOLF) == ["x-scheme-handler/https"]
    assert provider.calls == [("librewolf.desktop", "x-scheme-handler/https")]


def test_set_default_always_sets_primary_even_if_undeclared() -> None:
    provider = FakeProvider({}, {})
    bare = AppEntry("bare.desktop", "Bare")
    assert DefaultAppsBackend(provider).set_default(BROWSER, bare) == [
        "x-scheme-handler/https"
    ]


def test_set_default_wraps_provider_errors() -> None:
    provider = FakeProvider({}, {}, fail_on="text/html")
    with pytest.raises(DefaultAppsError, match="Microsoft Edge"):
        DefaultAppsBackend(provider).set_default(BROWSER, EDGE)


def test_categories_are_well_formed() -> None:
    keys = [c.key for c in CATEGORIES]
    assert len(keys) == len(set(keys))
    for cat in CATEGORIES:
        assert cat.mime_types
        assert all("/" in m for m in cat.mime_types)
        assert len(set(cat.mime_types)) == len(cat.mime_types)


def test_overriding_mimeapps_files(tmp_path: Path) -> None:
    (tmp_path / "hyprland-mimeapps.list").write_text("[Default Applications]\n")
    (tmp_path / "mimeapps.list").write_text("")

    assert overriding_mimeapps_files(tmp_path, "Hyprland") == [
        tmp_path / "hyprland-mimeapps.list"
    ]
    assert overriding_mimeapps_files(tmp_path, "KDE:Hyprland") == [
        tmp_path / "hyprland-mimeapps.list"
    ]
    assert overriding_mimeapps_files(tmp_path, "GNOME") == []
    assert overriding_mimeapps_files(tmp_path, "") == []


def test_display_labels_disambiguates_duplicates() -> None:
    flatpak = AppEntry("com.microsoft.Edge.desktop", "Microsoft Edge")
    assert display_labels([WOLF, flatpak, EDGE]) == [
        "LibreWolf",
        "Microsoft Edge (com.microsoft.Edge)",
        "Microsoft Edge (microsoft-edge)",
    ]
