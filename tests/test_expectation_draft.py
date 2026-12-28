"""Entwurf des Erwartungs-Editors, Vertrag mit Blattwerk und das Umhängen der Häkchen (rein)."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from korrektor.adapters.gui.blattwerk_texts import edit_consequences_text, edited_status
from korrektor.core.domain.blattwerk_catalog import BlattwerkLink, CatalogError, catalog_from_manifest, parse_points_text, points_text
from korrektor.core.domain.blattwerk_edit_contract import (
    EDIT_SCHEMA,
    EditItem,
    EditRefused,
    RawExpectation,
    TargetEdit,
    edit_request,
    edited_from_answer,
    known_pairs,
    view_from_answer,
)
from korrektor.core.domain.blattwerk_sync import apply_catalog, catalog_changes, tick_scores
from korrektor.core.domain.expectation_draft import DraftRow, cap_text_of, check_notes, check_rows, is_changed, path_letters, rows_of
from korrektor.core.domain.expectation_horizon import DEDUCTIONS, OPTIONS, PATH, SHARED
from korrektor.core.domain.model_students import PersonTaskCompletion
from korrektor.core.domain.models import ExamProject, TaskDefinition
from tests.blattwerk_fixtures import manifest

ENTRIES = (
    RawExpectation("Klares Urteil", D(1), kind="entscheidung"),
    RawExpectation("Weg eins", D(2), path="a"),
    RawExpectation("Weg zwei", D(2), path="b"),
    RawExpectation("Falsche Schreibweise", D("-0.5"), path="c"),
)


@pytest.mark.parametrize(("text", "value"), [("", None), (" 0,5 ", D("0.5")), ("2.25", D("2.25")), ("−1", D(-1)), ("-0,5", D("-0.5"))])
def test_points_text_is_read_as_it_is_written(text, value):
    assert parse_points_text(text) == value
    assert value is None or parse_points_text(points_text(value)) == value


@pytest.mark.parametrize("text", ["zwei", "1,5,2", "NaN", "Infinity"])
def test_text_that_is_no_number_is_refused(text):
    with pytest.raises(ValueError):
        parse_points_text(text)


def test_untouched_rows_give_exactly_the_old_expectations():
    rows = rows_of(ENTRIES)
    assert [(row.points, row.role, row.path) for row in rows] == [("1", SHARED, None), ("2", PATH, "a"), ("2", PATH, "b"), ("0,5", DEDUCTIONS, None)]
    check = check_rows(rows, "", D(3), ENTRIES)
    assert check.problem is None and check.total == 3
    assert not is_changed(check.items, ENTRIES)  # the hidden way letter of the deduction included


def test_the_sum_follows_the_scoring_rule_and_locks_saving():
    rows = [*rows_of(ENTRIES), DraftRow("Neu", "0,5")]
    check = check_rows(rows, "", D(3), ENTRIES)
    assert check.total == D("3.5") and check.problem == "Die Erwartungen ergeben 3,5 P, die Aufgabe hat 3 P" and check.row is None
    assert check_rows(rows, "", D("3.5"), ENTRIES).problem is None
    with_note = [DraftRow("1. Teil", "1"), DraftRow("nur ein Hinweis")]
    assert check_rows(with_note, "", D(2), ()).problem is not None  # Blattwerk would only warn here
    assert check_rows([DraftRow("nur ein Hinweis")], "", D(2), ()).problem is None


def test_options_share_one_maximum():
    options = tuple(RawExpectation(f"Beispiel {name}", D(1), cap=D(2)) for name in "ABC")
    rows = rows_of(options)
    assert cap_text_of(options) == "2" and cap_text_of(ENTRIES) == ""
    assert not is_changed(check_rows(rows, "2", D(2), options).items, options)
    assert check_rows(rows, "1,5", D("1.5"), options).items[0].raw.cap == D("1.5")
    for typed in ("", "x", "0"):
        assert "Höchstwert" in check_rows(rows, typed, D(2), options).problem


@pytest.mark.parametrize(("row", "part"), [
    (DraftRow("  ", "1"), "Text"), (DraftRow("a", "viel"), "keine Punktzahl"), (DraftRow("a", "-1"), "ohne Minus"),
    (DraftRow("a", "", PATH, "a"), "fehlen die Punkte"), (DraftRow("a", "", kind="formales"), "fehlen die Punkte"), (DraftRow("a", "0", DEDUCTIONS), "Abzug"),
])
def test_a_wrong_row_is_named(row, part):
    check = check_rows([DraftRow("gut", "1"), row], "", D(1), ())
    assert part in check.problem and check.row == 1


def test_way_letters_offer_every_used_one_and_the_next():
    assert path_letters([]) == ["a", "b"]
    assert path_letters([DraftRow(path="b")]) == ["a", "b", "c"]
    assert path_letters([DraftRow(path="z")])[-1] == "z"


def test_notes_change_only_their_text():
    entries = (RawExpectation("Hinweis", D(1)),)
    check = check_notes([DraftRow("Anders", index=0), DraftRow("Neu")], entries)
    assert [item.raw for item in check.items] == [RawExpectation("Anders", D(1)), RawExpectation("Neu")]
    assert check_notes([DraftRow(" ")], ()).row == 0


def _answer(**fields) -> dict:
    return {"schema": EDIT_SCHEMA, "version": 1, "errors": [], **fields}


def test_view_and_request_keep_exact_values():
    entry = {"text": "Weg *eins*", "points": "0.5", "path": "a", "cap": None, "kind": "formales"}
    view = view_from_answer(_answer(
        digest="abc", manifest={}, backup=True, kinds=[{"key": "lernhilfe", "label": "Lernhilfe", "symbol": "x", "deduction_only": True}],
        targets=[{"code": "1B", "notes": False, "entries": [entry]}],
    ))
    [raw] = view.targets[("1B", False)]
    assert raw == RawExpectation("Weg *eins*", D("0.5"), "a", None, "formales") and view.backup and view.kinds[0].deduction_only
    assert edit_request(view, [TargetEdit("1B", False, (EditItem(0, raw),))]) == {
        "digest": "abc", "edits": [{"code": "1B", "notes": False, "items": [{"index": 0, **entry}]}]}


def test_errors_and_foreign_versions_are_reported():
    refused = _answer(errors=[{"code": "EE004", "message": "geht nicht", "target": {"code": "1B", "notes": False}, "position": 2}])
    with pytest.raises(EditRefused, match="geht nicht") as caught:
        edited_from_answer(refused)
    assert (caught.value.target, caught.value.position) == (("1B", False), 2)
    with pytest.raises(CatalogError, match="geht nicht"):
        view_from_answer(refused)
    for answer in ({"schema": "x"}, {**_answer(), "version": 2}, None):
        with pytest.raises(CatalogError):
            view_from_answer(answer)


def _ticked_exam() -> ExamProject:
    exam = ExamProject(
        "e", "Probe", "C:/x", "t", "t", 1, tasks=[TaskDefinition("1B", "1B", 3.0)],
        expectation_ticks={"anna": {"1B": [0, 1, 4, 4]}, "ben": {"1B": [1]}}, blattwerk=BlattwerkLink("k.kbw", "t", manifest()),
    )
    exam.person_task_completions = [PersonTaskCompletion("anna", "1B"), PersonTaskCompletion("ben", "1B")]
    return exam


def _edited(keep, change=None) -> tuple[dict, dict]:
    """``(new manifest, known pairs)``: 1B keeps the expectations ``keep`` (old indices), ``change`` edits the new list."""
    raw = manifest()
    old = raw["tasks"][1]["expectations"]
    new = [dict(old[index], index=position) for position, index in enumerate(keep)]
    if change is not None:
        change(new)
    raw["tasks"][1]["expectations"] = new
    edit = TargetEdit("1B", False, tuple(EditItem(index, RawExpectation("x")) for index in keep))
    return raw, known_pairs([edit, TargetEdit("1", True, ())])


def test_ticks_follow_a_rewritten_expectation_without_a_question():
    raw, pairs = _edited([0, 1, 2, 3, 4], lambda items: items[0].update(plain="Völlig anderer Wortlaut"))
    changes = catalog_changes(_ticked_exam(), catalog_from_manifest(raw), {}, pairs)
    assert not changes.questions and not changes.lost and not changes.dropped
    result = apply_catalog(_ticked_exam(), BlattwerkLink("k.kbw", "t", raw), changes, take_points=False)
    assert result.expectation_ticks == _ticked_exam().expectation_ticks and all(item.is_finished for item in result.person_task_completions)


def test_a_deleted_ticked_expectation_is_named_and_reopens_only_who_had_it():
    raw, pairs = _edited([1, 2, 3, 4], lambda items: items[0].update(points="3"))
    exam, scores = _ticked_exam(), {"anna": {"1B": 2.0}, "ben": {"1B": 2.0}}
    changes = catalog_changes(exam, catalog_from_manifest(raw), scores, pairs)
    assert [(item.code, item.old.plain, item.ticked_by) for item in changes.lost] == [("1B", "Klares Urteil", 1)] and not changes.is_empty
    result = apply_catalog(exam, BlattwerkLink("k.kbw", "t", raw), changes, take_points=False)
    assert result.expectation_ticks == {"anna": {"1B": [0, 3, 3]}, "ben": {"1B": [0]}}
    assert [item.is_finished for item in result.person_task_completions] == [False, True]
    text = edit_consequences_text(changes, tick_scores(result, {**scores}), scores, {"anna": "Anna", "ben": "Ben"})
    assert "„Klares Urteil“ bei 1 Person" in text and "Ben, 1B: 2 → 3 P" in text and "Anna" not in text and text.endswith("Trotzdem speichern?")


def test_an_expectation_that_loses_its_points_loses_its_ticks():
    def change(items):
        items[0].update(points=None)
        items[1].update(points="3")
        items[2].update(points="2")

    raw, pairs = _edited([0, 1, 2, 3, 4], change)
    changes = catalog_changes(_ticked_exam(), catalog_from_manifest(raw), {}, pairs)
    assert [item.old.index for item in changes.lost] == [0] and changes.pairs["1B"] == {1: 1, 2: 2, 3: 3, 4: 4}


def test_a_task_without_any_points_left_drops_all_ticks_but_keeps_the_points():
    raw, pairs = _edited([])
    changes = catalog_changes(_ticked_exam(), catalog_from_manifest(raw), {}, pairs)
    assert changes.dropped == ("1B",) and "alle Häkchen" in edit_consequences_text(changes, [], {}, {})


def test_nothing_to_ask_without_consequences_and_a_status_that_names_hints():
    raw, pairs = _edited([0, 1, 2, 3, 4])
    assert edit_consequences_text(catalog_changes(_ticked_exam(), catalog_from_manifest(raw), {}, pairs), [], {}, {}) == ""
    assert edited_status("1B", 2, ("nur ein Weg",), "kein Platz") == (
        "Erwartungshorizont 1B gespeichert – 2 Bewertung(en) aus den Häkchen neu berechnet – "
        "Sicherungskopie fehlgeschlagen: kein Platz – Hinweis aus Blattwerk: nur ein Weg")
