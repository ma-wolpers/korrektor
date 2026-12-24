"""Erwartungen beim Neueinlesen zuordnen: wortgleich automatisch, sonst Frage mit Vorschlag; Haken wandern mit."""

from __future__ import annotations

from decimal import Decimal

from korrektor.core.domain.blattwerk_catalog import Expectation, TextRun
from korrektor.core.domain.expectation_remap import auto_pairs, questions_for, remap_ticks, suggest, text_key


def _e(index: int, plain: str, points: str | None = "1", **kwargs) -> Expectation:
    return Expectation(index, plain, (TextRun(plain),), Decimal(points) if points is not None else None, **kwargs)


def test_identical_text_pairs_across_a_new_order_and_ignores_whitespace():
    old = [_e(0, "Ansatz"), _e(1, "Ergebnis  richtig"), _e(2, "Notiz", None)]
    new = [_e(0, "Ergebnis richtig"), _e(1, "Neu"), _e(2, "Ansatz"), _e(3, "Notiz", None)]
    assert auto_pairs(old, new) == {0: 2, 1: 0}  # notes without points never take part
    assert text_key(_e(0, " a \n b ")) == "a b"


def test_equal_texts_pair_up_in_order():
    old = [_e(0, "Beispiel"), _e(1, "Beispiel"), _e(2, "Beispiel")]
    new = [_e(0, "Beispiel"), _e(1, "Beispiel")]
    assert auto_pairs(old, new) == {0: 0, 1: 1}


def test_suggestion_takes_the_clearly_most_similar_free_expectation_once():
    old = [_e(0, "Schleife mit Bedingung erklärt"), _e(1, "Variable korrekt benannt"), _e(2, "Etwas ganz anderes")]
    candidates = [_e(5, "Variable richtig benannt"), _e(6, "Schleife mit Abbruchbedingung erklärt"), _e(7, "Xyz")]
    assert suggest(old, candidates) == {0: 6, 1: 5}  # the third stays "new / replaced"
    assert suggest([_e(0, "Ansatz"), _e(1, "Ansatz!")], [_e(4, "Ansatz.")]) == {0: 4}  # each new one only once


def test_only_ticked_unpaired_expectations_become_questions():
    old = [_e(0, "Ansatz"), _e(1, "Rechnung sauber"), _e(2, "Nie abgehakt"), _e(3, "Ergebnis")]
    new = [_e(0, "Ansatz"), _e(1, "Rechnung sauber notiert"), _e(2, "Ergebnis")]
    pairs = auto_pairs(old, new)
    questions = questions_for("1B", old, new, pairs, {0: 3, 1: 2})
    assert [(q.old.index, q.ticked_by, q.suggestion) for q in questions] == [(1, 2, 1)]
    assert [item.index for item in questions[0].candidates] == [1]
    assert questions_for("1B", old, new, pairs, {0: 3}) == []


def test_ticks_follow_the_mapping_and_unmapped_ones_drop():
    new = [_e(0, "A"), _e(1, "B")]
    assert remap_ticks([0, 2, 3], {0: 1, 3: 0}, new, 2.0) == [0, 1]
    assert remap_ticks([5], {5: 9}, new, 2.0) == []  # target unknown in the new catalog


def test_counted_deduction_keeps_its_count_up_to_the_new_maximum():
    new = [_e(0, "Fehler", "-0.5", deduction=True), _e(1, "Ansatz")]
    assert remap_ticks([3, 3, 3], {3: 0}, new, 1.0) == [0, 0]  # 1 P / 0,5 P -> at most 2
    assert remap_ticks([3, 3], {3: 1}, new, 1.0) == [1]  # onto an ordinary expectation: once
