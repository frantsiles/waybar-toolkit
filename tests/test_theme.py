"""The interface takes its colors from the GTK theme, never fixed values."""

from __future__ import annotations

import colorsys
import re
from pathlib import Path

from waybar_toolkit.utils.theme import FALLBACKS, hue_palette

PACKAGE = Path(__file__).resolve().parents[1] / "waybar_toolkit"
# CSS color literals: #rgb/#rrggbb, rgb()/rgba(), named colors
_FIXED_COLOR = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|:\s*(?:white|black|red|green|blue|orange)\s*;"
)


def test_css_uses_only_theme_colors() -> None:
    offenders = []
    for path in PACKAGE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r'CSS = """(.*?)"""', text, re.S):
            for line in match.group(1).splitlines():
                if _FIXED_COLOR.search(line):
                    offenders.append(f"{path.relative_to(PACKAGE)}: {line.strip()}")
    assert not offenders, "Use @theme colors instead of:\n" + "\n".join(offenders)


def test_hue_palette_starts_at_base_and_keeps_its_tone() -> None:
    gold = (0xDF / 255, 0xAE / 255, 0x45 / 255, 1.0)
    palette = hue_palette(gold, 8)
    assert len(palette) == 8
    assert all(abs(a - b) < 1e-9 for a, b in zip(palette[0], gold[:3], strict=True))
    _h, light, sat = colorsys.rgb_to_hls(*gold[:3])
    hues = set()
    for color in palette:
        h, l2, s2 = colorsys.rgb_to_hls(*color)
        assert abs(l2 - light) < 1e-6 and abs(s2 - sat) < 1e-6
        hues.add(round(h, 3))
    assert len(hues) == 8


def test_hue_palette_empty_and_fallbacks() -> None:
    assert hue_palette((0.5, 0.5, 0.5, 1.0), 0) == []
    for name in ("accent_bg_color", "window_fg_color", "success_color",
                 "warning_color", "error_color", "shade_color"):
        assert len(FALLBACKS[name]) == 4
