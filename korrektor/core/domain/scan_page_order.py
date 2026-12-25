"""Auto-Korrektur of the Scan-Werkstatt: which page of a submission is which Grundseite, and the new order (pure).

A *Grundseite* (slot) is one page of the exam as printed - a page of the
chosen template PDF, or, without a template, a page of the reference
submission. The image analysis (`infrastructure/imaging/scan_autocorrect.py`)
reduces every scanned page to a `PageFinding`: white? unwritten grid sheet?
how similar to each Grundseite? Everything after that is decided here,
without images, so the rules are easy to read and to test:

1. `assign_slots` per person: greedy by score, every page and every
   Grundseite used at most once; weak or ambiguous winners are "unsicher",
   a page whose Grundseite is already taken is "doppelt?".
2. `consensus_slot_order`: the order of the Grundseiten - the template order,
   or without template a pairwise majority vote over all persons.
3. `plan_page_order`: Grundseiten in that order, then pages without
   Grundseite in their original order, white pages last (deleted).

4. Later re-sorting by hand (`move_slot`, `place_slot_page`): one Grundseite
   gets another place in the order, and every person's page follows it.

Page numbers are the original 1-based numbers within the person's PDF (the
key of the Scan-Werkstatt page model); slots are 0-based indices. A page
missing in the scan takes part in an order as a `MissingPage`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from statistics import mean


@dataclass(frozen=True)
class MissingPage:
    """A gap in one person's page order: a page of the exam that is not in the scan.

    An own type instead of a special number, so it can never be taken for a page
    of the PDF. ``key`` only tells the gaps of one person apart.
    """

    key: int


PageKey = int | MissingPage
"""Identity of an entry in a page order: an original page number or a gap."""

NOTE_BLANK = "leer"
NOTE_GRID = "vermutlich leer"
NOTE_UNMATCHED = "keine Grundseite"
NOTE_DUPLICATE = "doppelt?"
NOTE_UNSURE = "unsicher"


@dataclass(frozen=True)
class PageFinding:
    """What the analysis found on one original page: white, unwritten grid, similarity to each Grundseite."""

    original_page: int
    blank: bool = False
    empty_grid: bool = False
    scores: tuple[float, ...] = ()


@dataclass(frozen=True)
class MatchThresholds:
    """Score limits (from `infrastructure/imaging/tuning.py`; passed in, the domain imports no infrastructure)."""

    min_score: float
    confident_score: float
    confident_margin: float


@dataclass
class SlotAssignment:
    """Result of `assign_slots` for one person."""

    slot_of: dict[int, int] = field(default_factory=dict)
    notes: dict[int, str] = field(default_factory=dict)


@dataclass
class StudentPagePlan:
    """New page order of one person plus review hints; ``deleted`` pages are at the end of ``order``."""

    order: list[int]
    deleted: set[int]
    slot_of: dict[int, int]
    notes: dict[int, str]
    missing_slots: list[int]


def _margin(scores: Sequence[float], slot: int) -> float:
    """How far the score of ``slot`` lies above the best other Grundseite (large = unambiguous)."""
    others = [score for index, score in enumerate(scores) if index != slot]
    return scores[slot] - max(others) if others else scores[slot]


def assign_slots(findings: Sequence[PageFinding], thresholds: MatchThresholds) -> SlotAssignment:
    """Give each page of one person at most one Grundseite and each Grundseite at most one page.

    Greedy over all (page, Grundseite) pairs from the best score down: a pair
    is taken when both are still free and the score reaches ``min_score``.
    White pages take part in nothing. A taken page is "unsicher" when its
    score is below ``confident_score`` or its own second-best Grundseite is
    within ``confident_margin``. A page left without Grundseite although it
    reached ``min_score`` somewhere lost against a better page ("doppelt?").
    """
    candidates = sorted(
        (
            (score, finding.original_page, slot)
            for finding in findings
            if not finding.blank
            for slot, score in enumerate(finding.scores)
            if score >= thresholds.min_score
        ),
        key=lambda item: (-item[0], item[1], item[2]),
    )
    result = SlotAssignment()
    used_slots: set[int] = set()
    for score, page, slot in candidates:
        if page in result.slot_of or slot in used_slots:
            continue
        result.slot_of[page] = slot
        used_slots.add(slot)
    for finding in findings:
        page = finding.original_page
        if finding.blank:
            continue
        if page in result.slot_of:
            slot = result.slot_of[page]
            if finding.scores[slot] < thresholds.confident_score or _margin(finding.scores, slot) < thresholds.confident_margin:
                result.notes[page] = NOTE_UNSURE
        elif any(score >= thresholds.min_score for score in finding.scores):
            result.notes[page] = NOTE_DUPLICATE
    return result


def consensus_slot_order(assignments: Sequence[Mapping[int, int]], slot_count: int, *, template_order: bool) -> list[int]:
    """Order of the Grundseiten: as printed (template), or by pairwise majority over all persons (Copeland).

    ``assignments`` are the ``slot_of`` maps of all persons. For every pair
    of Grundseiten only persons having both vote (which comes first in their
    PDF), so a missing or extra page never drags others along - a median of
    page numbers did: without page 2, page 3 of a person sits at place 2.
    A Grundseite ranks by won minus lost pairs; ties by mean relative place,
    then by index. Grundseiten nobody has follow by index.
    """
    if template_order:
        return list(range(slot_count))
    places: dict[int, list[float]] = {slot: [] for slot in range(slot_count)}
    before = [[0] * slot_count for _ in range(slot_count)]
    for slot_of in assignments:
        ranked = [slot for _, slot in sorted(slot_of.items())]
        for place, slot in enumerate(ranked):
            places[slot].append(place / max(len(ranked) - 1, 1))
            for later in ranked[place + 1 :]:
                before[slot][later] += 1
    seen = [slot for slot in range(slot_count) if places[slot]]

    def copeland(slot: int) -> int:
        return sum((before[slot][other] > before[other][slot]) - (before[slot][other] < before[other][slot]) for other in seen if other != slot)

    # sorted() on the original list: list.sort() empties `seen` while it runs, and copeland() reads it
    ranked_slots = sorted(seen, key=lambda slot: (-copeland(slot), mean(places[slot]), slot))
    return ranked_slots + [slot for slot in range(slot_count) if not places[slot]]


def plan_page_order(
    findings: Sequence[PageFinding], assignment: SlotAssignment, slot_order: Sequence[int], *, expected_slots: Sequence[int] = ()
) -> StudentPagePlan:
    """New order of one person: Grundseiten in ``slot_order``, then the rest in original order, white pages last.

    Notes: white pages "leer" (they are deleted), unwritten grid sheets
    without Grundseite "vermutlich leer" (kept, user decision), other pages
    without Grundseite "keine Grundseite" unless `assign_slots` already
    noted them. ``expected_slots`` lists the Grundseiten a person should
    have (those most others have); the ones this person lacks are returned
    as ``missing_slots`` - their later pages then sit one place too early.
    """
    rank = {slot: index for index, slot in enumerate(slot_order)}
    notes = dict(assignment.notes)
    by_original = sorted(findings, key=lambda finding: finding.original_page)
    matched = sorted(assignment.slot_of, key=lambda page: rank.get(assignment.slot_of[page], len(rank)))
    rest, blank = [], []
    for finding in by_original:
        page = finding.original_page
        if finding.blank:
            blank.append(page)
            notes[page] = NOTE_BLANK
        elif page not in assignment.slot_of:
            rest.append(page)
            if page not in notes:
                notes[page] = NOTE_GRID if finding.empty_grid else NOTE_UNMATCHED
    taken = set(assignment.slot_of.values())
    return StudentPagePlan(
        order=matched + rest + blank,
        deleted=set(blank),
        slot_of=dict(assignment.slot_of),
        notes=notes,
        missing_slots=[slot for slot in slot_order if slot in set(expected_slots) and slot not in taken],
    )


def move_slot(slot_order: Sequence[int], slot: int, target: int, *, after: bool) -> list[int]:
    """New order of the Grundseiten after ``slot`` was moved directly before (or ``after``) ``target``.

    Example: ``move_slot([1, 2, 3], 3, 1, after=False)`` -> ``[3, 1, 2]``.
    """
    rest = [other for other in slot_order if other != slot]
    rest.insert(rest.index(target) + int(after), slot)
    return rest


def place_slot_page(
    order: Sequence[PageKey], slot_of: Mapping[PageKey, int], slot_order: Sequence[int], page: PageKey, *, after: bool
) -> list[PageKey]:
    """Page order of one person after the Grundseite of ``page`` got a new place in ``slot_order``.

    Only ``page`` moves; Zusatzblätter and hand-made deviations of the other
    pages stay where they are. A page that already stands right (behind all
    earlier, before all later Grundseiten this person has) does not move, so
    a person without the page it was moved past keeps the order untouched.

    Args:
        order: The person's pages (and gaps) in their current order.
        slot_of: Grundseite per original page of that person (must contain ``page``).
        slot_order: The *new* order of all Grundseiten.
        page: The page to place.
        after: Direction of the move: ``True`` (down) anchors directly behind the
            nearest earlier Grundseite, ``False`` (up) directly before the nearest
            later one; the other anchor is used if that one is missing.
    """
    rank = {slot: index for index, slot in enumerate(slot_order)}
    own = rank[slot_of[page]]
    place = list(order).index(page)
    rest = [other for other in order if other != page]
    ranked = [(rank[slot_of[other]], index) for index, other in enumerate(rest) if other in slot_of]
    earlier = [item for item in ranked if item[0] < own]
    later = [item for item in ranked if item[0] > own]
    if all(index < place for _, index in earlier) and all(index >= place for _, index in later):
        return list(order)
    behind_earlier = max(earlier)[1] + 1 if earlier else None
    before_later = min(later)[1] if later else None
    first, second = (behind_earlier, before_later) if after else (before_later, behind_earlier)
    rest.insert(first if first is not None else second, page)
    return rest


def expected_slots(assignments: Sequence[Mapping[int, int]], slot_count: int) -> list[int]:
    """Grundseiten at least half of the persons have - a person without one of them is missing a page."""
    if not assignments:
        return []
    counts = [0] * slot_count
    for slot_of in assignments:
        for slot in set(slot_of.values()):
            counts[slot] += 1
    return [slot for slot, count in enumerate(counts) if count * 2 >= len(assignments)]
