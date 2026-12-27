"""Order of the task marks (`core/domain/mark_sequence`): invented evidence, no images."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from itertools import combinations

import pytest

from korrektor.core.domain.mark_sequence import MarkEvidence, TaskOrder, _Chains, find_marks, written_form

TASKS = ["1A", "1B", "1C", "2A", "2B", "2C", "2D", "3A", "3B", "4"]


def _pages(*pages: list, size: float = 10.0) -> list[MarkEvidence]:
    """Evidence from ``"2A"``-like texts, one line each; ``(text, odds)`` or a dict sets the evidence, a list several places on a line."""
    result = []
    for page, lines in enumerate(pages, start=1):
        for row, line in enumerate(lines):
            for column, entry in enumerate(line if isinstance(line, list) else [line]):
                if isinstance(entry, dict):
                    odds = {written_form(code): value for code, value in entry.items()}
                else:
                    code, value = entry if isinstance(entry, tuple) else (entry, 6.0)
                    odds = {written_form(code): value} if code else {}
                result.append(MarkEvidence(page, 50.0 + 40 * column, 100.0 + 30 * row, size, odds))
    return result


def _codes(evidence: list[MarkEvidence], tasks: list[str] = TASKS, fixed: dict[int, str] | None = None) -> list[str]:
    return [mark.code for mark in find_marks(evidence, tasks, fixed)]


def test_letters_take_the_number_of_their_heading():
    assert _codes(_pages(["1", "A", "B", "", "C", "2", "A"])) == ["1", "1A", "1B", "1C", "2", "2A"]


def test_the_number_may_stand_on_the_page_before():
    assert _codes(_pages(["2", "A"], ["B", "C"])) == ["2", "2A", "2B", "2C"]


def test_without_any_number_only_the_letter_is_suggested():
    assert _codes(_pages(["A", "B"])) == ["A", "B"]


def test_a_gap_in_the_letters_leaves_the_number_open_also_for_the_next_ones():
    assert _codes(_pages(["2A", "C", "D"], ["3A"])) == ["2A", "C", "2D", "3A"]  # only task 2 has a D


def test_a_new_first_letter_without_number_is_not_guessed():
    assert _codes(_pages(["1A", "1B", "1C", "A", "B"])) == ["1A", "1B", "1C", "A", "B"]


def test_a_letter_only_one_task_has_gets_its_number():
    assert _codes(_pages(["D"])) == ["2D"]


def test_marks_outside_the_task_list_are_ignored():
    assert _codes(_pages(["1", "A", "7", "2E", "B"])) == ["1", "1A", "1B"]


def test_weak_evidence_against_the_order_loses():
    """"3. Wurzel" inside task 1: the line looks a little like a mark, but the letters go on behind it."""
    assert _codes(_pages(["1", "A", ("3", 1.5), "B", "C"])) == ["1", "1A", "1B", "1C"]


def test_going_back_to_an_earlier_task_is_possible_with_clear_evidence():
    assert _codes(_pages(["3", "A", "B", "1", "A"])) == ["3", "3A", "3B", "1", "1A"]


def test_the_order_decides_between_similar_readings():
    assert _codes(_pages(["1", "A", {"A": 3.0, "B": 2.5}, "C"])) == ["1", "1A", "1B", "1C"]


def test_number_and_letter_apart_on_one_line_are_one_mark():
    marks = find_marks(_pages([["2", "A"], "B"]), TASKS)

    assert [(mark.index, mark.code) for mark in marks] == [(0, "2A"), (2, "2B")]


def test_a_settled_mark_completes_the_following_ones():
    evidence = _pages(["C", "3", "A"], ["B"])
    assert _codes(evidence) == ["C", "3", "3A", "3B"]

    evidence = _pages(["A", "B", "C"])
    assert _codes(evidence, fixed={0: "1A"}) == ["1A", "1B", "1C"]


def test_a_settled_mark_is_kept_even_without_evidence():
    evidence = _pages(["1", "A", "", "C"])

    assert _codes(evidence, fixed={2: "3B"}) == ["1", "1A", "3B", "C"]


def test_the_same_letter_again_is_a_second_attempt_at_the_task():
    assert _codes(_pages(["2A", "B", "B", "C"])) == ["2A", "2B", "2B", "2C"]


def test_nothing_to_find():
    assert find_marks([], TASKS) == []
    assert _codes(_pages(["", ""])) == []
    assert _codes(_pages(["1"]), tasks=[]) == []


def test_task_order_reads_only_numbers_with_a_letter():
    order = TaskOrder(["1A", "2.1A", "1b", "3"])

    assert order.letters == {1: ["A", "B"], 3: []}
    assert order.owner("B") == 1
    assert order.owner("C") == 0


def test_a_doubtful_number_leaves_only_the_letters():
    """5 or 6? Guessing would name every letter below it wrong in half of the cases."""
    tasks = ["5A", "5B", "6A", "6B"]

    assert _codes(_pages([{"5": 4.0, "6": 4.0}, "A", "B"]), tasks)[1:] == ["A", "B"]
    assert _codes(_pages([{"5": 6.0, "6": 2.0}, "A", "B"]), tasks) == ["5", "5A", "5B"]


def test_certainty_tells_clear_marks_from_doubtful_ones():
    clear, doubtful = find_marks(_pages(["1A", ("1B", 1.2)]), TASKS)

    assert clear.certainty > 0.95 > doubtful.certainty


@pytest.mark.parametrize("fixed", [{}, {2: "1B"}])
def test_shares_match_counting_every_chain(fixed):
    """The two passes over the evidence give the same as writing down all possible chains."""
    rng, order = random.Random(5), TaskOrder(TASKS)
    forms = ["1", "2", "A", "B", "1B", "2A", "D"]
    evidence = _pages([{form: rng.uniform(-2, 3) for form in rng.sample(forms, 3)} for _ in range(5)])
    weights, total = defaultdict(float), 0.0

    def follow(chain, state, weight, codes):
        nonlocal total
        if not chain:
            total += weight
            for index, code in codes:
                weights[index, code] += weight
            return
        odds = {written_form(fixed[chain[0]]): 0.0} if chain[0] in fixed else evidence[chain[0]].odds
        for form, value in odds.items():
            if step := order.step(state, form):
                (number, letter), price = step
                follow(chain[1:], step[0], weight * math.exp(value + price), [*codes, (chain[0], f"{number or ''}{letter}")])

    for length in range(6):
        for chain in combinations(range(5), length):
            if set(fixed) <= set(chain):
                follow(chain, (0, ""), 1.0, [])

    chains = _Chains(evidence, order, fixed)
    for index in range(5):
        shares = chains.shares(index)
        assert shares == pytest.approx({code: w / total for (i, code), w in weights.items() if i == index})


def test_hundreds_of_strong_marks_do_not_overflow():
    marks = find_marks(_pages(*[[("1", 9.0), ("A", 9.0), ("B", 9.0), ("2A", 9.0)]] * 40), TASKS)

    assert len(marks) == 160
