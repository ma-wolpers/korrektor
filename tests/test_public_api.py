"""Guards of the hub model: ``korrektor.api`` stays Tk-free, Korrektor never imports Schulpilot.

Schulpilot imports the apps, never the other way round (Schulpilot plan,
Stufe 0.5). These checks keep Korrektor runnable on its own and keep its public
entry usable from a process that has not set up Tk yet. The checks themselves
live in bw-gui (``bw_gui.testing.hub_guards``), shared by every embedded app.
"""

from __future__ import annotations

from pathlib import Path

from bw_gui.testing.hub_guards import assert_import_loads_no_tk, find_imports_of

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_api_import_does_not_load_tk():
    """A fresh interpreter importing ``korrektor.api`` has no ``tkinter`` module loaded."""
    assert_import_loads_no_tk("korrektor.api", cwd=REPO_ROOT)


def test_korrektor_never_imports_schulpilot():
    """No module of the package and not the start script import ``schulpilot``."""
    assert find_imports_of(REPO_ROOT / "korrektor", "schulpilot", extra_files=[REPO_ROOT / "korrektor.py"]) == []
