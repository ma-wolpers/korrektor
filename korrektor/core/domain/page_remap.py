"""Re-map page-bound exam data after Scan-Werkstatt edits (pure, on a copy of the exam).

All page numbers here are *places* in the exam (`StudentExam`), before and
after; the caller translates the PDF's own page numbers.

A page can also go to another person (``PdfPagePlan.handed_over``): the scan was split wrongly.
Everything that lies on the page goes along: marks, its Einzelseiten-Bereiche, "ohne
Bewertung". What belongs to person and task stays: points, "Fertig", ticks
(the confirmation names them, `RemapResult.moved_pages`).

Inventory (binding, see the Scan-Werkstatt plan): per edited student PDF

- ``pdf_annotations``: page renumbered; position mapped with the same
  `PageTransform` as the page content; the mark's own rotation (counter-
  clockwise degrees, like Tk/PDF) loses 90° per clockwise quarter turn of
  the page; on a deleted page the mark is dropped (reported). If the page now
  lies where other Bereiche are, the mark goes to the Bereich around it there
  (`_refit_marks`); without one it is dropped (reported).
- Einzelseiten-Bereiche (``regions`` with ``student_pdf``): page renumbered;
  box = hull of its four corners mapped with the page's `PageTransform`
  (clipped to the page); dropped on a deleted page (reported). Tasks that
  then have no region left are removed (reported); marks/"Fertig" entries
  are cleaned up by `task_regions.cleanup_after_region_change` (reported).
- ``unscored_pages``: renumbered; dropped on a deleted page (reported).
- ``StudentExam.pdf_page_count`` and ``missing_pages``: as planned; the exam's
  Standardseiten follow from them.
- ``StudentExam.added_pages``: renumbered; a deleted page is no longer in it, and a
  page from a backup never was. A page from another person counts as added there.

Shared by all persons: a Superseiten-Bereich and the name field follow their
page if it goes to the same new place for **everyone** who has it (moving
Grundseite 3 before 2). If only some persons' pages move - a gap was entered,
a wrong order put right - they stay; that is what brings those pages under
the right Bereich. Their boxes are never turned.

Not page-bound per student and unchanged: comments, scores, categories, the
grading snapshot. So points already entered stay with their *task* even if
another page now lies under it (the confirmation says so, see
`RemapResult.moved_pages`).

`remap_exam` raises `ValueError` (naming region, page and person) if the edits
would leave a Superseiten-Bereich on a page that is no place of some person
or that nobody has any more (rule A4), or delete its page for everyone.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from korrektor.core.domain.mark_bounds import point_in_box
from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionAssignment, RegionBox, StudentExam
from korrektor.core.domain.page_geometry import PageTransform, quarter_turns
from korrektor.core.domain.submission_roster import standard_page_count_for
from korrektor.core.domain.task_regions import (
    cleanup_after_region_change,
    prune_orphan_tasks,
    region_label,
    superseiten_page_violations,
    superseiten_regions,
)


@dataclass(frozen=True)
class PdfPagePlan:
    """Edits of one student PDF, in places of the exam.

    ``mapping``: old -> new place of every page of the scan (``None`` =
    deleted); ``transforms`` per old place; ``new_page_count``: real pages
    afterwards; ``missing_pages``: places without a page afterwards;
    ``added_places``: places that get a page from a backup or from another person;
    ``handed_over``: old places whose page goes to another person, as
    ``(their PDF, the place there)``. Their ``transforms`` are those of the page at its new place.
    """

    mapping: dict[int, int | None]
    transforms: dict[int, PageTransform]
    new_page_count: int
    missing_pages: tuple[int, ...] = ()
    added_places: frozenset[int] = frozenset()
    handed_over: Mapping[int, tuple[str, int]] = field(default_factory=dict)

    def destination(self, pdf: str, place: int) -> tuple[str, int] | None:
        """``(PDF, new place)`` of the page at ``place`` of ``pdf``, whose plan this is; ``None`` if it is deleted."""
        if place in self.handed_over:
            return self.handed_over[place]
        new = self.mapping.get(place)
        return None if new is None else (pdf, new)

    def is_replaced(self, place: int) -> bool:
        """True if the page there goes and a page from a backup takes its place."""
        return self.mapping.get(place) is None and place in self.added_places

    def shared_target(self, place: int) -> int | None:
        """Where shared Bereiche of ``place`` belong for this person: with the page (also at another person), or still there if it is replaced."""
        if place in self.handed_over:
            return self.handed_over[place][1]
        return place if self.is_replaced(place) else self.mapping.get(place)

    def reason_gone(self, place: int) -> str:
        """Why something on that page is lost, for the user."""
        return "ersetzt" if self.is_replaced(place) else "gelöscht"


@dataclass(frozen=True)
class MovedPage:
    """A page that lay under the Bereich of ``task_codes`` at ``place``, where another page lies now, or none.

    ``now``: its place afterwards, ``None`` if it was replaced. ``to``: name of the person it went to.
    """

    place: int
    now: int | None
    task_codes: tuple[str, ...]
    to: str = ""

    def text(self) -> str:
        """For the user: which page goes where, and whose points depended on it."""
        goes = f"geht an {self.to}" if self.to else "wird ersetzt" if self.now is None else f"wird Seite {self.now}"
        return f"Seite {self.place} {goes} (Aufgabe {', '.join(self.task_codes)})"


@dataclass(frozen=True)
class RemapResult:
    """The re-mapped exam copy and what the user should know before confirming.

    Attributes:
        exam: The re-mapped copy.
        dropped: German description of everything that is lost.
        followed: German description of shared Bereiche that moved with their page.
        handed_over: German description of every page that went to another person.
        moved_pages: Per ``student_id`` the pages that no longer lie under the Superseiten-Bereich they lay under.
    """

    exam: ExamProject
    dropped: tuple[str, ...]
    followed: tuple[str, ...] = ()
    handed_over: tuple[str, ...] = ()
    moved_pages: Mapping[str, tuple[MovedPage, ...]] = field(default_factory=dict)


def remap_exam(exam: ExamProject, plans: Mapping[str, PdfPagePlan]) -> RemapResult:
    """Return a copy of ``exam`` with all page-bound data of the PDFs in ``plans`` re-mapped."""
    result = ExamProject.from_dict(exam.to_dict())
    names = {student.pdf_filename: student.display_name for student in result.students}
    dropped: list[str] = []

    annotations = []
    for annotation in result.pdf_annotations:
        plan = plans.get(annotation.student_pdf)
        if plan is None:
            annotations.append(annotation)
            continue
        destination = plan.destination(annotation.student_pdf, annotation.page_number)
        if destination is None:
            dropped.append(f"{names.get(annotation.student_pdf, annotation.student_pdf)}: Symbol „{annotation.content}“ auf Seite {annotation.page_number} ({plan.reason_gone(annotation.page_number)})")
            continue
        transform = plan.transforms[annotation.page_number]
        x, y = transform.map_point(annotation.x, annotation.y)
        rotation = (annotation.rotation_deg - 90.0 * quarter_turns(transform.rotation_deg)) % 360.0
        pdf, new_page = destination
        detached = annotation.position_detached or (pdf != annotation.student_pdf and bool(annotation.sync_group_id))
        annotations.append(replace(annotation, student_pdf=pdf, page_number=new_page, x=x, y=y, rotation_deg=rotation, position_detached=detached))
    result.pdf_annotations = annotations

    followed, moved_pages = _move_shared(exam, result, plans, dropped)
    result.regions = [region for region in (_moved_single_region(region, plans, names, dropped) for region in result.regions) if region is not None]
    for code in prune_orphan_tasks(result):
        dropped.append(f"Aufgabe {code} (hatte nur Bereiche auf Seiten, die entfallen)")
    result.pdf_annotations = _refit_marks(result, set(plans), names, dropped)
    dropped.extend(cleanup_after_region_change(result))

    unscored = []
    for page in result.unscored_pages:
        plan = plans.get(page.student_pdf)
        if plan is None:
            unscored.append(page)
            continue
        destination = plan.destination(page.student_pdf, page.page_number)
        if destination is None:
            dropped.append(f"{names.get(page.student_pdf, page.student_pdf)}: „ohne Bewertung“ auf Seite {page.page_number} ({plan.reason_gone(page.page_number)})")
            continue
        unscored.append(replace(page, student_pdf=destination[0], page_number=destination[1]))
    result.unscored_pages = unscored

    for student in result.students:
        if plan := plans.get(student.pdf_filename):
            student.pdf_page_count, student.missing_pages = plan.new_page_count, tuple(sorted(plan.missing_pages))
            received = {place for other in plans.values() for pdf, place in other.handed_over.values() if pdf == student.pdf_filename}
            student.added_pages = tuple(sorted(received | {new for old in student.added_pages if (new := plan.mapping.get(old)) is not None}))
    result.standard_page_count = standard_page_count_for(result.students)
    before = set(superseiten_page_violations(exam))
    introduced = [problem for problem in superseiten_page_violations(result) if problem not in before]
    if introduced:
        raise ValueError(
            "Danach lägen Superseiten-Bereiche auf Seiten, die es nicht bei allen Personen gibt:\n"
            + "\n".join(f"• {problem}" for problem in introduced)
            + "\nBitte fehlende Seiten als „Fehlende Seite“ eintragen, diese Seiten nicht löschen oder den Bereich im Zuschnitt vorher verschieben."
        )
    handed_over = tuple(
        f"{names[pdf]}: Seite {place} → {names[to]}, Seite {new}" for pdf, plan in plans.items() for place, (to, new) in sorted(plan.handed_over.items())
    )
    return RemapResult(exam=result, dropped=tuple(dropped), followed=followed, handed_over=handed_over, moved_pages=moved_pages)


def shared_page_moves(exam: ExamProject, plans: Mapping[str, PdfPagePlan]) -> dict[int, int | None]:
    """``{old place: new place}`` of pages that move identically for everyone who has them (``None`` = deleted for all).

    Pages that stay, or go to different places, are not contained.
    """
    targets: dict[int, set[int | None]] = {}
    for student in exam.students:
        plan = plans.get(student.pdf_filename)
        for page in student.pages():
            targets.setdefault(page, set()).add(page if plan is None else plan.shared_target(page))
    return {page: next(iter(new)) for page, new in targets.items() if len(new) == 1 and new != {page}}


def _move_shared(
    exam: ExamProject, result: ExamProject, plans: Mapping[str, PdfPagePlan], dropped: list[str]
) -> tuple[tuple[str, ...], dict[str, tuple[MovedPage, ...]]]:
    """Let Superseiten-Bereiche and the name field of ``result`` follow their page (`shared_page_moves`).

    Returns ``(followed, moved_pages)`` as in `RemapResult`.
    """
    moves = shared_page_moves(exam, plans)
    followed = []
    for region in superseiten_regions(result):
        if region.page_number not in moves:
            continue
        new_page = moves[region.page_number]
        if new_page is None:
            raise ValueError(
                f"Seite {region.page_number} würde bei allen gelöscht, dort liegt aber der Superseiten-Bereich {region_label(region)}.\n"
                "Bitte den Bereich zuerst im Zuschnitt löschen oder die Seite behalten."
            )
        followed.append(f"Bereich {region_label(region)}: Seite {region.page_number} → Seite {new_page}")
        region.page_number = new_page
    if result.name_region is not None and result.name_region_page in moves:
        new_page = moves[result.name_region_page]
        if new_page is None:
            dropped.append(f"Namensfeld auf Seite {result.name_region_page} (bei allen gelöscht)")
            result.name_region, result.name_region_page = None, 1
        else:
            followed.append(f"Namensfeld: Seite {result.name_region_page} → Seite {new_page}")
            result.name_region_page = new_page
    return tuple(followed), {
        student.student_id: moved
        for student in exam.students
        if (plan := plans.get(student.pdf_filename)) and (moved := _moved_pages(exam, student, plan, moves))
    }


def _moved_pages(exam: ExamProject, student: StudentExam, plan: PdfPagePlan, moves: Mapping[int, int | None]) -> tuple[MovedPage, ...]:
    """Pages of ``student`` that lay under a Superseiten-Bereich and are replaced there by another page, or leave it;
    and pages with any Bereich that go to another person.

    Only these can make points wrong that were entered already. A page that fills a gap
    does not count: nothing lay under that Bereich before, so nobody corrected there. Nor does
    a page that is deleted without another one in its place.
    """
    codes: dict[int, list[str]] = {}
    for region in superseiten_regions(exam):
        if student.has_page(region.page_number):
            codes.setdefault(region.page_number, []).extend(region.task_codes)
    for region in exam.regions:
        if region.student_pdf == student.pdf_filename and region.page_number in plan.handed_over:
            codes.setdefault(region.page_number, []).extend(region.task_codes)
    names = {item.pdf_filename: item.display_name for item in exam.students}
    taken = {new for new in plan.mapping.values() if new is not None} | plan.added_places
    result = []
    for place, task_codes in sorted(codes.items()):
        now, there = plan.mapping.get(place), moves.get(place, place)
        if place in plan.handed_over:
            result.append(MovedPage(place, None, tuple(dict.fromkeys(task_codes)), to=names[plan.handed_over[place][0]]))
        elif now != there and (now is not None or there in taken):
            result.append(MovedPage(place, now, tuple(dict.fromkeys(task_codes))))
    return tuple(result)


def _moved_single_region(
    region: RegionAssignment, plans: Mapping[str, PdfPagePlan], names: Mapping[str, str], dropped: list[str]
) -> RegionAssignment | None:
    """An Einzelseiten-Bereich on its page's new place, also at another person, ``None`` (reported) if that page is deleted; others unchanged."""
    plan = plans.get(region.student_pdf) if region.student_pdf else None
    if plan is None:
        return region
    destination = plan.destination(region.student_pdf, region.page_number)
    if destination is None:
        dropped.append(f"{names.get(region.student_pdf, region.student_pdf)}: Einzelseiten-Bereich {region_label(region)} auf Seite {region.page_number} ({plan.reason_gone(region.page_number)})")
        return None
    return replace(region, student_pdf=destination[0], page_number=destination[1], box=_transformed_box(plan.transforms[region.page_number], region.box))


def _refit_marks(exam: ExamProject, pdfs: set[str], names: Mapping[str, str], dropped: list[str]) -> list[PdfAnnotation]:
    """Marks of ``exam`` after pages moved: a mark whose Bereich lies on another page gets the Bereich around it.

    Of several Bereiche around the mark one with its task wins. If none has it,
    the mark takes the single task of the Bereich, or none if there are several
    (a mark without task belongs to the Bereich as a whole). It leaves the
    movement of its sync group (``position_detached``), whose other members lie
    on another page. Marks without Bereich around them are dropped (reported).
    Seitenmarken and legacy marks without ``region_id`` need no Bereich.
    """
    by_id = {region.region_id: region for region in exam.regions}
    kept = []
    for mark in exam.pdf_annotations:
        own = by_id.get(mark.region_id)
        if mark.student_pdf not in pdfs or mark.page_level or own is None or own.page_number == mark.page_number:
            kept.append(mark)
            continue
        around = [
            region
            for region in exam.regions
            if region.page_number == mark.page_number
            and region.student_pdf in ("", mark.student_pdf)
            and point_in_box(mark.x, mark.y, (region.box.x0, region.box.y0, region.box.x1, region.box.y1))
        ]
        if not around:
            dropped.append(f"{names.get(mark.student_pdf, mark.student_pdf)}: Symbol „{mark.content}“ (auf der neuen Seite {mark.page_number} liegt dort kein Bereich)")
            continue
        region = next((item for item in around if mark.task_code in item.task_codes), around[0])
        task_code = mark.task_code
        if task_code and task_code not in region.task_codes:
            task_code = region.task_codes[0] if len(region.task_codes) == 1 else ""
        kept.append(replace(mark, region_id=region.region_id, task_code=task_code, position_detached=bool(mark.sync_group_id)))
    return kept


def _transformed_box(transform: PageTransform, box: RegionBox) -> RegionBox:
    """Axis-aligned hull of the four mapped corners, clipped to the edited page."""
    corners = [transform.map_point(x, y) for x in (box.x0, box.x1) for y in (box.y0, box.y1)]
    width, height = transform.target_size
    xs = [min(max(x, 0.0), width) for x, _ in corners]
    ys = [min(max(y, 0.0), height) for _, y in corners]
    return RegionBox(min(xs), min(ys), max(xs), max(ys))
