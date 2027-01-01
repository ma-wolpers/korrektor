"""Auto-Justierung of the Scan-Werkstatt: suggest order, rotation, shift and deletion for every page.

The percentage follows the time the steps really take (`adjust_effort.py`).

`run_auto_adjust` is a generator so the GUI can run it in small steps in
the Tk loop (PyMuPDF must stay on the UI thread): every ``next()`` does
about one page of work and yields a `Progress`; the `AutoResult` comes as
the generator's return value. Nothing is written - the result only fills
the Scan-Werkstatt's pending edits, which the teacher checks and applies.

Steps (page rules in `core/domain/scan_page_order.py`, page work in
`scan_pages.py`):

1. read: rasterize, white page?, deskew angle;
2. Grundseiten: the template pages, or the print at least two persons have
   in common (`grundseiten_discovery.py`);
3. match: per page the quarter turn and the similarity to each Grundseite;
   with a template also the proof that its print is on the page (`print_check.py`);
   without template a Grundseite whose pages are mostly upside down was
   itself upside down - all of them turn by 180°;
   pages no print can turn are turned by their handwriting (`writing_direction.py`);
4. order per person (domain rules), with a gap for every page that is missing;
5. place: the pages of a Grundseite onto each other (`scan_placement.py`); no
   edit may push writing off the page (`ink_guard.py`).

After a Nachscan a person has two scans, old and new pages (`ScanSource.new_pages`); steps 2 to 4
treat them as two scans, so a page may be there twice. With ``only_new`` the old pages are fixed
(`ScannedPage.fixed`) and the new ones are put between them (`core/domain/scan_page_insert.py`).
"""

from __future__ import annotations

from collections.abc import Generator, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field, replace
from pathlib import Path

from korrektor.core.domain.page_geometry import normalize_rotation
from korrektor.core.domain.scan_page_insert import assume_bound_pages, insert_new_pages
from korrektor.core.domain.scan_page_order import (
    NOTE_EDGE,
    MatchThresholds,
    MissingPage,
    PageFinding,
    PageKey,
    SlotAssignment,
    StudentPagePlan,
    assign_scans,
    assign_slots,
    consensus_slot_order,
    drop_copies,
    join_notes,
    plan_page_order,
    unsure_neighbours,
)
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.adjust_effort import DIRECTION, READ, Effort
from korrektor.infrastructure.imaging.analysis_progress import Progress, WorkMeter
from korrektor.infrastructure.imaging.grundseiten_discovery import discover_references
from korrektor.infrastructure.imaging.ink_guard import keep_ink
from korrektor.infrastructure.imaging.page_copies import Pair, copy_pairs, find_copies, pair_cost
from korrektor.infrastructure.imaging.print_check import confirm_print, print_pattern
from korrektor.infrastructure.imaging.scan_pages import (
    Reference,
    ScannedPage,
    empty_grid,
    flip,
    match_page,
    quarter_candidates,
    read_page,
    turn_by_writing,
)
from korrektor.infrastructure.imaging.scan_placement import PageId, Placement, place_pages, placement_cost
from korrektor.infrastructure.imaging.template_alignment import template_pages
from korrektor.infrastructure.pdf.page_editing import PageEdit
from korrektor.infrastructure.pdf.pdf_io import open_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly

_MM = 72.0 / 25.4


@dataclass(frozen=True)
class ScanSource:
    """One person's PDF to analyse, page numbers as in the PDF.

    ``new_pages``: pages that count as new, ``marked_pages``: those with correction marks,
    ``bound_pages``: with marks in shared Bereiche (all from `core/domain/page_origin.py`). ``order``: the
    saved order with the known gaps, needed for "Nur neue Seiten"; empty = the PDF as it is.
    """

    pdf: str
    path: Path
    _: KW_ONLY
    new_pages: frozenset[int] = frozenset()
    marked_pages: frozenset[int] = frozenset()
    bound_pages: frozenset[int] = frozenset()
    order: tuple[PageKey, ...] = ()


@dataclass
class AutoPagePlan:
    """Suggestion for one person's PDF, in the Scan-Werkstatt page model (keys = original page numbers).

    ``order`` has a `MissingPage` for every page missing in the scan. ``slot_of``
    uses *Grundseiten numbers*: 1-based places in the final order (with
    template: its non-white pages), what the page list shows as "GS k".
    ``copy_of``: deleted pages that are a second scan of another page, with that page.
    """

    order: list[PageKey]
    edits: dict[int, PageEdit]
    slot_of: dict[PageKey, int]
    notes: dict[int, str]
    copy_of: dict[int, int] = field(default_factory=dict)

    @property
    def missing_slots(self) -> list[int]:
        """Numbers of the Grundseiten this person's scan lacks."""
        return [slot for page, slot in self.slot_of.items() if isinstance(page, MissingPage)]


@dataclass
class AutoResult:
    """Suggestions for all analysed PDFs.

    ``slot_count`` Grundseiten were found, in the template or in the
    submissions. ``unsure_neighbours`` are pairs of Grundseiten numbers whose
    order the submissions do not prove (never with a template). ``scales``:
    the printer scale corrected per scaled page (only with a template).
    With ``only_new``: ``placed_count`` new pages got a Grundseite, ``fixed_count`` old ones stayed as they are.
    """

    plans: dict[str, AutoPagePlan] = field(default_factory=dict)
    slot_count: int = 0
    used_template: bool = False
    unsure_neighbours: list[tuple[int, int]] = field(default_factory=list)
    scales: list[float] = field(default_factory=list)
    only_new: bool = False
    placed_count: int = 0
    fixed_count: int = 0


def _thresholds(with_template: bool) -> MatchThresholds:
    """Score limits of the assignment.

    A template knows every page of the exam, so the best match may be weak -
    the print check (`print_check.py`) proves it.
    Without one, a page only a single person has is no Grundseite but looks a
    bit like all others: it must not take the place of a missing page, so a
    match needs the similarity of two scans of the same page.
    """
    if with_template:
        return MatchThresholds(tuning.MATCH_MIN_SCORE, tuning.MATCH_CONFIDENT_SCORE, tuning.MATCH_CONFIDENT_MARGIN)
    return MatchThresholds(tuning.MATCH_SAME_PAGE_SCORE, tuning.MATCH_SAME_PAGE_SCORE, tuning.MATCH_CONFIDENT_MARGIN)


def _template_references(template: Path) -> list[Reference]:
    """Every Grundseite of the template (`template_alignment.template_pages`: white pages are none) as a straight reference."""
    return [Reference(page.raster, page.landscape) for page in template_pages(template)]


def _fix_upside_down_slots(pages: Sequence[ScannedPage], slot_of: dict[tuple[str, int], int], references: list[Reference]) -> None:
    """Without template: a Grundseite whose matched pages mostly needed 180° was itself upside down - turn them all.

    With a single scan, or as many scans one way as the other, there is no
    majority; then the writing decides (`turn_by_writing`). A fixed page lies as it
    should, and the others were already turned to match it.
    """
    for slot, reference in enumerate(references):
        members = [page for page in pages if slot_of.get((page.pdf, page.page)) == slot]
        if any(page.fixed for page in members):
            continue
        turned = sum(abs(normalize_rotation(page.quarter - quarter_candidates(page, reference.landscape)[0])) > 90 for page in members)
        undecided = len(members) == 1 or turned * 2 == len(members)
        if undecided and turn_by_writing(members):
            references[slot] = reference.turned()
        elif not undecided and turned * 2 > len(members):
            references[slot] = reference.turned()
            for page in members:
                flip(page)


def _turn_loose_pages(pages: Sequence[ScannedPage], slot_of: Mapping[PageId, int]) -> Generator[float, None, None]:
    """Turn the pages that show no Grundseite and are written upside down; yields the share done after every page.

    No print tells their direction (it does on a "doppelt?" page, which is in ``slot_of`` too),
    so whatever `match_page` tried is dropped first.
    """
    loose = _loose_pages(pages, slot_of)
    for done, page in enumerate(loose, start=1):
        page.quarter = 0.0
        turn_by_writing([page])
        page.drop_views(keep_chosen=False)
        yield done / len(loose)


def _loose_pages(pages: Sequence[ScannedPage], slot_of: Mapping[PageId, int]) -> list[ScannedPage]:
    """Written pages that show no Grundseite and may be turned."""
    return [page for page in pages if not page.blank and not page.fixed and (page.pdf, page.page) not in slot_of]


def _edit(page: ScannedPage, rotation: float, offset: tuple[float, float] = (0.0, 0.0), scale: float = 1.0) -> PageEdit:
    """The `PageEdit` for a page; corrections below `MIN_ROTATION_DEG`/`MIN_SHIFT_MM` are dropped (`fit_scale` drops small scales)."""
    rotation = normalize_rotation(rotation)
    if abs(rotation) < tuning.MIN_ROTATION_DEG:
        rotation = 0.0
    x, y = offset
    if (x * x + y * y) ** 0.5 < tuning.MIN_SHIFT_MM * _MM:
        x = y = 0.0
    return PageEdit(rotation_deg=round(rotation, 2), offset_x_pt=round(x, 2), offset_y_pt=round(y, 2), scale=scale)


def _read_pages(sources: Sequence[ScanSource], only_new: bool) -> Generator[float, None, dict[str, list[ScannedPage]]]:
    """Step 1: rasterize and measure every page; yields the share done after every page."""
    documents = {source.pdf: open_pdf(source.path) for source in sources}
    try:
        total = sum(document.page_count for document in documents.values())
        pages: dict[str, list[ScannedPage]] = {pdf: [] for pdf in documents}
        done = 0
        for source in sources:
            for number in range(1, documents[source.pdf].page_count + 1):
                page = read_page(documents[source.pdf], source.pdf, number)
                page.new, page.marked = number in source.new_pages, number in source.marked_pages
                page.fixed = only_new and not page.new
                page.skew = 0.0 if page.fixed else page.skew
                pages[source.pdf].append(page)
                done += 1
                yield done / total
        return pages
    finally:
        for document in documents.values():
            close_quietly(document)


def _match_pages(pages: Sequence[ScannedPage], references: Sequence[Reference], with_template: bool) -> Generator[float, None, None]:
    """Step 3: compare every page with every Grundseite, with a template also look for its print; yields the share done."""
    patterns = [print_pattern(reference) for reference in references] if with_template else []
    for done, page in enumerate(pages, start=1):
        if not page.blank and references:
            match_page(page, references)
            if patterns:
                confirm_print(page, patterns)
            page.drop_views(keep_chosen=True)
            page.drop_signatures()
        yield done / len(pages)


def run_auto_adjust(
    sources: Sequence[ScanSource], *, template: Path | None = None, only_new: bool = False
) -> Generator[Progress, None, AutoResult]:
    """Analyse the PDFs of ``sources`` and return suggestions; yields progress per page.

    ``only_new``: the old pages (`ScanSource.new_pages`) are compared, but stay
    as they are - no turn, shift or deletion, their order kept.
    """
    with_template = template is not None
    meter = WorkMeter()
    pages_known = sum(len(source.order) for source in sources) or len(sources)
    guess = Effort(
        pages=pages_known, new=sum(len(source.new_pages) for source in sources), with_template=with_template, only_new=only_new,
        slots=max((max(len(source.new_pages), len(source.order) - len(source.new_pages)) for source in sources), default=1) or 1,
    )
    meter.begin("Seiten lesen", guess.pages * READ, guess.discover + guess.match + guess.copies + guess.place + guess.finish)
    pages = yield from meter.follow(_read_pages(sources, only_new))
    every_page = [page for scanned in pages.values() for page in scanned]
    guess = replace(guess, pages=len(every_page))
    if with_template:
        references = _template_references(template)
    else:
        meter.begin("Grundseiten suchen", guess.discover, guess.match + guess.copies + guess.place + guess.finish)
        references = yield from meter.follow(discover_references(pages))
    guess = replace(guess, slots=len(references))
    meter.begin("Grundseiten erkennen", guess.match, guess.copies + guess.place + guess.finish)
    yield from meter.follow(_match_pages(every_page, references, with_template))

    scans, order_votes = _assign(sources, pages, _thresholds(with_template))
    slot_order = consensus_slot_order(order_votes, len(references), template_order=with_template)
    if only_new:
        for source in sources:
            _keep_bound_pages(source, pages[source.pdf], scans[source.pdf][0], slot_order)
    assignments = {pdf: assign_scans(both) for pdf, both in scans.items()}
    shown = {(pdf, page): slot for pdf, assignment in assignments.items() for page, slot in assignment.shown_slots().items()}
    if not with_template:
        _fix_upside_down_slots(every_page, shown, references)
    pairs = {pdf: copy_pairs(scanned, assignments[pdf]) for pdf, scanned in pages.items()}
    copy_cost = sum(pair_cost(pair, assignments[pdf]) for pdf, found in pairs.items() for pair in found)
    slot_of = _slots(assignments)
    place_cost = placement_cost(every_page, slot_of, references, with_template=with_template)
    meter.begin("Handschrift prüfen", len(_loose_pages(every_page, shown)) * DIRECTION, copy_cost + place_cost + guess.finish)
    yield from meter.follow(_turn_loose_pages(every_page, shown))
    meter.begin("Dopplungen prüfen", copy_cost, place_cost + guess.finish)
    yield from meter.follow(_drop_second_copies(pairs, assignments, copy_cost))
    slot_of = _slots(assignments)
    number_of = {slot: place for place, slot in enumerate(slot_order, start=1)}
    result = AutoResult(slot_count=len(references), used_template=with_template, only_new=only_new)
    if only_new:
        result.fixed_count = sum(page.fixed for page in every_page)
        result.placed_count = sum(page.new and (page.pdf, page.page) in slot_of for page in every_page)
    if not with_template:
        result.unsure_neighbours = [(number_of[first], number_of[second]) for first, second in unsure_neighbours(order_votes, slot_order)]
    meter.begin("Ausrichten", place_cost, guess.finish)
    placements = yield from meter.follow(place_pages(every_page, slot_of, references, with_template=with_template))
    result.scales = [scale for scale, _offset in placements.values() if scale != 1.0]
    meter.begin("Ränder prüfen", guess.finish, 0)
    for done, source in enumerate(sources, start=1):
        scanned = pages[source.pdf]
        findings = [
            PageFinding(p.page, p.blank, (p.pdf, p.page) not in slot_of and empty_grid(p), p.scores, turned_by_writing=p.turned_by_writing)
            for p in scanned
        ]
        if only_new:
            order = source.order or tuple(p.page for p in scanned)
            plan = insert_new_pages(order, source.new_pages, findings, assignments[source.pdf], slot_order)
        else:
            plan = plan_page_order(findings, assignments[source.pdf], slot_order)
        result.plans[source.pdf] = _auto_plan(scanned, plan, placements, number_of)
        yield meter.at(done / len(sources))
    return result


def _slots(assignments: Mapping[str, SlotAssignment]) -> dict[PageId, int]:
    """Which Grundseite every page of every person is."""
    return {(pdf, page): slot for pdf, assignment in assignments.items() for page, slot in assignment.slot_of.items()}


def _drop_second_copies(
    pairs: Mapping[str, Sequence[Pair]], assignments: Mapping[str, SlotAssignment], total_cost: float
) -> Generator[float, None, None]:
    """Find the certain second copies among the ``pairs`` of every person and enter them (`find_copies`, `drop_copies`); yields the share done."""
    done = 0.0
    for pdf, found in pairs.items():
        search = find_copies(found)
        while True:
            try:
                compared = next(search)
            except StopIteration as stop:
                drop_copies(assignments[pdf], stop.value)
                break
            done += pair_cost(compared, assignments[pdf])
            yield done / total_cost


def _assign(
    sources: Sequence[ScanSource], pages: Mapping[str, Sequence[ScannedPage]], limits: MatchThresholds
) -> tuple[dict[str, list[SlotAssignment]], list[dict[int, int]]]:
    """Grundseite of every page, per person and scan (old, new), and what each scan says about their order."""
    scans = {
        source.pdf: [
            assign_slots([PageFinding(p.page, p.blank, False, p.scores, p.printed) for p in pages[source.pdf] if p.new == new], limits)
            for new in (False, True)
        ]
        for source in sources
    }
    return scans, [dict(scan.slot_of) for both in scans.values() for scan in both if scan.slot_of]


def _keep_bound_pages(source: ScanSource, pages: Sequence[ScannedPage], old_scan: SlotAssignment, slot_order: Sequence[int]) -> None:
    """Old pages that were corrected as an exam page stay one (`assume_bound_pages`); ``ScannedPage.assumed`` tells the later steps."""
    order = [page for page in source.order if page not in source.new_pages]
    assume_bound_pages(old_scan, order, source.bound_pages, slot_order)
    for page in pages:
        page.assumed = page.page in old_scan.assumed


def _auto_plan(
    scanned: list[ScannedPage], plan: StudentPagePlan, placements: Mapping[PageId, Placement],
    number_of: Mapping[int, int],
) -> AutoPagePlan:
    """Domain plan + measured angles/scales/offsets -> edits in the Scan-Werkstatt page model.

    Matched pages: deskew + quarter turn + scale + offset. Pages without Grundseite:
    deskew, and 180° if the writing is upside down (never 90°: a landscape
    Zusatzblatt may be meant that way). White pages:
    deleted, otherwise untouched. Fixed pages: untouched. Slots become Grundseiten numbers (``number_of``).

    No edit may cut off writing or print (`ink_guard.keep_ink`). A page held back for that
    does not lie where it was measured to belong, so it gets the hint "Rand prüfen".
    """
    edits, notes = {}, dict(plan.notes)
    for page in scanned:
        key = (page.pdf, page.page)
        if page.fixed:
            continue
        if page.page in plan.deleted:
            edit = PageEdit(deleted=True)
        elif page.page in plan.slot_of:
            scale, offset = placements.get(key, (1.0, (0.0, 0.0)))
            edit = _edit(page, page.skew + page.quarter, offset, scale)
        else:
            edit = _edit(page, page.skew + page.quarter)
        kept = keep_ink(page, edit)
        if kept is not edit:
            edit, notes[page.page] = kept, join_notes(notes.get(page.page, ""), NOTE_EDGE)
        if edit != PageEdit():
            edits[page.page] = edit
    return AutoPagePlan(
        order=plan.order,
        edits=edits,
        slot_of={page: number_of[slot] for page, slot in plan.slot_of.items()},
        notes=notes,
        copy_of=plan.copy_of,
    )
