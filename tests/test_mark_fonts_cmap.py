"""Glyph check of the mark fonts: the font's cmap, the same answer as FreeType, and no matplotlib at window build.

Synthetic only: the build probe uses a temp program folder and a temp ``APPDATA``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from korrektor.core.domain.mark_symbols import MARK_SYMBOLS
from korrektor.infrastructure.rendering import mark_fonts

REPO_ROOT = Path(__file__).resolve().parents[1]
_SAMPLE = "".join(symbol.content for symbol in MARK_SYMBOLS if not symbol.content.startswith("sym:"))
_SAMPLE += "()[]…△$\\ABCxyzäöüß0123456789"

_BUILD_PROBE = """
import sys
from pathlib import Path
from bw_gui.hosting import ModuleHost
from bw_gui.testing.tk_root import create_tk_root, default_root
from korrektor.gui_module import build_window
host = create_tk_root(lambda: ModuleHost(start_maximized=False))
host.tk_root.withdraw()
with default_root(host.tk_root):
    host.add_module("korrektor", "Korrektor", lambda: build_window(Path(sys.argv[1])))
    host.show("korrektor")
    host.tk_root.update_idletasks()
    loaded = sorted({name.split(".")[0] for name in sys.modules if name.split(".")[0] == "matplotlib"})
    host.tk_root.destroy()
print("LOADED:" + ",".join(loaded))
"""


@pytest.mark.skipif(not mark_fonts.USES_SEGOE, reason="Segoe UI (Windows) only; the fallback is DejaVu")
def test_cmap_says_the_same_as_freetype_for_every_catalog_glyph():
    from matplotlib.ft2font import FT2Font

    for path in (mark_fonts.TEXT_FONT_PATH, mark_fonts.SYMBOL_FONT_PATH):
        freetype = FT2Font(path)
        for char in _SAMPLE:
            assert mark_fonts._has_glyph(path, char) == (freetype.get_char_index(ord(char)) != 0), (path, char)


def test_building_the_window_loads_no_matplotlib(tmp_path):
    """The marker palette draws its symbols at build: that must not import matplotlib (~0.2 s per start)."""
    env = {**os.environ}
    for name in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME"):
        env[name] = str(tmp_path / "home")
    result = subprocess.run(
        [sys.executable, "-c", _BUILD_PROBE, str(tmp_path / "program")],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=120, check=True,
    )
    loaded = [line for line in result.stdout.splitlines() if line.startswith("LOADED:")]
    assert loaded == ["LOADED:"], result.stdout + result.stderr
