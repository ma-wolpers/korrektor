"""Guard: every ``PhotoImage`` names its master (the window's interpreter).

Without ``master`` Tk takes the process's default root. In the Schulpilot window and
in tests more than one interpreter can exist (e.g. bw-gui's hidden style recorder),
and an image created in the wrong one fails with "image doesn't exist" when a widget
shows it. Korrektor's images belong to ``self.tk_root``.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "korrektor"


def test_every_photoimage_has_a_master():
    missing = []
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                if name == "PhotoImage" and not any(keyword.arg == "master" for keyword in node.keywords):
                    missing.append(f"{path.relative_to(PACKAGE.parent)}:{node.lineno}")
    assert missing == []
