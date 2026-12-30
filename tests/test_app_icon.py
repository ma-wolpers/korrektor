"""The program symbol ships with the repo and is the one the window hands to bw-gui."""

from __future__ import annotations

from korrektor.adapters.gui.main_window_constants import APP_ASSETS


def test_program_symbol_is_a_bundled_ico():
    data = APP_ASSETS.read_bytes("app.ico")
    assert data[:4] == b"\x00\x00\x01\x00"  # ICONDIR: reserved 0, type 1 = icon
