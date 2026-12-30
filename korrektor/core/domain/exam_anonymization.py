"""What is left of an exam without the persons: its regions with points and comments (pure, no files).

Every Bereich of a person becomes one page of a new PDF; everything around it
(margins, name line, pages without a Bereich, Auswertungsseite) has no place in
the new exam. Superseiten-Bereiche get the same page number for everybody,
Einzelseiten-Bereiche follow behind them. So the result is an ordinary exam:
the regions are the pages, and Korrektur and Auswertung read it like any other.

Persons get a random code, new ids and a random order. Which code belongs to
whom exists only in the returned `AnonymousPerson` pairs and must never be stored.

Marks stay data (they are written into the new PDF like any other mark) instead
of being drawn into the picture: only then a name in a typed comment can be
replaced, and the symbol statistics survive. A mark whose anchor lies outside
every Bereich goes with the margin; the PDF never showed such region marks.
Freehand strokes that touch the name field go as well: they would lie on top of
its white, and a written name cannot be replaced like a typed one.

GRENZE: A mark that sticks out of its Bereich is cut off at the edge of the new
page; its text stays complete in the exam file.

GRENZE: The link to the `.kbw` stays, because the Erwartungshorizont is read
from it; its path may contain the name of the learning group, never a person.
The layout of the printed exam goes (`CatalogLink.without_layout`): the new pages are
the regions themselves, so the old page positions mean nothing any more. The
solution's layout stays (it describes the solution PDF, a copy of which stays in
``.korrektor_vorlage/`` with the empty exam - no person in either).

GRENZE: Scrambled is not anonymous for sure - handwriting can be recognised,
and names the exam does not know (nicknames, neighbours) are not replaced. The
user therefore sees every page and every text before the originals are deleted.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from uuid import uuid4

from stammbuch.names import mask_names

from korrektor.core.domain.mark_bounds import box_around, boxes_touch, point_in_box
from korrektor.core.domain.models import (
    ExamProject,
    PdfAnnotation,
    PersonTaskCompletion,
    RegionAssignment,
    RegionBox,
    StudentExam,
    UnscoredPage,
    utc_now_iso,
)
from korrektor.core.domain.submission_roster import build_student, standard_page_count_for
from korrektor.core.domain.task_regions import next_free_label, single_page_regions, student_has_region, superseiten_regions

_CODE_LETTERS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
"""Without 0/O and 1/I, which look alike."""
_CODE_LENGTH = 4

SizeOf = Callable[[PdfAnnotation], tuple[float, float]]
"""Width and height of a mark as drawn, in points; the core cannot draw, so its callers bring it."""


@dataclass(slots=True)
class AreaPage:
    """One Bereich of one person on its way to becoming a page.

    Attributes:
        source_page: Place in the old exam.
        box: The Bereich on that page.
        page_number: Place in the new exam.
        region_id: Old id of the Bereich.
        covers: Areas to be left white, in coordinates of the new page.
    """

    source_page: int
    box: RegionBox
    page_number: int
    region_id: str
    covers: list[RegionBox] = field(default_factory=list)

    @property
    def size(self) -> tuple[float, float]:
        """Width and height of the new page in points."""
        return self.box.x1 - self.box.x0, self.box.y1 - self.box.y0


@dataclass(slots=True)
class AnonymousPerson:
    """A person before (``source``) and after (``person``), with the pages of the new PDF; no pages = one blank page."""

    source: StudentExam
    person: StudentExam
    pages: list[AreaPage]


@dataclass(frozen=True, slots=True)
class ReplacedName:
    """A text in which names were replaced: where it stands, the names, and how it reads now."""

    place: str
    words: tuple[str, ...]
    text: str


@dataclass(slots=True)
class AnonymizedExam:
    """The new exam with the pages to be drawn and the replaced names; ``dropped_marks`` lay outside every Bereich or were written on the name field."""

    exam: ExamProject
    persons: list[AnonymousPerson]
    replaced_names: list[ReplacedName]
    dropped_marks: int


def anonymize_exam(exam: ExamProject, size_of: SizeOf, *, rng: random.Random | None = None) -> AnonymizedExam:
    """Build the exam without persons from ``exam``, which stays as it is.

    Args:
        exam: The exam, with the texts of its marks up to date (`live_text.with_current_live_texts`).
        size_of: Width and height of a mark as drawn, in points.
        rng: Source of order and codes; default the system's secure one (tests pass a seeded one).
    """
    rng = rng or random.SystemRandom()
    shared = sorted(superseiten_regions(exam), key=_reading_order)
    persons = _persons(exam, shared, rng)
    new_ids = {region.region_id: uuid4().hex for region in exam.regions}
    masking = _Masking(exam)
    marks, dropped = _marks(exam, persons, new_ids, masking, size_of)
    by_id = {pair.source.student_id: pair.person.student_id for pair in persons}
    students = [pair.person for pair in persons]
    result = replace(
        exam,
        exam_id=f"klausur-{uuid4().hex[:8]}",
        exam_name=_exam_name(exam, masking),
        updated_at=utc_now_iso(),
        standard_page_count=standard_page_count_for(students),
        students=students,
        regions=_regions(exam, shared, persons, new_ids),
        unscored_pages=[UnscoredPage(pair.person.pdf_filename, pair.person.place_count) for pair in persons if not pair.pages],
        person_task_completions=[
            PersonTaskCompletion(by_id[item.student_id], item.task_code, item.is_finished)
            for item in exam.person_task_completions
            if item.student_id in by_id
        ],
        task_comments={
            by_id[student_id]: {code: masking.masked(text, f"Kommentar zu {code}") for code, text in comments.items()}
            for student_id, comments in exam.task_comments.items()
            if student_id in by_id
        },
        task_notes={code: replace(note, text=masking.masked(note.text, f"Notiz zur ganzen Aufgabe {code}")) for code, note in exam.task_notes.items()},
        expectation_ticks={by_id[student_id]: ticks for student_id, ticks in exam.expectation_ticks.items() if student_id in by_id},
        pdf_annotations=marks,
        name_region=None,
        name_region_page=1,
        course=None,
        school_class="",
        subject=exam.subject_label,
        course_grades=None,
        catalog_link=exam.catalog_link.without_layout() if exam.catalog_link is not None else None,
        is_anonymized=True,
    )
    return AnonymizedExam(result, persons, masking.replaced, dropped)


class _Masking:
    """Replaces the names of the exam's persons in texts and remembers where."""

    def __init__(self, exam: ExamProject) -> None:
        """Collect the names; a person without a typed name is called like the PDF."""
        self._names = [student.display_name for student in exam.students]
        self.replaced: list[ReplacedName] = []

    def masked(self, text: str, place: str) -> str:
        """``text`` without the names; every hit is noted with its ``place``."""
        result, words = mask_names(text, self._names)
        if words:
            self.replaced.append(ReplacedName(place, words, result))
        return result


def _reading_order(region: RegionAssignment) -> tuple[int, float, float, str]:
    """Regions by page, top edge and left edge."""
    return region.page_number, region.box.y0, region.box.x0, region.region_id


def _persons(exam: ExamProject, shared: list[RegionAssignment], rng: random.Random) -> list[AnonymousPerson]:
    """Every person of ``exam`` in random order with code and pages."""
    sources = list(exam.students)
    rng.shuffle(sources)
    persons = []
    for source, code in zip(sources, _codes(len(sources), rng), strict=True):
        pages = [_area_page(exam, region, place) for place, region in enumerate(shared, start=1) if student_has_region(source, region)]
        missing = tuple(place for place, region in enumerate(shared, start=1) if not student_has_region(source, region))
        own = [region for region in single_page_regions(exam, source.pdf_filename) if source.has_page(region.page_number)]
        pages += [_area_page(exam, region, place) for place, region in enumerate(sorted(own, key=_reading_order), start=len(shared) + 1)]
        person = build_student(f"Arbeit_{code}.pdf", len(pages) or 1, f"Arbeit {code}")
        person.missing_pages = missing
        persons.append(AnonymousPerson(source, person, pages))
    return persons


def _codes(count: int, rng: random.Random) -> list[str]:
    """``count`` different random codes such as ``7KQF``."""
    codes: dict[str, None] = {}
    while len(codes) < count:
        codes["".join(rng.choice(_CODE_LETTERS) for _ in range(_CODE_LENGTH))] = None
    return list(codes)


def _area_page(exam: ExamProject, region: RegionAssignment, place: int) -> AreaPage:
    """The page for ``region`` at ``place``; the name field stays white where it overlaps."""
    page = AreaPage(region.page_number, region.box, place, region.region_id)
    field_box = exam.name_region
    if field_box is not None and exam.name_region_page == region.page_number:
        x0, y0 = max(field_box.x0, region.box.x0), max(field_box.y0, region.box.y0)
        x1, y1 = min(field_box.x1, region.box.x1), min(field_box.y1, region.box.y1)
        if x0 < x1 and y0 < y1:
            page.covers.append(RegionBox(x0 - region.box.x0, y0 - region.box.y0, x1 - region.box.x0, y1 - region.box.y0))
    return page


def _regions(
    exam: ExamProject, shared: list[RegionAssignment], persons: list[AnonymousPerson], new_ids: dict[str, str]
) -> list[RegionAssignment]:
    """The Bereiche of the new exam, each as large as its page, with new ids and labels in the new order."""
    result: list[RegionAssignment] = []
    labels: set[str] = set()

    def add(region: RegionAssignment, pdf: str, place: int) -> None:
        """Append ``region`` as page ``place`` of ``pdf`` (empty = of everybody)."""
        label = next_free_label(labels)
        labels.add(label)
        box = RegionBox(0.0, 0.0, region.box.x1 - region.box.x0, region.box.y1 - region.box.y0)
        result.append(replace(
            region, region_id=new_ids[region.region_id], student_pdf=pdf, page_number=place, box=box,
            task_codes=list(region.task_codes), assigned_area_codes=[label],
        ))

    for place, region in enumerate(shared, start=1):
        add(region, "", place)
    by_id = {region.region_id: region for region in exam.regions}
    for pair in persons:
        for page in pair.pages[len(shared) - len(pair.person.missing_pages):]:
            add(by_id[page.region_id], pair.person.pdf_filename, page.page_number)
    return result


def _marks(
    exam: ExamProject, persons: list[AnonymousPerson], new_ids: dict[str, str], masking: _Masking, size_of: SizeOf
) -> tuple[list[PdfAnnotation], int]:
    """The marks on their new pages, and how many had no place there (see the module docstring)."""
    by_pdf = {pair.source.pdf_filename: pair for pair in persons}
    marks: list[PdfAnnotation] = []
    dropped = 0
    for mark in exam.pdf_annotations:
        pair = by_pdf.get(mark.student_pdf)
        page = _page_of(mark, pair.pages) if pair else None
        if page is None:
            dropped += 1
            continue
        place = f"Text auf der Seite zu {mark.task_code}" if mark.task_code else "Text auf der Seite"
        moved = replace(
            mark, annotation_id=uuid4().hex, student_pdf=pair.person.pdf_filename, page_number=page.page_number,
            region_id="" if mark.page_level else new_ids[page.region_id],
            x=mark.x - page.box.x0, y=mark.y - page.box.y0,
            content=masking.masked(mark.content, place) if mark.is_free_text else mark.content,
        )
        if moved.is_handwriting and any(_touches(moved, cover, size_of) for cover in page.covers):
            dropped += 1
            continue
        marks.append(moved)
    return marks, dropped


def _touches(mark: PdfAnnotation, box: RegionBox, size_of: SizeOf) -> bool:
    """True if any part of the drawn mark may lie in ``box`` (the upright rectangle around it counts)."""
    return boxes_touch(box_around(mark.x, mark.y, size_of(mark)), (box.x0, box.y0, box.x1, box.y1))


def _page_of(mark: PdfAnnotation, pages: Iterable[AreaPage]) -> AreaPage | None:
    """The new page that shows the anchor of ``mark``: of its own Bereich, for a mark without one of any."""
    for page in pages:
        box = (page.box.x0, page.box.y0, page.box.x1, page.box.y1)
        own = mark.page_level or not mark.region_id or mark.region_id == page.region_id
        if own and mark.page_number == page.source_page and point_in_box(mark.x, mark.y, box):
            return page
    return None


def _exam_name(exam: ExamProject, masking: _Masking) -> str:
    """The title without names and learning group, with the half-year the course no longer tells."""
    title = masking.masked(exam.exam_name, "Name der Klausur")
    group = exam.class_label.casefold()
    words = [word for word in title.split() if word.strip(",;:()").casefold() != group]
    name = " ".join(words) or "Klausur"
    return f"{name} ({exam.course.term})" if exam.course else name


def cover_area(
    result: AnonymizedExam, pair: AnonymousPerson, page: AreaPage, box: RegionBox, size_of: SizeOf
) -> None:
    """Leave ``box`` (coordinates of the new page) white and remove the marks in it.

    The marks go from the data as well: a comment that names somebody must not
    survive in the exam file under a white area. A typed text or a freehand stroke
    goes as soon as it touches the area, because it would otherwise stand on top of
    the white as a whole; any other sign goes if its centre lies in the area.

    Args:
        result: The new exam; its marks are replaced by a shorter list.
        pair: The person whose page it is.
        page: The page.
        box: The area.
        size_of: Width and height of a mark as drawn, in points.
    """
    page.covers.append(box)
    area = (box.x0, box.y0, box.x1, box.y1)

    def covered(mark: PdfAnnotation) -> bool:
        """True if ``mark`` lies on this page and in the area (see above)."""
        if (mark.student_pdf, mark.page_number) != (pair.person.pdf_filename, page.page_number):
            return False
        if mark.is_free_text or mark.is_handwriting:
            return _touches(mark, box, size_of)
        return point_in_box(mark.x, mark.y, area)

    result.exam.pdf_annotations = [mark for mark in result.exam.pdf_annotations if not covered(mark)]
