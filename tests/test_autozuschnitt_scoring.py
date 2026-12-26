"""Yardstick of the automatic Zuschnitt (`tools/autozuschnitt/scoring`): invented marks only."""

from __future__ import annotations

import json

from tools.autozuschnitt.scoring import SuggestedMark, TrueMark, load_truth, score_page, score_pages, summary


def _true(y: float, task: str, *, neutral: bool = False) -> TrueMark:
    return TrueMark(200, y, task[-1], task, neutral)


def test_every_outcome_is_counted_once():
    truth = [_true(100, "2A"), _true(200, "2B"), _true(300, "2C"), _true(400, "3A")]
    guesses = [SuggestedMark(210, 110, "2A"), SuggestedMark(200, 195, "B"), SuggestedMark(190, 310, "3C"), SuggestedMark(200, 700, "4")]

    score = score_page("d001_s001.jpg", truth, guesses)

    assert (score.full, score.letter_only, score.wrong, score.missed, score.false_alarm) == (1, 1, 1, 1, 1)
    assert score.right_share == 0.5
    assert score.wrong_share == 0.5
    assert score.clean_pages == 0
    assert len(score.details) == 3  # wrong, missed, false alarm


def test_neutral_marks_count_neither_way():
    truth = [_true(100, "5A", neutral=True), _true(300, "5B")]

    found = score_page("d001_s001.jpg", truth, [SuggestedMark(200, 100, "5A"), SuggestedMark(200, 300, "5B")])
    skipped = score_page("d001_s001.jpg", truth, [SuggestedMark(200, 300, "5B")])

    assert found.suggestions == skipped.suggestions == found.marks == 1
    assert found.clean_pages == skipped.clean_pages == 1


def test_the_closest_suggestion_wins_and_the_other_is_a_false_alarm():
    score = score_page("d001_s001.jpg", [_true(100, "1A")], [SuggestedMark(200, 130, "1B"), SuggestedMark(200, 102, "1A")])

    assert (score.full, score.wrong, score.false_alarm) == (1, 0, 1)


def test_a_wrong_letter_is_wrong_even_without_a_number():
    assert score_page("d001_s001.jpg", [_true(100, "1A")], [SuggestedMark(200, 100, "B")]).wrong == 1


def test_truth_file_splits_the_documents(tmp_path):
    mark = {"x": 1, "y": 2, "geschrieben": "A", "aufgabe": "1A", "art": ["unklar"]}
    data = {"aufgaben": "1a-b", "pruefen": [2], "marken": {"d001_s001.jpg": [mark], "d002_s001.jpg": []}}
    (tmp_path / "marken.json").write_text(json.dumps(data), "utf-8")

    truth = load_truth(tmp_path)

    assert truth.names(held_back=True) == ["d002_s001.jpg"]
    assert truth.names(held_back=False) == ["d001_s001.jpg"]
    assert truth.marks["d001_s001.jpg"][0].neutral
    total = score_pages(truth.marks, truth, {})
    assert (total.pages, total.clean_pages, total.marks) == (2, 2, 0)
    assert "Seiten ohne Korrekturbedarf 2 von 2" in summary("Alle", total)
