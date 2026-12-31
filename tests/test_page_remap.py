"""Scan-Werkstatt re-mapping of page-bound exam data - one test per inventory row (see `page_remap`)."""

from dataclasses import replace

import pytest

from korrektor.adapters.gui.scan_workshop_texts import moved_score_lines
from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionAssignment, RegionBox, StudentExam, TaskDefinition, UnscoredPage
from korrektor.core.domain.page_geometry import PageTransform
from korrektor.core.domain.page_remap import MovedPage, PdfPagePlan, remap_exam

_A4 = (595.0, 842.0)


def _exam() -> ExamProject:
    """Two persons with 3 pages each; marks, an assignment and unscored pages on both."""
    def mark(mark_id, pdf, page, x=100.0, y=200.0, rotation=0.0):
        return PdfAnnotation(mark_id, pdf, page, "symbol", "✓", "#ff0000", x, y, rotation_deg=rotation, mirrored=mark_id == "m1")

    return ExamProject(
        exam_id="x",
        exam_name="Mathe",
        folder_path="unused",
        created_at="t",
        updated_at="t",
        standard_page_count=3,
        students=[
            StudentExam(student_id="a", display_name="Anna", pdf_filename="a.pdf", pdf_page_count=3),
            StudentExam(student_id="b", display_name="Ben", pdf_filename="b.pdf", pdf_page_count=3),
        ],
        pdf_annotations=[mark("m1", "a.pdf", 1, rotation=10.0), mark("m2", "a.pdf", 2), mark("m3", "b.pdf", 2)],
        regions=[
            RegionAssignment("sup", "", 1, RegionBox(0.0, 0.0, 100.0, 100.0), ["1A"], ["A"]),
            RegionAssignment("e1", "a.pdf", 1, RegionBox(100.0, 200.0, 300.0, 250.0), ["1A"], ["B"]),
            RegionAssignment("e2", "a.pdf", 2, RegionBox(0.0, 0.0, *_A4), ["2A"], ["C"]),
        ],
        tasks=[TaskDefinition("1A", "1A", 2.0), TaskDefinition("2A", "2A", 1.0)],
        unscored_pages=[UnscoredPage("a.pdf", 3), UnscoredPage("a.pdf", 2), UnscoredPage("b.pdf", 3)],
    )


def _plan() -> dict[str, PdfPagePlan]:
    """a.pdf: order [3, 1, 2], page 2 deleted, page 1 turned 90° clockwise."""
    transforms = {page: PageTransform(*_A4, 0.0) for page in (1, 2, 3)}
    transforms[1] = PageTransform(*_A4, 90.0)
    return {"a.pdf": PdfPagePlan(mapping={1: 2, 2: None, 3: 1}, transforms=transforms, new_page_count=2)}


def test_annotations_move_with_their_page_and_turn_with_it():
    result = remap_exam(_exam(), _plan())
    by_id = {mark.annotation_id: mark for mark in result.exam.pdf_annotations}

    assert by_id["m1"].page_number == 2
    assert (by_id["m1"].x, by_id["m1"].y) == pytest.approx(PageTransform(*_A4, 90.0).map_point(100.0, 200.0))
    assert by_id["m1"].rotation_deg == pytest.approx(280.0)  # 10° ccw minus one clockwise quarter turn
    assert by_id["m1"].mirrored is True  # a page turn never changes the mirror flag
    assert "m2" not in by_id
    assert by_id["m3"].page_number == 2  # other person untouched


def test_einzelseiten_region_moves_with_its_page_and_its_box_is_transformed():
    result = remap_exam(_exam(), _plan())
    by_id = {region.region_id: region for region in result.exam.regions}

    assert set(by_id) == {"sup", "e1"}  # e2 lay on the deleted page 2
    assert by_id["sup"].page_number == 1  # Superseiten-Bereiche stay
    moved = by_id["e1"]
    transform = PageTransform(*_A4, 90.0)
    corners = [transform.map_point(x, y) for x in (100.0, 300.0) for y in (200.0, 250.0)]
    assert moved.page_number == 2
    assert (moved.box.x0, moved.box.y0, moved.box.x1, moved.box.y1) == pytest.approx(
        (min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners))
    )
    assert [task.code for task in result.exam.tasks] == ["1A"]  # 2A only had the deleted region
    assert any("Aufgabe 2A" in item for item in result.dropped)


def test_superseiten_region_on_a_page_someone_loses_is_rejected():
    """Rule A4: deleting Anna's only page 1 would leave Superseiten-Bereich A on a page she no longer has."""
    exam = _exam()
    transforms = {page: PageTransform(*_A4, 0.0) for page in (1, 2, 3)}
    plan = {"a.pdf": PdfPagePlan(mapping={1: None, 2: None, 3: None}, transforms=transforms, new_page_count=0)}

    with pytest.raises(ValueError, match="Bereich A liegt auf Seite 1, die Anna nicht hat"):
        remap_exam(exam, plan)


def test_unscored_pages_are_renumbered_or_dropped():
    result = remap_exam(_exam(), _plan())

    assert [(page.student_pdf, page.page_number) for page in result.exam.unscored_pages] == [("a.pdf", 1), ("b.pdf", 3)]


def test_page_count_and_dropped_report():
    original = _exam()
    result = remap_exam(original, _plan())

    assert [student.pdf_page_count for student in result.exam.students] == [2, 3]
    anna = [item for item in result.dropped if item.startswith("Anna: ")]
    assert len(anna) == 3 and all("Seite 2" in item for item in anna)
    assert original.students[0].pdf_page_count == 3 and len(original.pdf_annotations) == 3  # input untouched


def test_shift_moves_marks_and_einzelseiten_boxes_with_the_content():
    exam = _exam()
    shifted = PageTransform(*_A4, 0.0, offset_x=10.0, offset_y=-4.0)
    transforms = {page: PageTransform(*_A4, 0.0) for page in (1, 2, 3)}
    transforms[1] = shifted
    plan = {"a.pdf": PdfPagePlan(mapping={1: 1, 2: 2, 3: 3}, transforms=transforms, new_page_count=3)}

    result = remap_exam(exam, plan)

    mark = next(item for item in result.exam.pdf_annotations if item.annotation_id == "m1")
    assert (mark.x, mark.y) == pytest.approx((110.0, 196.0)) and mark.rotation_deg == pytest.approx(10.0)
    box = next(region.box for region in result.exam.regions if region.region_id == "e1")
    assert (box.x0, box.y0, box.x1, box.y1) == pytest.approx((110.0, 196.0, 310.0, 246.0))


# --- missing pages and shared Bereiche ----------------------------------------------------------

_BOX = RegionBox(0.0, 0.0, 300.0, 300.0)


def _plan_for(mapping: dict[int, int | None], missing: tuple[int, ...] = ()) -> PdfPagePlan:
    """Pages only change places; ``missing`` = gaps afterwards."""
    transforms = {page: PageTransform(*_A4, 0.0) for page in mapping}
    return PdfPagePlan(mapping, transforms, sum(new is not None for new in mapping.values()), missing)


def _shared_exam() -> ExamProject:
    """Anna's scan lacks page 2 (nobody said so yet), Ben has all three; Bereiche 1A/2A+2B/3A on pages 1/2/3."""
    exam = _exam()
    exam.students[0].pdf_page_count = 2
    exam.unscored_pages = []
    exam.regions = [RegionAssignment(f"r{page}", "", page, _BOX, codes, [label]) for page, codes, label in ((1, ["1A"], "A"), (2, ["2A", "2B"], "B"), (3, ["3A"], "C"))]
    exam.tasks = [TaskDefinition(code, code, 1.0) for code in ("1A", "2A", "2B", "3A")]
    exam.pdf_annotations = [
        PdfAnnotation("on2", "a.pdf", 2, "symbol", "✓", "#ff0000", 100.0, 200.0, task_code="2A", region_id="r2", sync_group_id="sg"),
        PdfAnnotation("ben", "b.pdf", 2, "symbol", "✓", "#ff0000", 100.0, 200.0, task_code="2A", region_id="r2", sync_group_id="sg"),
    ]
    return exam


def test_entering_a_gap_moves_the_later_pages_of_that_person_only():
    result = remap_exam(_shared_exam(), {"a.pdf": _plan_for({1: 1, 2: 3}, missing=(2,))})

    anna = result.exam.students[0]
    assert (anna.pdf_page_count, anna.missing_pages, anna.pages()) == (2, (2,), [1, 3])
    assert [region.page_number for region in result.exam.regions] == [1, 2, 3]  # Bereich C may stay: page 3 exists for everyone now
    assert result.moved_pages == {"a": (MovedPage(2, 3, ("2A", "2B")),)} and result.followed == () and result.dropped == ()


def test_a_page_that_fills_a_gap_is_no_reason_to_check_points():
    """User report 2027-01-01: Anna's missing page 2 came with a Nachscan (place 4) and goes into its gap; her corrected pages stay."""
    exam = _shared_exam()
    exam.students[0] = replace(exam.students[0], pdf_page_count=3, missing_pages=(2,), added_pages=(4,))
    exam.pdf_annotations = []
    assert remap_exam(exam, {"a.pdf": _plan_for({1: 1, 3: 3, 4: 2})}).moved_pages == {}


def test_only_moved_pages_with_points_are_named():
    students = _exam().students
    moved = {"a": (MovedPage(2, 3, ("2A", "2B")), MovedPage(3, None, ("3A",))), "b": (MovedPage(2, 3, ("2A",)),)}
    assert moved_score_lines(students, moved, {"a": {"2b": 1.0}, "b": {"1A": 2.0}}) == ["Anna: Seite 2 wird Seite 3 (Aufgabe 2A, 2B)"]
    assert moved_score_lines(students, moved, {"a": {"3A": 0.0}}) == ["Anna: Seite 3 wird ersetzt (Aufgabe 3A)"]


def test_a_mark_on_a_moved_page_gets_the_bereich_around_it_there():
    result = remap_exam(_shared_exam(), {"a.pdf": _plan_for({1: 1, 2: 3}, missing=(2,))})
    by_id = {mark.annotation_id: mark for mark in result.exam.pdf_annotations}

    moved = by_id["on2"]
    assert (moved.page_number, moved.region_id, moved.task_code, moved.position_detached) == (3, "r3", "3A", True)
    assert (by_id["ben"].region_id, by_id["ben"].position_detached) == ("r2", False)


def test_a_moved_mark_loses_its_task_in_a_bereich_with_several_and_is_reported_without_any():
    exam = _shared_exam()
    exam.pdf_annotations = [
        PdfAnnotation("in", "a.pdf", 1, "symbol", "✓", "#ff0000", 100.0, 200.0, task_code="1A", region_id="r1"),
        PdfAnnotation("out", "a.pdf", 1, "symbol", "?", "#ff0000", 400.0, 500.0, task_code="1A", region_id="r1"),
    ]
    result = remap_exam(exam, {"a.pdf": _plan_for({1: 2, 2: 3}, missing=(1,))})

    assert [(mark.region_id, mark.task_code) for mark in result.exam.pdf_annotations] == [("r2", "")]
    assert len(result.dropped) == 1 and "Anna: Symbol „?“" in result.dropped[0] and "Seite 2" in result.dropped[0]


def test_shared_bereiche_and_the_name_field_follow_a_page_that_moves_for_everyone():
    exam = _shared_exam()
    exam.students[0].missing_pages = (2,)  # Anna: pages 1 and 3
    exam.pdf_annotations = []
    exam.name_region, exam.name_region_page = _BOX, 3
    result = remap_exam(exam, {"a.pdf": _plan_for({1: 1, 3: 2}, missing=(3,)), "b.pdf": _plan_for({1: 1, 2: 3, 3: 2})})

    assert {region.region_id: region.page_number for region in result.exam.regions} == {"r1": 1, "r2": 3, "r3": 2}
    assert result.exam.name_region_page == 2
    assert result.followed == ("Bereich B: Seite 2 → Seite 3", "Bereich C: Seite 3 → Seite 2", "Namensfeld: Seite 3 → Seite 2")
    assert result.moved_pages == {}  # everything still lies under its own Bereich


def test_a_page_with_a_shared_bereich_cannot_be_deleted_for_everyone():
    exam = _shared_exam()
    plans = {"a.pdf": _plan_for({1: None, 2: 1}), "b.pdf": _plan_for({1: None, 2: 1, 3: 2})}
    with pytest.raises(ValueError, match="Seite 1 würde bei allen gelöscht.*Bereich A"):
        remap_exam(exam, plans)


def test_a_deleted_page_may_stay_as_a_gap_as_long_as_somebody_has_it():
    exam = _shared_exam()
    exam.students[0].pdf_page_count = 3
    exam.pdf_annotations = []
    gap = _plan_for({1: 1, 2: None, 3: 3}, missing=(2,))
    assert remap_exam(exam, {"a.pdf": gap}).exam.students[0].missing_pages == (2,)
    with pytest.raises(ValueError, match="Bereich B"):
        remap_exam(exam, {"a.pdf": gap, "b.pdf": gap})
