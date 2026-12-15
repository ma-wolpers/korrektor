"""Expectation horizon: roles, section order and the one display numbering (pure)."""

from __future__ import annotations

from decimal import Decimal

from blattwerk_fixtures import manifest

from app.adapters.gui import blattwerk_texts
from app.core.domain.blattwerk_catalog import Expectation, catalog_from_manifest
from app.core.domain.expectation_horizon import DEDUCTIONS, OPTIONS, PATH, SHARED, horizon_sections, numbered, role_of


def _catalog():
    return catalog_from_manifest(manifest())


def test_roles_follow_blattwerks_precedence():
    def item(**kwargs) -> Expectation:
        return Expectation(index=0, plain="x", runs=(), **kwargs)

    assert role_of(item(points=Decimal("1"))) == SHARED
    assert role_of(item(points=Decimal("1"), path="a")) == PATH
    assert role_of(item(points=Decimal("1"), path="a", cap=Decimal("2"))) == OPTIONS  # option wins over a letter
    assert role_of(item(points=Decimal("-0.5"))) == DEDUCTIONS
    assert role_of(item(points=None)) == SHARED


def test_sections_order_shared_paths_options_deductions_and_number_in_display_order():
    sections = horizon_sections(_catalog().task("1B").expectations)
    assert [(section.role, section.path) for section in sections] == [(SHARED, None), (PATH, "a"), (PATH, "b"), (DEDUCTIONS, None)]
    shown = [(item.number, item.expectation.index) for section in sections for item in section.items]
    assert shown == [(1, 0), (2, 1), (3, 2), (4, 3), (5, 4)]
    options = horizon_sections(_catalog().task("2").expectations)
    assert [(section.role, section.cap) for section in options] == [(OPTIONS, Decimal("2"))]


def test_notes_without_points_get_no_number_and_numbers_stay_dense():
    raw = manifest()
    raw["tasks"][0]["expectations"].insert(0, {**raw["tasks"][0]["expectations"][0], "index": 9, "points": None, "plain": "Hinweis"})
    task = catalog_from_manifest(raw).task("1A")
    items = [(item.number, item.expectation.index) for section in horizon_sections(task.expectations) for item in section.items]
    assert items == [(None, 9), (1, 0), (2, 1)]
    assert {number: expectation.index for number, expectation in numbered(task.expectations).items()} == {1: 0, 2: 1}


def test_points_text_writes_points_like_the_sheet():
    assert [blattwerk_texts.points_text(value) for value in (Decimal("0.5"), Decimal("-0.5"), 2.0, Decimal("2.0"))] == ["0,5", "−0,5", "2", "2"]
