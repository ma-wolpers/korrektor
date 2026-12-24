"""Auto-Korrektur of the Scan-Werkstatt: suggest order, rotation, shift and deletion for every page.

`run_autocorrect` is a generator so the GUI can run it in small steps in
the Tk loop (PyMuPDF must stay on the UI thread): every ``next()`` does
about one page of work and yields a `Progress`; the `AutoResult` comes as
the generator's return value. Nothing is written - the result only fills
the Scan-Werkstatt's pending edits, which the teacher checks and applies.

Steps (page rules in `core/domain/scan_page_order.py`, page work in
`scan_pages.py`):

1. read: rasterize, white page?, deskew angle;
2. Grundseiten: template pages, or the pages of the reference person (the
   first with the most common number of non-white pages), deskewed;
3. match: per page the quarter turn and the similarity to each Grundseite;
   without template a Grundseite whose pages are mostly upside down was
   itself upside down - all of them turn by 180°;
4. order per person (domain rules);
5. align: per Grundseite onto the template page, or - without template -
   onto the median of all its pages (handwriting drops out), in points.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Generator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from korrektor.core.domain.page_geometry import normalize_rotation
from korrektor.core.domain.scan_page_order import (
    MatchThresholds,
    PageFinding,
    StudentPagePlan,
    assign_slots,
    consensus_slot_order,
    expected_slots,
    plan_page_order,
)
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_raster import rasterize_page
from korrektor.infrastructure.imaging.scan_pages import (
    SCALE,
    Reference,
    ScannedPage,
    empty_grid,
    flip,
    match_page,
    median_reference,
    oriented_raster,
    quarter_candidates,
    read_page,
    shift_to,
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

    ``slot_of`` and ``missing_slots`` use *Grundseiten numbers*: 1-based places
    in the final order (with template = its page numbers), what the page
    list shows as "GS k".
    """

    order: list[int]
    edits: dict[int, PageEdit]
    slot_of: dict[int, int]
    notes: dict[int, str]
    missing_slots: list[int]


@dataclass
class AutoResult:
    """Suggestions for all analysed PDFs; ``slot_count`` Grundseiten, from the template or from the reference person."""

    plans: dict[str, AutoPagePlan] = field(default_factory=dict)
    slot_count: int = 0
    used_template: bool = False


def _thresholds() -> MatchThresholds:
    return MatchThresholds(tuning.MATCH_MIN_SCORE, tuning.MATCH_CONFIDENT_SCORE, tuning.MATCH_CONFIDENT_MARGIN)


def _template_references(template: Path) -> list[Reference]:
    """Every template page as a straight Grundseite."""
    document = open_pdf(template)
    try:
        references = []
        for number in range(1, document.page_count + 1):
            rect = document.load_page(number - 1).rect
            references.append(Reference(rasterize_page(document, number, SCALE), rect.width > rect.height))
        return references
    finally:
        close_quietly(document)


def _reference_person(pages: dict[str, list[ScannedPage]]) -> list[ScannedPage]:
    """Content pages of the first person with the most common count of non-white pages.

    Unwritten grid sheets of that person are left out - they must not
    become Grundseiten (checked for this one person only; checking everyone
    would stall the UI for seconds). GRENZE: a *written* Zusatzblatt of the
    reference person does become a Grundseite; nobody else matches it, so it
    is never reported as missing (`expected_slots`).
    """
    counts = {pdf: sum(not page.blank for page in scanned) for pdf, scanned in pages.items()}
    common = Counter(count for count in counts.values() if count).most_common(1)
    if not common:
        return []
    pdf = next(pdf for pdf, count in counts.items() if count == common[0][0])
    return [page for page in pages[pdf] if not page.blank and not empty_grid(page)]


def _person_references(reference_pages: list[ScannedPage]) -> list[Reference]:
    """The reference person's pages, deskewed and in portrait (their own upside-down pages are fixed in step 3)."""
    portrait = sum(not page.landscape for page in reference_pages) * 2 >= len(reference_pages)
    references = []
    for page in reference_pages:
        page.quarter = quarter_candidates(page, not portrait)[0]
        references.append(Reference(oriented_raster(page, page.quarter), not portrait))
    return references


def _fix_upside_down_slots(pages: Sequence[ScannedPage], slot_of: dict[tuple[str, int], int], references: list[Reference]) -> None:
    """Without template: a Grundseite whose matched pages mostly needed 180° was itself upside down - turn them all."""
    for slot, reference in enumerate(references):
        members = [page for page in pages if slot_of.get((page.pdf, page.page)) == slot]
        turned = sum(abs(normalize_rotation(page.quarter - quarter_candidates(page, reference.landscape)[0])) > 90 for page in members)
        if members and turned * 2 > len(members):
            for page in members:
                flip(page)


def _edit(page: ScannedPage, rotation: float, offset: tuple[float, float] = (0.0, 0.0), *, deleted: bool = False) -> PageEdit:
    """The `PageEdit` for a page; corrections below `MIN_ROTATION_DEG`/`MIN_SHIFT_MM` are dropped (page stays a 1:1 copy)."""
    rotation = normalize_rotation(rotation)
    if abs(rotation) < tuning.MIN_ROTATION_DEG:
        rotation = 0.0
    x, y = offset
    if (x * x + y * y) ** 0.5 < tuning.MIN_SHIFT_MM * _MM:
        x = y = 0.0
    return PageEdit(rotation_deg=round(rotation, 2), deleted=deleted, offset_x_pt=round(x, 2), offset_y_pt=round(y, 2))


def run_autocorrect(sources: Sequence[tuple[str, Path]], *, template: Path | None = None) -> Generator[Progress, None, AutoResult]:
    """Analyse the PDFs ``sources`` (``(name, path)`` per person) and return suggestions; yields progress per page."""
    documents = {pdf: open_pdf(path) for pdf, path in sources}
    try:
        total = sum(document.page_count for document in documents.values())
        pages: dict[str, list[ScannedPage]] = {}
        done = 0
        for pdf, document in documents.items():
            pages[pdf] = []
            for number in range(1, document.page_count + 1):
                pages[pdf].append(read_page(document, pdf, number))
                done += 1
                yield Progress(done, total * 3, "Seiten lesen")
    finally:
        for document in documents.values():
            close_quietly(document)

    references = _template_references(template) if template is not None else _person_references(_reference_person(pages))
    result = AutoResult(slot_count=len(references), used_template=template is not None)
    every_page = [page for scanned in pages.values() for page in scanned]
    for page in every_page:
        if not page.blank and references:
            match_page(page, references)
            page.drop_views(keep_chosen=True)
        done += 1
        yield Progress(done, total * 3, "Grundseiten erkennen")

    assignments = {pdf: assign_slots([PageFinding(p.page, p.blank, False, p.scores) for p in scanned], _thresholds()) for pdf, scanned in pages.items()}
    slot_of = {(pdf, page): slot for pdf, assignment in assignments.items() for page, slot in assignment.slot_of.items()}
    if template is None:
        _fix_upside_down_slots(every_page, slot_of, references)
    maps = [assignment.slot_of for assignment in assignments.values()]
    slot_order = consensus_slot_order(maps, len(references), template_order=template is not None)
    expected = expected_slots(maps, len(references))
    offsets = yield from _align(every_page, slot_of, references, template is None, done, total)
    for pdf, scanned in pages.items():
        findings = [PageFinding(p.page, p.blank, (pdf, p.page) not in slot_of and empty_grid(p), p.scores) for p in scanned]
        plan = plan_page_order(findings, assignments[pdf], slot_order, expected_slots=expected)
        result.plans[pdf] = _auto_plan(scanned, plan, offsets, {slot: rank + 1 for rank, slot in enumerate(slot_order)})
    return result


def _align(
    pages: list[ScannedPage], slot_of: dict[tuple[str, int], int], references: list[Reference], median: bool, done: int, total: int
) -> Generator[Progress, None, dict[tuple[str, int], tuple[float, float]]]:
    """Offsets (points) of every matched page onto its Grundseite; without template against the median page.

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
                yield Progress(min(done, total * 3), total * 3, "Ausrichten")
            target = median_reference(members, first, target.shape)
        for page in members:
            offsets[(page.pdf, page.page)] = shift_to(target, page)
            page.drop_views(keep_chosen=False)
            done += 1
            yield Progress(min(done, total * 3), total * 3, "Ausrichten")
    return offsets


def _auto_plan(
    scanned: list[ScannedPage], plan: StudentPagePlan, offsets: dict[tuple[str, int], tuple[float, float]], number_of: dict[int, int]
) -> AutoPagePlan:
    """Domain plan + measured angles/offsets -> edits in the Scan-Werkstatt page model.

    Matched pages: deskew + quarter turn + offset. Pages without Grundseite:
    only deskew (a landscape Zusatzblatt may be meant that way). White pages:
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
            edit = _edit(page, page.skew)
        if edit != PageEdit():
            edits[page.page] = edit
    return AutoPagePlan(
        order=plan.order,
        edits=edits,
        slot_of={page: number_of[slot] for page, slot in plan.slot_of.items()},
        notes=plan.notes,
        missing_slots=[number_of[slot] for slot in plan.missing_slots],
    )
