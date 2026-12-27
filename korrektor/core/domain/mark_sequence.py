"""Which of the many possible task marks of one person are real, and which task do they stand for? (pure)

The reader (`infrastructure/imaging/mark_reader`) looks at every line start
of a person's pages and says how strongly it looks like "2", "2a)", "b)" …
On its own this is not enough: a line may start with "3." because of a list, and
"b)" does not say which task it belongs to. What helps is the order. Somebody
solving tasks mostly goes through the task list. So *all* chains of marks over
all pages of a person are weighed against each other: each mark brings the
evidence of the reader and pays for every unusual step. What a place is
suggested as is what most of the weight agrees on (forward-backward algorithm).
The single best chain would be simpler, but it does not know how narrowly it
won: one misread number would then rename every letter below it.

What a mark stands for follows from the chain, never from a guess (decision of
the user, 2026-12-26):

- number written, or read before and the letters go on without a gap (or the
  same letter starts a second attempt) -> ``2C``
- only one task of the list has this letter -> ``2C``
- otherwise, or if the chains disagree about the number, only the letter ->
  ``C``; the teacher adds the number

A mark the teacher has settled (`fixed`) is kept as it is and the others are
derived around it, so completing one "C" to "2C" also completes the "D" below.

GRENZE: only codes made of a number and at most one letter (``2``, ``2C``) can
be found, not ``2.1A``. Of two marks side by side on one line only one is found.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

_CODE = re.compile(r"^(\d+)([A-Z]?)$")
Written = tuple[int, str]
"""What stands on the paper: number (0 = none) and letter ("" = none)."""
_State = tuple[int, str]
"""Where the chain is: current task number (0 = unknown) and last letter ("" = only the heading so far)."""

_NEXT_TASK = -0.55
_LATER_TASK = -1.55
_PER_SKIPPED_TASK = -0.15
_EARLIER_TASK = -4.3
_AFTER_UNKNOWN = -1.8
_SAME_TASK_AGAIN = -4.15
"""Price of a heading after another task (natural logarithms, like the evidence)."""

_NEXT_LETTER = 0.7
_LETTER_GAP = -2.75
_NEW_FIRST_LETTER = -2.6
_SAME_LETTER_AGAIN = -2.0
"""Price of a letter after another letter; the expected one even counts in its favour. Tuned on the practice pages like the values above."""

_ROW_DISTANCE = 0.7
_JOIN_REACH = 5.4
"""In writing sizes: marks closer than this below each other are one line; a letter this close behind a number belongs to it."""


_SURE_OF_CODE = 0.65
_SURE_OF_MARK = 0.4
"""Share of all chains that must agree on the full code to suggest it, and on anything at all to suggest a mark."""


@dataclass(frozen=True)
class MarkEvidence:
    """One place that may be a mark.

    Positions are in PDF points of the page, ``size`` is the writing size there.
    ``odds`` holds per written form how much more likely it is than "no mark"
    (natural logarithm); hopeless forms are simply missing.
    """

    page: int
    x: float
    y: float
    size: float
    odds: Mapping[Written, float]


@dataclass(frozen=True)
class FoundMark:
    """A suggested mark: ``index`` into the evidence, ``code`` (``2C``, ``2`` or ``C``) and the share of all chains that agree."""

    index: int
    code: str
    certainty: float


class TaskOrder:
    """The task list seen as numbers in order, each with its letters."""

    def __init__(self, codes: Sequence[str]) -> None:
        self.letters: dict[int, list[str]] = {}
        for code in codes:
            if match := _CODE.match(code.strip().upper()):
                letters = self.letters.setdefault(int(match[1]), [])
                if match[2] and match[2] not in letters:
                    letters.append(match[2])
        self._rank = {number: rank for rank, number in enumerate(self.letters)}
        every = [(letter, number) for number, letters in self.letters.items() for letter in letters]
        self._owner = {letter: number for letter, number in every if sum(other == letter for other, _n in every) == 1}
        self.known_letters = {letter for letter, _number in every}

    def owner(self, letter: str) -> int:
        """The only task with this letter, 0 if there are several."""
        return self._owner.get(letter, 0)

    def follows(self, letter: str, number: int, last: str) -> bool:
        """Is ``letter`` the one after ``last`` ("" = the heading) in task ``number``?"""
        letters = self.letters.get(number, [])
        position = letters.index(last) + 1 if last in letters else 0
        return position < len(letters) and letters[position] == letter

    def task_step(self, before: int, number: int) -> float:
        """Price of going from task ``before`` to task ``number``."""
        if before not in self._rank:
            return _AFTER_UNKNOWN
        distance = self._rank[number] - self._rank[before]
        if distance == 1:
            return _NEXT_TASK
        if distance > 1:
            return _LATER_TASK + _PER_SKIPPED_TASK * (distance - 2)
        return _SAME_TASK_AGAIN if distance == 0 else _EARLIER_TASK

    def step(self, state: _State, written: Written) -> tuple[_State, float] | None:
        """State after reading ``written`` and its price; ``None`` if the task list has no such task."""
        number, letter = written
        before, last = state
        if number:
            if number not in self.letters or (letter and letter not in self.letters[number]):
                return None
            if not letter:
                return (number, ""), self.task_step(before, number)
            if number == before:
                return (number, letter), self._letter_price(letter, number, last)
            return (number, letter), self.task_step(before, number) + (0.0 if self.follows(letter, number, "") else _LETTER_GAP / 2)
        if letter not in self.known_letters:
            return None
        price = self._letter_price(letter, before, last)
        goes_on = before and (self.follows(letter, before, last) or letter == last)
        return (before if goes_on else self.owner(letter), letter), price

    def _letter_price(self, letter: str, number: int, last: str) -> float:
        """Price of a letter after ``last``; without a known task the alphabet counts."""
        if letter == last:
            return _SAME_LETTER_AGAIN
        if self.follows(letter, number, last) if number else (last and ord(letter) == ord(last) + 1):
            return _NEXT_LETTER
        return _NEW_FIRST_LETTER if letter == "A" else _LETTER_GAP


def written_form(code: str) -> Written:
    """Settled code -> what the chain treats as written: ``2C`` -> ``(2, "C")``, ``C`` -> ``(0, "C")``."""
    match = _CODE.match(code)
    return (int(match[1]), match[2]) if match else (0, code)


def _joined(evidence: Sequence[MarkEvidence]) -> list[dict[Written, float]]:
    """The odds of every place, with "2." and an "a)" behind it on the same line also read as "2a)"."""
    result = [dict(place.odds) for place in evidence]
    for i, first in enumerate(evidence):
        numbers = [(form[0], odds) for form, odds in first.odds.items() if form[0] and not form[1]]
        if not numbers:
            continue
        for second in evidence:
            behind = second.page == first.page and abs(second.y - first.y) < _ROW_DISTANCE * first.size
            if not behind or not 0.5 * first.size < second.x - first.x < _JOIN_REACH * first.size:
                continue
            for (number, letter), odds in second.odds.items():
                if number or odds <= 0:
                    continue
                for task, own in numbers:
                    if own > 0:
                        result[i][task, letter] = max(result[i].get((task, letter), 0.0), own + odds)
    return result


def _same_row(evidence: Sequence[MarkEvidence], one: int, other: int) -> bool:
    """Do two places stand on one line, so that only one of them can be a mark?"""
    a, b = evidence[one], evidence[other]
    return one == other or (a.page == b.page and abs(a.y - b.y) < _ROW_DISTANCE * max(a.size, b.size))


class _Chains:
    """All chains of marks over the evidence of one person and their weights.

    A chain goes from mark to mark. After the mark ``i`` it may go on with any
    place from ``self._next[i]`` on, the first one below its line.
    ``_before[i]`` holds the added-up weight of all beginnings that may take
    place ``i`` next, by state; ``_after[i]`` that of all endings which choose
    among the places from ``i`` on. Weights grow by many powers of ten, so each
    table is scaled and the logarithm of its scale kept.
    """

    def __init__(self, evidence: Sequence[MarkEvidence], order: TaskOrder, fixed: Mapping[int, str]) -> None:
        self._order, self._fixed, self._steps = order, fixed, {}
        blocked = {i for i in range(len(evidence)) for settled in fixed if i != settled and _same_row(evidence, i, settled)}
        self._forms: list[dict[Written, float]] = []
        for index, odds in enumerate(_joined(evidence)):
            if index in fixed:
                odds = {written_form(fixed[index]): 0.0}
            self._forms.append({} if index in blocked else {form: math.exp(value) for form, value in odds.items()})
        self._next = [next((k for k in range(i + 1, len(evidence)) if not _same_row(evidence, i, k)), len(evidence)) for i in range(len(evidence))]
        self._before = self._beginnings()
        self._after = self._endings()

    def _step(self, state: _State, written: Written) -> tuple[_State, float] | None:
        """`TaskOrder.step` with the price as a factor; asked for the same steps over and over."""
        if (state, written) not in self._steps:
            step = self._order.step(state, written)
            self._steps[state, written] = step and (step[0], math.exp(step[1]))
        return self._steps[state, written]

    def _marked(self, index: int, before: Mapping[_State, float]) -> dict[_State, float]:
        """Weights by state after taking place ``index`` as a mark."""
        result: dict[_State, float] = defaultdict(float)
        for written, own in self._forms[index].items():
            for state, weight in before.items():
                if step := self._step(state, written):
                    result[step[0]] += weight * own * step[1]
        return result

    def _beginnings(self) -> list[tuple[dict[_State, float], float]]:
        """Weight of everything before each place, from the first to the last."""
        weights: dict[_State, float] = {(0, ""): 1.0}
        scale = 0.0
        tables, arriving = [], defaultdict(list)
        for index in range(len(self._forms)):
            weights = dict(weights)  # the last table keeps its own
            for mark, chains, own_scale in arriving.pop(index, ()):
                if mark in self._fixed:
                    weights = {}
                for state, weight in chains.items():
                    weights[state] = weights.get(state, 0.0) + weight * math.exp(own_scale - scale)
            weights, scale = _scaled(weights, scale)
            tables.append((weights, scale))
            if chains := self._marked(index, weights):
                arriving[self._next[index]].append((index, chains, scale))
        return tables

    def _endings(self) -> list[tuple[dict[_State, float], float]]:
        """Weight of everything from each place on, from the last to the first; one more table for the end."""
        states = {state for weights, _scale in self._before for state in weights} | {(0, "")}
        for index, (weights, _scale) in enumerate(self._before):
            states |= self._marked(index, weights).keys()
        weights, scale = dict.fromkeys(states, 1.0), 0.0
        tables = [(weights, scale)] * (len(self._forms) + 1)
        for index in range(len(self._forms) - 1, -1, -1):
            later, later_scale = tables[self._next[index]]
            factor = math.exp(later_scale - scale)
            weights = dict.fromkeys(states, 0.0) if index in self._fixed else dict(weights)
            for written, own in self._forms[index].items():
                for state in states:
                    if step := self._step(state, written):
                        weights[state] += own * step[1] * later.get(step[0], 0.0) * factor
            weights, scale = _scaled(weights, scale)
            tables[index] = (weights, scale)
        return tables

    def shares(self, index: int) -> dict[str, float]:
        """For every code the share of all chains in which place ``index`` is a mark with this code."""
        if not self._forms[index]:
            return {}
        before, before_scale = self._before[index]
        after, after_scale = self._after[self._next[index]]
        whole, whole_scale = self._after[0]
        total = whole[0, ""]
        result: dict[str, float] = {}
        for (number, letter), weight in self._marked(index, before).items():
            if total and (share := weight * after.get((number, letter), 0.0) / total):
                result[f"{number or ''}{letter}"] = share * math.exp(before_scale + after_scale - whole_scale)
        return result


def _scaled(weights: dict[_State, float], scale: float) -> tuple[dict[_State, float], float]:
    """Divide the weights by the largest one and move it into the scale (a logarithm)."""
    largest = max(weights.values(), default=0.0)
    if not largest:
        return weights, scale
    return {state: weight / largest for state, weight in weights.items()}, scale + math.log(largest)


def _suggestion(shares: Mapping[str, float]) -> tuple[str, float]:
    """The code to suggest and its share: the full code if the chains agree on it, else the letter they agree on."""
    code = max(shares, key=shares.__getitem__)
    if shares[code] >= _SURE_OF_CODE:
        return code, shares[code]
    letters: dict[str, float] = defaultdict(float)
    for other, share in shares.items():
        if other[-1].isalpha():
            letters[other[-1]] += share
    letter = max(letters, key=letters.__getitem__, default="")
    return (letter, letters[letter]) if letter and letters[letter] > shares[code] else (code, shares[code])


def find_marks(evidence: Sequence[MarkEvidence], tasks: Sequence[str], fixed: Mapping[int, str] | None = None) -> list[FoundMark]:
    """The marks of one person, at most one per line.

    Args:
        evidence: Places in reading order (by page, then from top to bottom).
        tasks: The exam's task codes in order.
        fixed: Settled codes by index into ``evidence``: these places are marks, with exactly this code.

    Returns:
        The marks in reading order.
    """
    fixed = fixed or {}
    chains = _Chains(evidence, TaskOrder(tasks), fixed)
    shares = [chains.shares(index) for index in range(len(evidence))]
    found = [FoundMark(index, code, 1.0) for index, code in fixed.items()]
    taken = set(fixed)
    for index in sorted(range(len(evidence)), key=lambda i: -sum(shares[i].values())):
        row = [i for i in range(len(evidence)) if _same_row(evidence, index, i)]
        if not shares[index] or taken.intersection(row):
            continue
        together: dict[str, float] = defaultdict(float)  # two places on one line may both look like the start of the mark
        for i in row:
            for code, share in shares[i].items():
                together[code] += share
        code, certainty = _suggestion(together)
        if certainty >= _SURE_OF_MARK:
            found.append(FoundMark(index, code, certainty))
            taken.add(index)
    return sorted(found, key=lambda mark: mark.index)
