"""`pdf_mark_fingerprint`: same marks -> same digest; any change that alters the stamps -> another digest."""

from __future__ import annotations

from dataclasses import replace

from korrektor.core.domain.models import (
    ExamProject,
    PdfAnnotation,
    RegionAssignment,
    RegionBox,
    StudentExam,
    utc_now_iso,
)
from korrektor.core.domain.pdf_mark_fingerprint import _translated_comments, marks_fingerprint, pdf_fingerprints


def _mark(mark_id: str, pdf: str = "Alice.pdf", x: float = 10.0, content: str = "✓") -> PdfAnnotation:
    return PdfAnnotation(mark_id, pdf, 1, "text", content, "#d62828", x, 10.0, region_id="r-a")


def _region(region_id: str = "r-a", pdf: str = "", width: float = 100.0) -> RegionAssignment:
    return RegionAssignment(region_id, pdf, 1, RegionBox(0, 0, width, 100), ["1A"], ["A"], is_read_complete=True)


def _exam(marks: list[PdfAnnotation], regions: list[RegionAssignment]) -> ExamProject:
    now = utc_now_iso()
    return ExamProject(
        exam_id="exam-fp", exam_name="Mathe", folder_path="unused", created_at=now, updated_at=now, standard_page_count=1,
        students=[
            StudentExam(student_id="alice", display_name="Alice", pdf_filename="Alice.pdf", pdf_page_count=1),
            StudentExam(student_id="bob", display_name="Bob", pdf_filename="Bob.pdf", pdf_page_count=1),
        ],
        regions=regions,
        pdf_annotations=marks,
    )


def test_order_of_marks_and_regions_does_not_matter() -> None:
    marks = [_mark("a"), _mark("b", x=40.0)]
    regions = [_region("r-a"), _region("r-b")]
    assert marks_fingerprint(marks, regions) == marks_fingerprint(list(reversed(marks)), list(reversed(regions)))


def test_moving_a_mark_or_changing_its_text_changes_the_digest() -> None:
    regions = [_region()]
    base = marks_fingerprint([_mark("a")], regions)
    assert marks_fingerprint([_mark("a", x=11.0)], regions) != base
    assert marks_fingerprint([_mark("a", content="7/10")], regions) != base
    assert marks_fingerprint([replace(_mark("a"), color_hex="#000000")], regions) != base


def test_only_comments_with_translated_formulas_leave_the_old_digest() -> None:
    """The digest of every other mark is the one older versions recorded, so an update does not rewrite those PDFs.

    A new value here means that every PDF is written once more: only together with ``STAMP_FORMAT_VERSION``
    (last time 2026-12-29, version 2: no dark line around the marks).
    """
    regions = [_region()]
    old = "c87fa9c57ccad974cea22226b7420e371aa1c80d8b71fc73ea749d36c08b3663"
    assert marks_fingerprint([_mark("a", content="Ableitung $x^2$ gut")], regions) == old
    typed, drawn = _mark("a", content=r"$x \le 1$"), _mark("a", content=r"$x \leq 1$")
    assert _translated_comments([typed]) == [["a", r"$x \leq 1$"]]
    assert _translated_comments([drawn, replace(typed, annotation_type="symbol")]) == []


def test_changing_the_region_geometry_changes_the_digest() -> None:
    marks = [_mark("a")]
    assert marks_fingerprint(marks, [_region(width=100.0)]) != marks_fingerprint(marks, [_region(width=120.0)])


def test_every_student_pdf_gets_a_digest_and_only_its_own_regions_count() -> None:
    """Bob has no marks but still a digest (his old stamps must go); Bob's own region leaves Alice untouched."""
    shared = _region("r-a")
    before = pdf_fingerprints(_exam([_mark("a")], [shared]))
    after = pdf_fingerprints(_exam([_mark("a")], [shared, _region("r-bob", pdf="Bob.pdf")]))

    assert set(before) == {"Alice.pdf", "Bob.pdf"}
    assert (before["Alice.pdf"].mark_count, before["Bob.pdf"].mark_count) == (1, 0)
    assert after["Alice.pdf"] == before["Alice.pdf"]
    assert after["Bob.pdf"] != before["Bob.pdf"]
