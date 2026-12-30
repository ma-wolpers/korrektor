"""Synthetic Blattwerk exam data for the Korrektor tests (never a real exam)."""

from __future__ import annotations

from copy import deepcopy

KBW = """---
document_type: exam
Titel: Probeklausur
Fach: Informatik
---

:::task title="Schleifen" :::

:::subtask points=2 afb=1
Gib an.
:::

:::expectation
Schleife: *wiederhole fortlaufend* (1P Fs)
Bedingung genannt (1P)
:::

:::subtask points=3 afb=2
Beurteile.
:::

:::expectation
Klares Urteil (1P En)
Weg eins begründet (2aP Bg)
Weg zwei, Teil 1 (1bP)
Weg zwei, Teil 2 (1bP)
Falsche Schreibweise (−0,5P Fo)
:::

:::task points=2 title="Beispiele" afb=2
Nenne zwei Beispiele.
:::

:::expectation
Beispiel A (1/2P Bg)
Beispiel B (1/2P Bg)
Beispiel C (1/2P Bg)
:::
"""


def _expectation(index, plain, points, *, path=None, cap=None, deduction=False, italic_part=None):
    runs = [{"kind": "text", "text": plain, "bold": False, "italic": False}]
    if italic_part:
        before = plain.split(italic_part)[0]
        runs = [{"kind": "text", "text": before, "bold": False, "italic": False}, {"kind": "text", "text": italic_part, "bold": False, "italic": True}]
    return {
        "index": index, "label": None, "runs": runs, "plain": plain, "points": points, "path": path, "cap": cap,
        "deduction": deduction, "kind": None, "kind_symbol": None, "kind_label": None,
    }


_MANIFEST = {
    "schema": "korrektor.grading-catalog",
    "version": 1,
    "title": "Probeklausur",
    "subject": "Informatik",
    "errors": [],
    "tasks": [
        {
            "code": "1A", "task": "1", "subtask": "a", "task_title": "Schleifen", "points": "2", "bonus": False, "afb": 1, "part": None,
            "expectations": [
                _expectation(0, "Schleife: wiederhole fortlaufend", "1", italic_part="wiederhole fortlaufend"),
                _expectation(1, "Bedingung genannt", "1"),
            ],
            "expectations_max": "2",
        },
        {
            "code": "1B", "task": "1", "subtask": "b", "task_title": "Schleifen", "points": "3", "bonus": False, "afb": 2, "part": None,
            "expectations": [
                _expectation(0, "Klares Urteil", "1"),
                _expectation(1, "Weg eins begründet", "2", path="a"),
                _expectation(2, "Weg zwei, Teil 1", "1", path="b"),
                _expectation(3, "Weg zwei, Teil 2", "1", path="b"),
                _expectation(4, "Falsche Schreibweise", "-0.5", deduction=True),
            ],
            "expectations_max": "3",
        },
        {
            "code": "2", "task": "2", "subtask": None, "task_title": "Beispiele", "points": "2", "bonus": False, "afb": 2, "part": None,
            "expectations": [_expectation(i, f"Beispiel {name}", "1", cap="2") for i, name in enumerate("ABC")],
            "expectations_max": "2",
        },
    ],
    "task_expectations": [],
}


def catalog_data() -> dict:
    """A fresh copy of the synthetic catalog (what the bridge makes of Blattwerk's answer for `KBW`)."""
    return deepcopy(_MANIFEST)
