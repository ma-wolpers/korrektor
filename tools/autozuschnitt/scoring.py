"""Compare suggested task marks with the marks a person read on the practice pages (pure, no images).

The truth lies next to the practice pages (`tools/uebungsseiten`) as
``marken.json`` and never in the repository. Per page it lists every mark::

    {"x": 235, "y": 865, "geschrieben": "B", "aufgabe": "2B", "art": []}

``x`` is the left edge and ``y`` the middle of the mark in pixels of the
exported image, read by eye (±30 px). ``geschrieben`` is what is really on the
paper, ``aufgabe`` which task it stands for. Marks with an ``art`` from
`NEUTRAL_KINDS` (crossed out, unclear, cut off) count neither way: finding
them is no success and missing them no error.

`PageScore` keeps two views apart on purpose: how many *marks* were found
(``full``, ``letter_only``) and how many *suggestions* are wrong (``wrong``,
``false_alarm``). One percentage would hide whether the recognition is too
careful or too bold.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

TRUTH_NAME = "marken.json"
NEUTRAL_KINDS = frozenset({"durchgestrichen", "unklar", "abgeschnitten"})
MAX_ROW_DISTANCE = 40
MAX_COLUMN_DISTANCE = 110
"""A suggestion belongs to a mark at most this many pixels away (200 dpi; the closest marks are 70 px apart)."""


@dataclass(frozen=True)
class TrueMark:
    """One mark read by a person; ``task`` is empty if it cannot be told."""

    x: float
    y: float
    written: str
    task: str
    neutral: bool = False


@dataclass(frozen=True)
class SuggestedMark:
    """One mark suggested by the program: ``task`` is a full code (``2C``) or a bare letter (``C``)."""

    x: float
    y: float
    task: str


@dataclass(frozen=True)
class Truth:
    """The content of ``marken.json``: task list, documents held back for the final check, marks per image."""

    tasks: str
    held_back: frozenset[int]
    marks: Mapping[str, tuple[TrueMark, ...]]

    def names(self, *, held_back: bool) -> list[str]:
        """Image names of the held-back documents, or of all others, in reading order."""
        return sorted(name for name in self.marks if (document_of(name) in self.held_back) == held_back)


@dataclass
class PageScore:
    """Counts for one page or, added up, for many; ``details`` names every miss for the report."""

    full: int = 0
    letter_only: int = 0
    wrong: int = 0
    missed: int = 0
    false_alarm: int = 0
    pages: int = 0
    clean_pages: int = 0
    details: list[str] = field(default_factory=list)

    @property
    def marks(self) -> int:
        """Marks that count (without the neutral ones)."""
        return self.full + self.letter_only + self.wrong + self.missed

    @property
    def suggestions(self) -> int:
        """Suggestions that count (without those on neutral marks)."""
        return self.full + self.letter_only + self.wrong + self.false_alarm

    @property
    def right_share(self) -> float:
        """Share of the marks found with the right task or the right bare letter."""
        return (self.full + self.letter_only) / self.marks if self.marks else 1.0

    @property
    def wrong_share(self) -> float:
        """Share of the suggestions that are wrong or stand where no mark is."""
        return (self.wrong + self.false_alarm) / self.suggestions if self.suggestions else 0.0

    def add(self, other: PageScore) -> None:
        """Add the counts of ``other``."""
        for name in ("full", "letter_only", "wrong", "missed", "false_alarm", "pages", "clean_pages"):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.details += other.details


def document_of(name: str) -> int:
    """Document number of an exported image: ``d003_s005.jpg`` -> 3."""
    return int(name[1:4])


def load_truth(folder: Path) -> Truth:
    """Read ``marken.json`` of a practice folder."""
    data = json.loads((folder / TRUTH_NAME).read_text("utf-8"))
    marks = {
        name: tuple(
            TrueMark(m["x"], m["y"], m["geschrieben"], m["aufgabe"], bool(NEUTRAL_KINDS & set(m["art"]))) for m in entries
        )
        for name, entries in data["marken"].items()
    }
    return Truth(data["aufgaben"], frozenset(data["pruefen"]), marks)


def _pairs(truth: Sequence[TrueMark], suggested: Sequence[SuggestedMark]) -> dict[int, int]:
    """Assign suggestions to marks, the closest pairs first; every mark and suggestion is used once."""
    distances = sorted(
        (abs(mark.y - guess.y) + 0.3 * abs(mark.x - guess.x), i, j)
        for i, mark in enumerate(truth)
        for j, guess in enumerate(suggested)
        if abs(mark.y - guess.y) <= MAX_ROW_DISTANCE and abs(mark.x - guess.x) <= MAX_COLUMN_DISTANCE
    )
    pairs: dict[int, int] = {}
    used: set[int] = set()
    for _distance, i, j in distances:
        if i not in pairs and j not in used:
            pairs[i] = j
            used.add(j)
    return pairs


def score_page(name: str, truth: Sequence[TrueMark], suggested: Sequence[SuggestedMark]) -> PageScore:
    """Count one page. A page is clean if every mark got its full task and nothing else was suggested."""
    score = PageScore(pages=1)
    pairs = _pairs(truth, suggested)
    for index, mark in enumerate(truth):
        if mark.neutral:
            continue
        guess = suggested[pairs[index]].task if index in pairs else None
        if guess is None:
            score.missed += 1
            score.details.append(f"{name} y={mark.y:.0f}: {mark.task} übersehen")
        elif guess == mark.task:
            score.full += 1
        elif guess.isalpha() and mark.task.endswith(guess):
            score.letter_only += 1
        else:
            score.wrong += 1
            score.details.append(f"{name} y={mark.y:.0f}: {mark.task} als {guess} gelesen")
    matched = set(pairs.values())
    for j, guess in enumerate(suggested):
        if j not in matched:
            score.false_alarm += 1
            score.details.append(f"{name} y={guess.y:.0f}: {guess.task} vorgeschlagen, dort steht keine Marke")
    score.clean_pages = int(not (score.letter_only or score.wrong or score.missed or score.false_alarm))
    return score


def score_pages(names: Iterable[str], truth: Truth, suggested: Mapping[str, Sequence[SuggestedMark]]) -> PageScore:
    """Added-up counts of the pages ``names``."""
    total = PageScore()
    for name in names:
        total.add(score_page(name, truth.marks[name], suggested.get(name, ())))
    return total


def summary(title: str, score: PageScore) -> str:
    """German summary of a score, one figure per line."""
    return "\n".join(
        (
            f"{title}: {score.marks} Marken auf {score.pages} Seiten",
            f"  vollständig richtig  {score.full:4d}",
            f"  nur Buchstabe        {score.letter_only:4d}",
            f"  falsch gelesen       {score.wrong:4d}",
            f"  übersehen            {score.missed:4d}",
            f"  Fehlalarm            {score.false_alarm:4d}",
            f"  Marken richtig       {score.right_share:6.1%}",
            f"  Vorschläge falsch    {score.wrong_share:6.1%}",
            f"  Seiten ohne Korrekturbedarf {score.clean_pages} von {score.pages}",
        )
    )
