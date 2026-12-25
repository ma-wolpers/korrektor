"""Architektur-Guard: Views öffnen Schülerseiten nur über ``infrastructure/pdf/student_page.py``.

``page_number`` ist überall der Platz in der Klausur, nicht der Index im PDF: Fehlt
im Scan eine Seite, verschiebt sich beides gegeneinander. Ein rohes ``load_page`` in
der GUI würde dann still die falsche Seite zeigen. Ausgenommen sind nur Scan-Werkstatt
und PDF-Import; sie arbeiten mit den Seiten der PDF selbst.
"""

from __future__ import annotations

import ast
from pathlib import Path

GUI = Path(__file__).resolve().parents[1] / "korrektor" / "adapters" / "gui"
PHYSICAL_PREFIXES = ("main_window_scan_workshop", "main_window_import_split", "import_split_")


def _raw_calls(source: str) -> list[int]:
    """Line numbers of ``….load_page(…)`` calls."""
    return [
        node.lineno for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "load_page"
    ]


def test_views_open_student_pages_only_through_student_page():
    offenders = {
        path.name: lines
        for path in sorted(GUI.rglob("*.py"))
        if not path.name.startswith(PHYSICAL_PREFIXES) and (lines := _raw_calls(path.read_text(encoding="utf-8")))
    }
    assert offenders == {}, f"Bitte student_page(document, student, page_number) verwenden: {offenders}"


def test_the_guard_finds_a_raw_call():
    assert _raw_calls("page = document.load_page(3)") == [1]
