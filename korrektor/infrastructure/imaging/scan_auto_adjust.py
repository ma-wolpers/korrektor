"""Auto-Justierung of the Scan-Werkstatt: suggest order, rotation, shift and deletion for every page.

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
5. align: per Grundseite onto the template page, or - without template -
   onto the median of all its pages (handwriting drops out), in points.
"""

from __future__ import annotations

from collections.abc import Generator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from korrektor.core.domain.page_geometry import normalize_rotation
from korrektor.core.domain.scan_page_order import (
    MatchThresholds,
    MissingPage,
    PageFinding,
    PageKey,
    StudentPagePlan,
    assign_slots,
    consensus_slot_order,
    plan_page_order,
    unsure_neighbours,
)
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.grundseiten_discovery import discover_references
from korrektor.infrastructure.imaging.page_content import is_blank
from korrektor.infrastructure.imaging.page_raster import rasterize_page
from korrektor.infrastructure.imaging.print_check import confirm_print, print_pattern
from korrektor.infrastructure.imaging.scan_pages import (
    SCALE,
    Reference,
    ScannedPage,
    common_part,
    empty_grid,
    flip,
    match_page,
    quarter_candidates,
    read_page,
    shift_to,
    turn_by_writing,
)
from korrektor.infrastructure.pdf.page_editing import PageEdit
from korrektor.infrastructure.pdf.pdf_io import open_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly

_MM = 72.0 / 25.4


@dataclass(frozen=True)
class Progress:
    """Where the run is: ``done`` of ``total`` work units, ``phase`` in words for the status line."""

    done: int
    total: int
    phase: str


@dataclass
class AutoPagePlan:
    """Suggestion for one person's PDF, in the Scan-Werkstatt page model (keys = original page numbers).

    ``order`` has a `MissingPage` for every page missing in the scan. ``slot_of``
    uses *Grundseiten numbers*: 1-based places in the final order (with
    template: its non-white pages), what the page list shows as "GS k".
    """

    order: list[PageKey]
    edits: dict[int, PageEdit]
    slot_of: dict[PageKey, int]
    notes: dict[int, str]

    @property
    def missing_slots(self) -> list[int]:
        """Numbers of the Grundseiten this person's scan lacks."""
        return [slot for page, slot in self.slot_of.items() if isinstance(page, MissingPage)]


@dataclass
class AutoResult:
    """Suggestions for all analysed PDFs.

    ``slot_count`` Grundseiten were found, in the template or in the
    submissions. ``unsure_neighbours`` are pairs of Grundseiten numbers whose
    order the submissions do not prove (never with a template).
    """

    plans: dict[str, AutoPagePlan] = field(default_factory=dict)
    slot_count: int = 0
    used_template: bool = False
    unsure_neighbours: list[tuple[int, int]] = field(default_factory=list)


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
    """Every template page as a straight Grundseite, except white ones.

    White scans are deleted, so a white template page (an empty back side)
    would be reported as missing for everyone.
    """
    document = open_pdf(template)
    try:
        references = []
        for number in range(1, document.page_count + 1):
            rect = document.load_page(number - 1).rect
            raster = rasterize_page(document, number, SCALE)
            if not is_blank(raster):
                references.append(Reference(raster, rect.width > rect.height))
        return references
    finally:
        close_quietly(document)


def _fix_upside_down_slots(pages: Sequence[ScannedPage], slot_of: dict[tuple[str, int], int], references: list[Reference]) -> None:
    """Without template: a Grundseite whose matched pages mostly needed 180° was itself upside down - turn them all.

    With a single scan, or as many scans one way as the other, there is no
    majority; then the writing decides (`turn_by_writing`).
    """
    for slot, reference in enumerate(references):
        members = [page for page in pages if slot_of.get((page.pdf, page.page)) == slot]
        turned = sum(abs(normalize_rotation(page.quarter - quarter_candidates(page, reference.landscape)[0])) > 90 for page in members)
        undecided = len(members) == 1 or turned * 2 == len(members)
        if undecided and turn_by_writing(members):
            references[slot] = reference.turned()
        elif not undecided and turned * 2 > len(members):
            references[slot] = reference.turned()
            for page in members:
                flip(page)


def _turn_loose_pages(pages: Sequence[ScannedPage], slot_of: dict[tuple[str, int], int], progress: Progress) -> Generator[Progress, None, None]:
    """Turn the pages without Grundseite that are written upside down; ``progress`` is repeated after every page.

    No print tells their direction, so whatever `match_page` tried is dropped first.
    """
    for page in pages:
        if not page.blank and (page.pdf, page.page) not in slot_of:
            page.quarter = 0.0
            turn_by_writing([page])
            page.drop_views(keep_chosen=False)
            yield progress


def _edit(page: ScannedPage, rotation: float, offset: tuple[float, float] = (0.0, 0.0), *, deleted: bool = False) -> PageEdit:
    """The `PageEdit` for a page; corrections below `MIN_ROTATION_DEG`/`MIN_SHIFT_MM` are dropped (page stays a 1:1 copy)."""
    rotation = normalize_rotation(rotation)
    if abs(rotation) < tuning.MIN_ROTATION_DEG:
        rotation = 0.0
    x, y = offset
    if (x * x + y * y) ** 0.5 < tuning.MIN_SHIFT_MM * _MM:
        x = y = 0.0
    return PageEdit(rotation_deg=round(rotation, 2), deleted=deleted, offset_x_pt=round(x, 2), offset_y_pt=round(y, 2))


def _read_pages(sources: Sequence[tuple[str, Path]], units: int) -> Generator[Progress, None, dict[str, list[ScannedPage]]]:
    """Step 1: rasterize and measure every page; ``units`` = work steps per page of the whole run (for the progress)."""
    documents = {pdf: open_pdf(path) for pdf, path in sources}
    try:
        total = sum(document.page_count for document in documents.values())
        pages: dict[str, list[ScannedPage]] = {pdf: [] for pdf in documents}
        done = 0
        for pdf, document in documents.items():
            for number in range(1, document.page_count + 1):
                pages[pdf].append(read_page(document, pdf, number))
                done += 1
                yield Progress(done, total * units, "Seiten lesen")
        return pages
    finally:
        for document in documents.values():
            close_quietly(document)


def _discover(pages: dict[str, list[ScannedPage]], done: int, whole: int) -> Generator[Progress, None, list[Reference]]:
    """Step 2 without template: `discover_references`, its page count translated to `Progress`."""
    search = discover_references(pages)
    while True:
        try:
            settled = next(search)
        except StopIteration as stop:
            return stop.value
        yield Progress(done + settled, whole, "Grundseiten suchen")


def run_auto_adjust(sources: Sequence[tuple[str, Path]], *, template: Path | None = None) -> Generator[Progress, None, AutoResult]:
    """Analyse the PDFs ``sources`` (``(name, path)`` per person) and return suggestions; yields progress per page."""
    units = 3 if template is not None else 4
    pages = yield from _read_pages(sources, units)
    every_page = [page for scanned in pages.values() for page in scanned]
    total, whole = len(every_page), len(every_page) * units
    if template is not None:
        references = _template_references(template)
    else:
        references = yield from _discover(pages, total, whole)
    patterns = [print_pattern(reference) for reference in references] if template is not None else []
    done = total * (units - 2)
    for page in every_page:
        if not page.blank and references:
            match_page(page, references)
            if patterns:
                confirm_print(page, patterns)
            page.drop_views(keep_chosen=True)
            page.drop_signatures()
        done += 1
        yield Progress(done, whole, "Grundseiten erkennen")

    limits = _thresholds(template is not None)
    assignments = {pdf: assign_slots([PageFinding(p.page, p.blank, False, p.scores, p.printed) for p in scanned], limits) for pdf, scanned in pages.items()}
    slot_of = {(pdf, page): slot for pdf, assignment in assignments.items() for page, slot in assignment.slot_of.items()}
    if template is None:
        _fix_upside_down_slots(every_page, slot_of, references)
    yield from _turn_loose_pages(every_page, slot_of, Progress(done, whole, "Handschrift prüfen"))
    maps = [assignment.slot_of for assignment in assignments.values()]
    slot_order = consensus_slot_order(maps, len(references), template_order=template is not None)
    number_of = {slot: place for place, slot in enumerate(slot_order, start=1)}
    result = AutoResult(slot_count=len(references), used_template=template is not None)
    if template is None:
        result.unsure_neighbours = [(number_of[first], number_of[second]) for first, second in unsure_neighbours(maps, slot_order)]
    offsets = yield from _align(every_page, slot_of, references, template is None, done, whole)
    for pdf, scanned in pages.items():
        findings = [PageFinding(p.page, p.blank, (pdf, p.page) not in slot_of and empty_grid(p), p.scores, turned_by_writing=p.turned_by_writing) for p in scanned]
        result.plans[pdf] = _auto_plan(scanned, plan_page_order(findings, assignments[pdf], slot_order), offsets, number_of)
    return result


def _align(
    pages: list[ScannedPage], slot_of: dict[tuple[str, int], int], references: list[Reference], median: bool, done: int, whole: int
) -> Generator[Progress, None, dict[tuple[str, int], tuple[float, float]]]:
    """Offsets (points) of every matched page onto its Grundseite; without template against what all its pages have in common.

    Yields after every page of both passes (the median pass included), so no
    single step blocks the UI for long.
    """
    offsets: dict[tuple[str, int], tuple[float, float]] = {}
    for slot, reference in enumerate(references):
        members = [page for page in pages if slot_of.get((page.pdf, page.page)) == slot]
        target = reference.raster
        if median and len(members) > 2:
            first = []
            for page in members:
                first.append(shift_to(target, page))
                yield Progress(min(done, whole), whole, "Ausrichten")
            target = common_part(members, first, target.shape)
        for page in members:
            offsets[(page.pdf, page.page)] = shift_to(target, page)
            page.drop_views(keep_chosen=False)
            done += 1
            yield Progress(min(done, whole), whole, "Ausrichten")
    return offsets


def _auto_plan(
    scanned: list[ScannedPage], plan: StudentPagePlan, offsets: dict[tuple[str, int], tuple[float, float]], number_of: dict[int, int]
) -> AutoPagePlan:
    """Domain plan + measured angles/offsets -> edits in the Scan-Werkstatt page model.

    Matched pages: deskew + quarter turn + offset. Pages without Grundseite:
    deskew, and 180° if the writing is upside down (never 90°: a landscape
    Zusatzblatt may be meant that way). White pages:
    deleted, otherwise untouched. Slots become Grundseiten numbers (``number_of``).
    """
    edits = {}
    for page in scanned:
        key = (page.pdf, page.page)
        if page.page in plan.deleted:
            edit = PageEdit(deleted=True)
        elif page.page in plan.slot_of:
            edit = _edit(page, page.skew + page.quarter, offsets.get(key, (0.0, 0.0)))
        else:
            edit = _edit(page, page.skew + page.quarter)
        if edit != PageEdit():
            edits[page.page] = edit
    return AutoPagePlan(
        order=plan.order,
        edits=edits,
        slot_of={page: number_of[slot] for page, slot in plan.slot_of.items()},
        notes=plan.notes,
    )
