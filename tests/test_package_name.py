"""The program is the package ``korrektor``, next to the start script ``korrektor.py``.

Since Schulpilot (Stufe 0.4) every app has its own top-level package name, so
several apps can share one process; before, Blattwerk, Korrektor and Kartograph
all used ``app``. The start script ``korrektor.py`` stays (start menu entries and
``start-korrektor.bat`` call it); a regular package (with ``__init__.py``) wins
over a module of the same name on the same ``sys.path`` entry, so
``import korrektor`` always finds the package. ``pyproject.toml`` publishes only
this package for ``pip install -e``.
"""

from __future__ import annotations

import importlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_import_korrektor_finds_the_package_not_the_start_script():
    """``korrektor`` resolves to ``korrektor/__init__.py`` although ``korrektor.py`` exists."""
    package = importlib.import_module("korrektor")

    assert Path(package.__file__).resolve() == REPO_ROOT / "korrektor" / "__init__.py"
    assert (REPO_ROOT / "korrektor.py").is_file()
