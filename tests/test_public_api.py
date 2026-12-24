"""Guards of the hub model: ``korrektor.api`` stays Tk-free, Korrektor never imports Schulpilot.

Schulpilot imports the apps, never the other way round (Schulpilot plan,
Stufe 0.5). These checks keep Korrektor runnable on its own and keep its public
entry usable from a process that has not set up Tk yet.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_TOP_LEVEL = "schulpilot"


def test_api_import_does_not_load_tk():
    """A fresh interpreter importing ``korrektor.api`` has no ``tkinter`` module loaded."""
    probe = "import sys, korrektor.api; print(sorted(m for m in sys.modules if m.split('.')[0] in ('tkinter', '_tkinter')))"
    result = subprocess.run(
        [sys.executable, "-c", probe], cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=60
    )

    assert result.stdout.strip() == "[]"


def _imported_top_levels(source: str) -> set[str]:
    """Return the top-level package names that *source* imports (absolute imports only)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_korrektor_never_imports_schulpilot():
    """No module of the package and not the start script import ``schulpilot``."""
    files = [*sorted((REPO_ROOT / "korrektor").rglob("*.py")), REPO_ROOT / "korrektor.py"]
    offenders = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in files
        if FORBIDDEN_TOP_LEVEL in _imported_top_levels(path.read_text(encoding="utf-8-sig"))
    ]

    assert offenders == []
