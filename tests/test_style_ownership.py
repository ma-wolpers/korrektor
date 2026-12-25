"""Korrektor changes no bw-gui style, standalone either.

bw-gui owns its styles in every program (bw-gui ``THEME_CONTRACT.md``, "Style
ownership"); Korrektor defines none of its own (``main_window_theme._build_styles``).
Runs Korrektor's real theme hook on the session window (synthetic data only) and
restores the window's theme afterwards.
"""

from __future__ import annotations

import pytest
from bw_gui.testing.window_state import bw_gui_style_overrides


@pytest.mark.parametrize("theme_key", ["mono_day", "mono_night"])
def test_korrektor_theme_changes_no_bw_gui_style(korrektor_window, theme_key):
    window = korrektor_window
    original = window._tooltip_theme_key

    def apply_theme(_root, key):
        window._tooltip_theme_key = key
        window._build_styles()

    try:
        assert bw_gui_style_overrides(window.root, apply_theme, theme_key) == []
    finally:
        apply_theme(window.root, original)
