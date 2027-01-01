"""Auto-Justierung of the Scan-Werkstatt: which page of a submission is which Grundseite, and the new order (pure).

A *Grundseite* (slot) is one page of the exam as printed - a page of the
chosen template PDF, or, without a template, a page at least two persons
have in common. The image analysis (`infrastructure/imaging/scan_auto_adjust.py`)
reduces every scanned page to a `PageFinding`: white? unwritten grid sheet?
how similar to each Grundseite, and is its print really there? Everything after that is decided here,
without images, so the rules are easy to read and to test:

1. `assign_slots` per person: greedy by score, every page and every
   Grundseite used at most once, and only where the page fits (almost) best;
   weak or ambiguous winners are "unsicher", a page whose Grundseite is
   already taken is "doppelt?". After a Nachscan a person has two scans, and
   each of them can contain every Grundseite: `assign_scans` assigns the pages scan by scan,
   and a new page whose Grundseite an old one already is stands for a second copy of it.
   If the image analysis is certain that both are the same sheet, the copy is deleted (`drop_copies`).
2. `consensus_slot_order`: the order of the Grundseiten - the template order,
   or without template a pairwise majority vote over all persons;
   `unsure_neighbours` names the places nobody's pages can prove.
3. `grundseiten_first`: in every order the Grundseiten (and gaps) come first and all
   other pages behind them, so place k is the same page of the exam for everyone.
   `plan_page_order`: Grundseiten in their order, a gap (`MissingPage`) for
   each one the person lacks, then pages without
   Grundseite in their original order, white pages last (deleted).

   With "Nur neue Seiten" the old pages keep their places instead (`scan_page_insert.py`).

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
NOTE_TURNED = "gewendet?"
NOTE_EDGE = "Rand prüfen"


def join_notes(*notes: str) -> str:
    """Several hints on one page as one text ("unsicher · Rand prüfen"); empty ones are left out."""
    return " · ".join(note for note in notes if note)


@dataclass(frozen=True)
class PageFinding:
    """What the analysis found on one original page: white, unwritten grid, similarity to each Grundseite.

    ``printed`` (only with a template) says per Grundseite whether its print was found on the page.
    ``turned_by_writing``: turned by 180° only because of how it is written - a guess the teacher has to check.
    """

    original_page: int
    blank: bool = False
    empty_grid: bool = False
    scores: tuple[float, ...] = ()
    printed: tuple[bool, ...] | None = None
    turned_by_writing: bool = False


@dataclass(frozen=True)
class MatchThresholds:
    """Score limits (from `infrastructure/imaging/tuning.py`; passed in, the domain imports no infrastructure)."""

    min_score: float
    confident_score: float
    confident_margin: float


@dataclass
class SlotAssignment:
    """Result of `assign_slots` for one scan, or of `assign_scans` for one person.

    ``rival_of``: for every "doppelt?" page the page that is its Grundseite instead.
    ``copy_of``: pages that are certainly a second scan of the same sheet, with the page to keep (`drop_copies`).
    ``assumed``: pages that have their Grundseite only because of their place (`scan_page_insert.assume_bound_pages`).
    """

    slot_of: dict[int, int] = field(default_factory=dict)
    notes: dict[int, str] = field(default_factory=dict)
    rival_of: dict[int, int] = field(default_factory=dict)
    copy_of: dict[int, int] = field(default_factory=dict)
    assumed: set[int] = field(default_factory=set)

    def holder_of(self, page: int) -> int:
        """The page that is the Grundseite ``page`` lost, also if it lost to a page that lost itself (two scans)."""
        while page in self.rival_of:
            page = self.rival_of[page]
        return page

    def shown_slots(self) -> dict[int, int]:
        """Which Grundseite every page *shows*: like ``slot_of``, and "doppelt?" pages with the one they lost."""
        return self.slot_of | {page: self.slot_of[self.holder_of(page)] for page in self.rival_of}


@dataclass
class StudentPagePlan:
    """New page order of one person plus review hints; ``deleted`` pages are at the end of ``order``.

    ``order`` holds a `MissingPage` for every Grundseite the person lacks;
    ``slot_of`` names the Grundseite of pages and gaps alike. ``copy_of``: deleted second copies with the page kept.
    """

    order: list[PageKey]
    deleted: set[int]
    slot_of: dict[PageKey, int]
    notes: dict[int, str]
    copy_of: dict[int, int] = field(default_factory=dict)


def _margin(scores: Sequence[float], slot: int) -> float:
    """How far the score of ``slot`` lies above the best other Grundseite (large = unambiguous)."""
    others = [score for index, score in enumerate(scores) if index != slot]
    return scores[slot] - max(others) if others else scores[slot]


def _possible_slots(finding: PageFinding, thresholds: MatchThresholds) -> list[int]:
    """Grundseiten a page may be: those it fits best, or almost as well as its best one.

    A page never falls to a Grundseite it resembles clearly less than another:
    with gaps in the scans such a place is often free, and the wrong page there
    would hide that the right one is missing. A page that is neither similar
    (``confident_score``) nor closer to one Grundseite than to the others
    (``confident_margin``) shows only the common look of the exam and fits none.

    With a template the print decides instead (``PageFinding.printed``): only
    Grundseiten whose print is on the page count, however similar the others
    are, so handwriting never takes the place of a Grundseite. A confirmed one
    needs no margin: heavy writing lowers all scores of a true page.
    """
    if finding.blank or not finding.scores:
        return []
    proven = finding.printed is not None
    slots = [slot for slot in range(len(finding.scores)) if not proven or finding.printed[slot]]
    if not slots:
        return []
    best = max(finding.scores[slot] for slot in slots)
    if not proven and best < thresholds.confident_score and _margin(finding.scores, finding.scores.index(best)) < thresholds.confident_margin:
        return []
    return [slot for slot in slots if finding.scores[slot] >= thresholds.min_score and best - finding.scores[slot] < thresholds.confident_margin]


def assign_slots(findings: Sequence[PageFinding], thresholds: MatchThresholds) -> SlotAssignment:
    """Give each page of one scan at most one Grundseite and each Grundseite at most one page.

    Greedy over all possible (page, Grundseite) pairs (`_possible_slots`) from
    the best score down: a pair is taken when both are still free. White pages take part in nothing. A taken page is "unsicher" when its
    score is below ``confident_score`` or its own second-best Grundseite is
    within ``confident_margin``. A page left without Grundseite although one
    was possible lost against a better page ("doppelt?").
    """
    possible = {finding.original_page: _possible_slots(finding, thresholds) for finding in findings}
    candidates = sorted(
        (
            (finding.scores[slot], finding.original_page, slot)
            for finding in findings
            for slot in possible[finding.original_page]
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
        elif possible[page]:
            result.notes[page] = NOTE_DUPLICATE
            taken = max(possible[page], key=lambda slot: finding.scores[slot])
            result.rival_of[page] = next(other for other, slot in result.slot_of.items() if slot == taken)
    return result


def assign_scans(scans: Sequence[SlotAssignment]) -> SlotAssignment:
    """Join the assignments of one person's scans, the older scan first: a Grundseite belongs to the first scan that has it.

    The page of a later scan that shows the same Grundseite is a second copy of it ("doppelt?").
    """
    result = SlotAssignment()
    for scan in scans:
        page_of = {slot: page for page, slot in result.slot_of.items()}
        result.notes |= scan.notes
        result.rival_of |= scan.rival_of
        result.assumed |= scan.assumed
        for page, slot in scan.slot_of.items():
            if slot in page_of:
                result.notes[page] = NOTE_DUPLICATE
                result.rival_of[page] = page_of[slot]
            else:
                result.slot_of[page] = slot
    return result


def drop_copies(assignment: SlotAssignment, copy_of: Mapping[int, int]) -> None:
    """Enter the certain second copies (in place): they are no Grundseite and nothing to check any more.

    If a copy was the Grundseite, because the page to keep fitted a little worse, that page takes it over.
    """
    for page, kept in copy_of.items():
        slot = assignment.slot_of.pop(page, None)
        if slot is not None:
            assignment.slot_of[kept] = slot
            assignment.notes.pop(kept, None)
            assignment.rival_of.pop(kept, None)
        assignment.notes.pop(page, None)
        assignment.rival_of.pop(page, None)
    assignment.copy_of = dict(copy_of)


def _precedence(assignments: Sequence[Mapping[int, int]], slot_count: int) -> list[list[int]]:
    """What the persons' PDFs say about the order: ``[a][b]`` is 1 if a comes before b, -1 if after, 0 if unknown.

    ``assignments`` are the ``slot_of`` maps of all scans, one per person and scan: a Nachscan
    stands behind the old pages of its person, so only within one scan does the order of the
    PDF mean anything. For every pair of
    Grundseiten only persons having both vote (which comes first in their
    PDF), so a missing or extra page never drags others along - a median of
    page numbers did: without page 2, page 3 of a person sits at place 2.
    Pairs few or no persons have together follow from the others: 1 before 2
    and 2 before 3 make 1 before 3. Such a chain is as strong as its narrowest
    majority, and the stronger direction wins (Schulze method) - so one
    shuffled submission does not outweigh what several others agree on.
    """
    slots = range(slot_count)
    votes = [[0] * slot_count for _ in slots]
    for slot_of in assignments:
        ranked = [slot for _, slot in sorted(slot_of.items())]
        for place, slot in enumerate(ranked):
            for later in ranked[place + 1 :]:
                votes[slot][later] += 1
                votes[later][slot] -= 1
    strength = [[max(vote, 0) for vote in row] for row in votes]
    for via in slots:
        for a in slots:
            for b in slots:
                if a != b:
                    strength[a][b] = max(strength[a][b], min(strength[a][via], strength[via][b]))
    return [[(strength[a][b] > strength[b][a]) - (strength[a][b] < strength[b][a]) for b in slots] for a in slots]


def unsure_neighbours(assignments: Sequence[Mapping[int, int]], slot_order: Sequence[int]) -> list[tuple[int, int]]:
    """Neighbours in ``slot_order`` whose order no submission proves (too few persons have both pages)."""
    precedence = _precedence(assignments, len(slot_order))
    return [(first, second) for first, second in zip(slot_order, slot_order[1:]) if precedence[first][second] == 0]


def consensus_slot_order(assignments: Sequence[Mapping[int, int]], slot_count: int, *, template_order: bool) -> list[int]:
    """Order of the Grundseiten: as printed (template), or by pairwise majority over all persons.

    A Grundseite ranks by won minus lost pairs of `_precedence`; ties by mean
    relative place, then by index. Grundseiten nobody has follow by index.
    """
    if template_order:
        return list(range(slot_count))
    places: dict[int, list[float]] = {slot: [] for slot in range(slot_count)}
    for slot_of in assignments:
        ranked = [slot for _, slot in sorted(slot_of.items())]
        for place, slot in enumerate(ranked):
            places[slot].append(place / max(len(ranked) - 1, 1))
    precedence = _precedence(assignments, slot_count)
    seen = [slot for slot in range(slot_count) if places[slot]]
    ranked_slots = sorted(seen, key=lambda slot: (-sum(precedence[slot]), mean(places[slot]), slot))
    return ranked_slots + [slot for slot in range(slot_count) if not places[slot]]


def sort_out_loose_pages(findings: Sequence[PageFinding], assignment: SlotAssignment) -> tuple[list[int], list[int], dict[int, str]]:
    """``(rest, gone, notes)``: the pages without Grundseite and those to delete, each in original order, and the hints on all pages.

    To delete: white pages and second copies (``SlotAssignment.copy_of``, which need no hint).
    Notes: white pages "leer" (they are deleted), unwritten grid sheets
    without Grundseite "vermutlich leer" (kept, user decision), pages turned
    by their writing "gewendet?", other pages without Grundseite "keine
    Grundseite" unless `assign_slots` already noted them.
    """
    notes: dict[int, str] = {}
    rest, gone = [], []
    for finding in sorted(findings, key=lambda finding: finding.original_page):
        page = finding.original_page
        noted = assignment.notes.get(page, "")
        if finding.blank or page in assignment.copy_of:
            gone.append(page)
            noted = NOTE_BLANK if finding.blank else ""
        elif page in assignment.slot_of:
            noted = noted or (NOTE_TURNED if finding.turned_by_writing else "")
        else:
            rest.append(page)
            noted = NOTE_TURNED if finding.turned_by_writing else noted or (NOTE_GRID if finding.empty_grid else NOTE_UNMATCHED)
        if noted:
            notes[page] = noted
    return rest, gone, notes


def grundseiten_first(order: Sequence[PageKey], slot_of: Mapping[PageKey, int]) -> list[PageKey]:
    """``order`` with Grundseiten and gaps in front and all other pages behind them; within both groups nothing changes.

    The one rule about extra sheets (user decision 2027-01-01): an extra sheet between
    Grundseiten would push the later ones of that person under the shared Bereiche of other pages.
    """
    front = [page for page in order if is_exam_place(page, slot_of)]
    return front + [page for page in order if not is_exam_place(page, slot_of)]


def is_exam_place(page: PageKey, slot_of: Mapping[PageKey, int]) -> bool:
    """Whether ``page`` belongs to the front part of `grundseiten_first`: a Grundseite or a gap."""
    return isinstance(page, MissingPage) or page in slot_of


def plan_page_order(findings: Sequence[PageFinding], assignment: SlotAssignment, slot_order: Sequence[int]) -> StudentPagePlan:
    """New order of one person: Grundseiten in ``slot_order``, then the rest in original order, white pages and second copies last (`sort_out_loose_pages`).

    For every Grundseite the person lacks a `MissingPage` keeps
    the place, also at the end: so place k is the same Grundseite for everyone,
    and pages without Grundseite never stand on the place of a missing one.
    """
    page_of = {slot: page for page, slot in assignment.slot_of.items()}
    slot_of: dict[PageKey, int] = {page_of.get(slot, MissingPage(place)): slot for place, slot in enumerate(slot_order, start=1)}
    rest, gone, notes = sort_out_loose_pages(findings, assignment)
    return StudentPagePlan(order=[*slot_of, *rest, *gone], deleted=set(gone), slot_of=slot_of, notes=notes, copy_of=assignment.copy_of)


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
