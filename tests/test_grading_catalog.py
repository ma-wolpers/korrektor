"""Bewertungskatalog (eigener Vertrag des Korrektors), Speicherung in der Klausur und Migration von Schema 7."""

from __future__ import annotations

import copy
import json
from decimal import Decimal

import pytest

from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.grading_catalog import CatalogError, catalog_from_dict
from korrektor.core.domain.models import SCHEMA_VERSION, SCORING_CHECKLIST, ExamProject
from korrektor.core.domain.schema_migration import migrate_schema
from tests.catalog_fixtures import catalog_data


def test_catalog_keeps_codes_points_paths_options_and_runs():
    catalog = catalog_from_dict(catalog_data())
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
        (lambda m: m.update(schema="anders"), "kein Bewertungskatalog"),
        (lambda m: m.update(schema="blattwerk.exam-manifest"), "kein Bewertungskatalog"),  # a source's own format never passes
        (lambda m: m.update(version=2), "Version 2"),
        (lambda m: m.update(errors=[{"code": "PK001", "message": "Punkte passen nicht"}]), "PK001: Punkte passen nicht"),
    ],
)
def test_contract_violations_are_reported_in_german(change, message):
    raw = catalog_data()
    change(raw)
    with pytest.raises(CatalogError, match=message):
        catalog_from_dict(raw)


def _exam(**extra) -> ExamProject:
    return ExamProject("e1", "Probe", "C:/x", "t", "t", 2, **extra)


def test_exam_round_trips_link_ticks_and_mode_and_old_files_load_unchanged():
    link = CatalogLink("C:/Klausuren/probe.kbw", "2026-12-15T10:00:00Z", catalog_data())
    exam = _exam(catalog_link=link, expectation_ticks={"s1": {"1a": [1, 0, 1], "2": []}}, scoring_mode=SCORING_CHECKLIST)
    loaded = ExamProject.from_dict(json.loads(json.dumps(exam.to_dict())))
    assert loaded.catalog_link.source == "C:/Klausuren/probe.kbw" and loaded.catalog_link.catalog.task("2").points == Decimal("2")
    # sorted, repeats kept (a deduction counted per mistake); an empty list (= 0 points) survives
    assert loaded.expectation_ticks == {"s1": {"1A": [0, 1, 1], "2": []}}
    assert loaded.scoring_mode == SCORING_CHECKLIST
    old = _exam().to_dict()
    for key in ("catalog_link", "expectation_ticks", "scoring_mode"):
        old.pop(key)
    plain = ExamProject.from_dict({**old, "schema_version": SCHEMA_VERSION})
    assert (plain.catalog_link, plain.expectation_ticks, plain.scoring_mode) == (None, {}, "points")


def test_a_v7_link_becomes_a_neutral_catalog_link_and_nothing_else_changes():
    """Schema 7 -> 8 only renames: ``blattwerk``/``manifest`` -> ``catalog_link``/``catalog``, schema name of the catalog."""
    current = _exam(catalog_link=CatalogLink("C:/k/probe.kbw", "2026-12-15T10:00:00Z", catalog_data())).to_dict()
    old = copy.deepcopy(current)
    old["schema_version"] = 7
    old["blattwerk"] = {"source": "C:/k/probe.kbw", "read_at": "2026-12-15T10:00:00Z", "manifest": dict(old.pop("catalog_link")["catalog"], schema="blattwerk.exam-manifest")}

    assert migrate_schema(old) == current
    assert migrate_schema(copy.deepcopy(current)) == current  # idempotent
    without = {key: value for key, value in old.items() if key != "catalog_link"} | {"schema_version": 7}
    assert migrate_schema(without)["catalog_link"] is None and ExamProject.from_dict(migrate_schema(without)).catalog_link is None
    foreign = {"schema_version": 7, "blattwerk": {"source": "x", "manifest": {"schema": "fremd"}}}
    assert migrate_schema(foreign)["catalog_link"] == {"source": "x", "catalog": {"schema": "fremd"}}  # judged later, never guessed
