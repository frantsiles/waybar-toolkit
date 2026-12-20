"""Colors from the running GTK theme, for widgets drawn with Cairo.

CSS should use the theme's named colors directly (``@accent_bg_color``,
``@window_fg_color``, ``@success_color``…). Cairo drawings cannot, so they
read the same names through :func:`lookup_color`. The fallbacks only apply
when a theme does not define a name.

No GTK import here, so the pure helpers can be tested without PyGObject.
"""

from __future__ import annotations

import colorsys

RGBA = tuple[float, float, float, float]

FALLBACKS: dict[str, RGBA] = {
    "window_bg_color": (0.12, 0.12, 0.14, 1.0),
    "window_fg_color": (0.9, 0.9, 0.92, 1.0),
    "accent_bg_color": (0.35, 0.55, 0.95, 1.0),
    "card_bg_color": (0.22, 0.24, 0.28, 1.0),
    "borders": (0.4, 0.42, 0.48, 1.0),
    "shade_color": (0.0, 0.0, 0.0, 0.36),
    "success_color": (0.35, 0.80, 0.45, 1.0),
    "warning_color": (0.95, 0.62, 0.25, 1.0),
    "error_color": (0.90, 0.35, 0.35, 1.0),
}


def lookup_color(widget, name: str) -> RGBA:
    """``name`` from the widget's GTK theme, or a fallback."""
    found, color = widget.get_style_context().lookup_color(name)
    if found:
        return (color.red, color.green, color.blue, color.alpha)
    return FALLBACKS.get(name, (0.5, 0.5, 0.5, 1.0))


def hue_palette(base: RGBA, count: int) -> list[tuple[float, float, float]]:
    """``count`` colors spread around the hue wheel, starting at ``base``.

    They keep the base color's lightness and saturation, so a palette built
    from the theme accent sits with the theme instead of against it.
    """
    h, lightness, s = colorsys.rgb_to_hls(*base[:3])
    if count <= 0:
        return []
    return [
        colorsys.hls_to_rgb((h + i / count) % 1.0, lightness, s)
        for i in range(count)
    ]
