"""Blattwerk-Katalog (Vertrag des Klausur-Manifests), Speicherung in der Klausur und Brücke zum Nachbar-Repo."""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from korrektor.core.domain.blattwerk_catalog import BlattwerkLink, CatalogError, catalog_from_manifest
from korrektor.core.domain.models import SCHEMA_VERSION, SCORING_CHECKLIST, ExamProject
from korrektor.infrastructure.blattwerk import blattwerk_bridge
from korrektor.infrastructure.blattwerk.blattwerk_bridge import BlattwerkBridge, BlattwerkUnavailable, find_blattwerk, read_manifest

_KORREKTOR_ROOT = Path(__file__).resolve().parents[1]
from tests.blattwerk_fixtures import KBW, manifest


def test_catalog_keeps_codes_points_paths_options_and_runs():
    catalog = catalog_from_manifest(manifest())
    assert [task.code for task in catalog.tasks] == ["1A", "1B", "2"]
    assert catalog.task("1b").points == Decimal("3") and catalog.task("1B").task_title == "Schleifen"
    assert catalog.codes_of_task("1") == ["1A", "1B"] and catalog.codes_of_task("2") == ["2"]
    ways = catalog.task("1B").expectations
    assert [(e.points, e.path, e.deduction) for e in ways] == [
        (Decimal("1"), None, False), (Decimal("2"), "a", False), (Decimal("1"), "b", False), (Decimal("1"), "b", False), (Decimal("-0.5"), None, True),
    ]
    assert {e.cap for e in catalog.task("2").expectations} == {Decimal("2")}
    assert [(run.text, run.italic) for run in catalog.task("1A").expectations[0].runs] == [("Schleife: ", False), ("wiederhole fortlaufend", True)]
    assert catalog.task("9Z") is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m.update(schema="anders"), "kein Klausur-Manifest"),
        (lambda m: m.update(version=2), "Version 2"),
        (lambda m: m.update(errors=[{"code": "PK001", "message": "Punkte passen nicht"}]), "PK001: Punkte passen nicht"),
    ],
)
def test_contract_violations_are_reported_in_german(change, message):
    raw = manifest()
    change(raw)
    with pytest.raises(CatalogError, match=message):
        catalog_from_manifest(raw)


def _exam(**extra) -> ExamProject:
    return ExamProject("e1", "Probe", "C:/x", "t", "t", 2, **extra)


def test_exam_round_trips_link_ticks_and_mode_and_old_files_load_unchanged():
    link = BlattwerkLink("C:/Klausuren/probe.kbw", "2026-12-15T10:00:00Z", manifest())
    exam = _exam(blattwerk=link, expectation_ticks={"s1": {"1a": [1, 0, 1], "2": []}}, scoring_mode=SCORING_CHECKLIST)
    loaded = ExamProject.from_dict(json.loads(json.dumps(exam.to_dict())))
    assert loaded.blattwerk.source == "C:/Klausuren/probe.kbw" and loaded.blattwerk.catalog.task("2").points == Decimal("2")
    # sorted, repeats kept (a deduction counted per mistake); an empty list (= 0 points) survives
    assert loaded.expectation_ticks == {"s1": {"1A": [0, 1, 1], "2": []}}
    assert loaded.scoring_mode == SCORING_CHECKLIST
    old = _exam().to_dict()
    for key in ("blattwerk", "expectation_ticks", "scoring_mode"):
        old.pop(key)
    plain = ExamProject.from_dict({**old, "schema_version": SCHEMA_VERSION})
    assert (plain.blattwerk, plain.expectation_ticks, plain.scoring_mode) == (None, {}, "points")


def _fake_blattwerk(tmp_path: Path, script: str) -> Path:
    """A folder that looks like Blattwerk: its CLI module is ``script`` (run with this test's Python)."""
    cli = tmp_path / "blattwerk" / "blattwerk" / "cli"
    cli.mkdir(parents=True)
    (cli.parent / "__init__.py").write_text("", encoding="utf-8")
    (cli / "__init__.py").write_text("", encoding="utf-8")
    (cli / "exam_manifest_cli.py").write_text(script, encoding="utf-8")
    return tmp_path / "blattwerk"


def test_bridge_reads_the_json_of_the_cli(tmp_path: Path, monkeypatch):
    root = _fake_blattwerk(tmp_path, "import json, sys\nprint(json.dumps({'schema': 'x', 'file': sys.argv[-1], 'ä': 'ü'}))\n")
    monkeypatch.setattr(blattwerk_bridge, "blattwerk_python", lambda _root: Path(sys.executable))
    assert read_manifest("C:/a b/ü.kbw", root=root) == {"schema": "x", "file": "C:/a b/ü.kbw", "ä": "ü"}
    assert find_blattwerk(tmp_path / "korrektor") == root


def test_bridge_failures_become_german_messages(tmp_path: Path, monkeypatch):
    root = _fake_blattwerk(tmp_path, "import sys\nsys.stderr.write('Traceback\\nBoom: kaputt\\n')\nsys.exit(2)\n")
    monkeypatch.setattr(blattwerk_bridge, "blattwerk_python", lambda _root: Path(sys.executable))
    with pytest.raises(BlattwerkUnavailable, match="Boom: kaputt"):
        read_manifest("x.kbw", root=root)
    with pytest.raises(BlattwerkUnavailable, match="nicht gefunden"):
        BlattwerkBridge(tmp_path / "leer" / "tiefer" / "korrektor").read_manifest("x.kbw")
    with pytest.raises(BlattwerkUnavailable, match="Boom: kaputt"):  # the sibling of the program folder is found
        BlattwerkBridge(tmp_path / "korrektor").read_manifest("x.kbw")
    monkeypatch.setattr(blattwerk_bridge, "blattwerk_python", lambda _root: None)
    with pytest.raises(BlattwerkUnavailable, match=".venv"):
        read_manifest("x.kbw", root=root)


@pytest.mark.skipif(find_blattwerk(_KORREKTOR_ROOT) is None or blattwerk_bridge.blattwerk_python(find_blattwerk(_KORREKTOR_ROOT)) is None, reason="Blattwerk nicht als Nachbar-Repo vorhanden")
def test_contract_with_the_real_blattwerk(tmp_path: Path):
    """Vertragstest: das echte Blattwerk liefert für die synthetische Klausur genau den Fixture-Katalog."""
    kbw = tmp_path / "probe.kbw"
    kbw.write_text(KBW, encoding="utf-8")
    real = catalog_from_manifest(BlattwerkBridge(_KORREKTOR_ROOT).read_manifest(kbw))
    expected = catalog_from_manifest(manifest())
    assert [(t.code, t.points, t.bonus, t.task_title) for t in real.tasks] == [(t.code, t.points, t.bonus, t.task_title) for t in expected.tasks]
    for real_task, expected_task in zip(real.tasks, expected.tasks):
        assert [(e.plain, e.points, e.path, e.cap, e.deduction) for e in real_task.expectations] == [
            (e.plain, e.points, e.path, e.cap, e.deduction) for e in expected_task.expectations
        ]
        assert real_task.expectations_max == expected_task.expectations_max
