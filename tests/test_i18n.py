from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from waybar_toolkit import i18n
from waybar_toolkit.i18n import N_, _, resolve, set_language, system_language
from waybar_toolkit.settings import load_settings, save_setting

PACKAGE = Path(__file__).resolve().parents[1] / "waybar_toolkit"
CATALOG_DIR = PACKAGE / "i18n"
_PLACEHOLDER = re.compile(r"\{[a-z_0-9]*\}")


def _marked_strings() -> dict[str, str]:
    """msgid -> 'file:line' for every literal passed to _() or N_()."""
    found: dict[str, str] = {}
    problems: list[str] = []
    for path in PACKAGE.rglob("*.py"):
        if CATALOG_DIR in path.parents:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("_", "N_")
            ):
                where = f"{path.relative_to(PACKAGE)}:{node.lineno}"
                if len(node.args) != 1:
                    problems.append(f"{where}: {node.func.id}() needs one argument")
                    continue
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.setdefault(arg.value, where)
                elif node.func.id == "N_" or isinstance(arg, ast.JoinedStr):
                    problems.append(f"{where}: {node.func.id}() of a non-literal/f-string")
    assert not problems, "\n".join(problems)
    return found


@pytest.fixture(autouse=True)
def _restore_language():
    yield
    set_language("en")


def test_every_marked_string_has_a_spanish_translation() -> None:
    from waybar_toolkit.i18n.es import CATALOG

    missing = {m: w for m, w in _marked_strings().items() if m not in CATALOG}
    assert not missing, "Missing Spanish translations:\n" + "\n".join(
        f"  {w}: {m!r}" for m, w in sorted(missing.items(), key=lambda x: x[1])
    )


def test_no_stale_or_broken_translations() -> None:
    from waybar_toolkit.i18n.es import CATALOG

    marked = _marked_strings()
    stale = sorted(set(CATALOG) - set(marked))
    assert not stale, f"Translations for strings no longer in the code: {stale}"
    for msgid, text in CATALOG.items():
        assert text.strip(), msgid
        assert sorted(_PLACEHOLDER.findall(msgid)) == sorted(_PLACEHOLDER.findall(text)), msgid


def test_translate_and_fallback() -> None:
    assert N_("Back to hub") == "Back to hub"
    set_language("en")
    assert _("Settings") == "Settings"
    set_language("es")
    assert _("Settings") == "Ajustes"
    assert _("a string nobody translated") == "a string nobody translated"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"LANG": "es_MX.UTF-8"}, "es"),
        ({"LANG": "en_US.UTF-8"}, "en"),
        ({"LANG": "fr_FR.UTF-8"}, "en"),
        ({"LC_ALL": "es_ES.UTF-8", "LANG": "en_US.UTF-8"}, "es"),
        ({"LANGUAGE": "es:en", "LANG": "en_US.UTF-8"}, "es"),
        ({"LANG": "C"}, "en"),
        ({}, "en"),
    ],
)
def test_system_language(env: dict[str, str], expected: str) -> None:
    assert system_language(env) == expected


def test_resolve_preference() -> None:
    assert resolve("es", {"LANG": "en_US.UTF-8"}) == "es"
    assert resolve("auto", {"LANG": "es_MX.UTF-8"}) == "es"
    assert resolve("klingon", {"LANG": "en_US.UTF-8"}) == "en"
    assert set(i18n.LANGUAGES) == {"en", "es"}


def test_settings_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    assert load_settings(path) == {"language": "auto"}
    save_setting("language", "es", path)
    assert load_settings(path)["language"] == "es"
    path.write_text('{"language": "en", "unknown": 1}', encoding="utf-8")
    assert load_settings(path) == {"language": "en"}
    path.write_text("[broken", encoding="utf-8")
    assert load_settings(path) == {"language": "auto"}
    with pytest.raises(KeyError):
        save_setting("nope", 1, path)


def test_shared_strings_translate_the_same_everywhere() -> None:
    """A msgid in several catalog modules must have one Spanish text."""
    import importlib
    import pkgutil

    from waybar_toolkit.i18n import es

    seen: dict[str, tuple[str, str]] = {}
    conflicts = []
    for info in pkgutil.iter_modules(es.__path__):
        module = importlib.import_module(f"{es.__name__}.{info.name}")
        for msgid, text in getattr(module, "ES", {}).items():
            if msgid in seen and seen[msgid][1] != text:
                conflicts.append(f"{msgid!r}: {seen[msgid][0]}={seen[msgid][1]!r} vs {info.name}={text!r}")
            seen.setdefault(msgid, (info.name, text))
    assert not conflicts, "\n".join(conflicts)
