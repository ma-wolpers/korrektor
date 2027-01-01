"""Auto-Justierung "Nur neue Seiten", order (pure): new pages go between the old ones, which keep their places."""

from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionAssignment, RegionBox, StudentExam, TaskDefinition
from korrektor.core.domain.page_geometry import PageTransform
from korrektor.core.domain.page_remap import PdfPagePlan, remap_exam
from korrektor.core.domain.scan_page_insert import assume_bound_pages, insert_new_pages, slot_for_gap
from korrektor.core.domain.scan_page_order import (
    NOTE_BLANK,
    NOTE_DUPLICATE,
    NOTE_UNMATCHED,
    NOTE_UNSURE,
    MatchThresholds,
    MissingPage,
    PageFinding,
    SlotAssignment,
    assign_scans,
    assign_slots,
    consensus_slot_order,
)

_T = MatchThresholds(min_score=0.35, confident_score=0.5, confident_margin=0.08)
_GAP = MissingPage


def _findings(count: int, **kinds) -> list[PageFinding]:
    """Findings of ``count`` pages; ``kinds`` like ``blank={3}``."""
    return [PageFinding(page, blank=page in kinds.get("blank", ())) for page in range(1, count + 1)]


def test_a_new_page_fills_the_gap_of_its_grundseite_and_old_ones_stay():
    order = (1, _GAP(2), 2, 3, 4)
    plan = insert_new_pages(order, {4}, _findings(4), SlotAssignment({1: 0, 2: 2, 3: 3, 4: 1}), [0, 1, 2, 3])
    assert plan.order == [1, 4, 2, 3] and plan.slot_of == {1: 0, 4: 1, 2: 2, 3: 3} and plan.notes == {} and plan.deleted == set()


def test_without_a_gap_it_goes_behind_the_previous_grundseite_and_an_extra_sheet_stays_behind():
    """Page 3 is an extra sheet at the end; the new pages are Grundseite 2 and 4, Grundseite 5 is nowhere."""
    plan = insert_new_pages((1, 2, 3, 4, 5), {4, 5}, _findings(5), SlotAssignment({1: 0, 2: 2, 4: 3, 5: 1}), [0, 1, 2, 3, 4])
    assert plan.order == [1, 5, 2, 4, _GAP(1), 3] and plan.slot_of[_GAP(1)] == 4


def test_a_person_without_new_pages_gets_the_gaps_too_and_keeps_an_own_order():
    plan = insert_new_pages((2, 1), set(), _findings(2), SlotAssignment({1: 1, 2: 2}), [0, 1, 2, 3])
    # Grundseite 1 before the nearest later one (page 1), Grundseite 4 behind the nearest earlier one (page 2).
    assert plan.order == [2, _GAP(2), _GAP(1), 1] and (plan.slot_of[_GAP(1)], plan.slot_of[_GAP(2)]) == (0, 3)


def test_two_saved_gaps_in_a_row_are_two_different_grundseiten():
    order = (1, _GAP(2), _GAP(3), 2, 3)
    plan = insert_new_pages(order, {3}, _findings(3), SlotAssignment({1: 0, 2: 3, 3: 1}), [0, 1, 2, 3])
    assert plan.order == [1, 3, _GAP(3), 2] and plan.slot_of[_GAP(3)] == 2


def test_old_extra_sheets_go_behind_the_grundseiten():
    """Extra sheets 1, 3 and 5 (in front, between, behind): the places belong to the exam pages."""
    plan = insert_new_pages((1, 2, 3, 4, 5, 6), {6}, _findings(6), SlotAssignment({2: 0, 4: 1, 6: 2}), [0, 1, 2])
    assert plan.order == [2, 4, 6, 1, 3, 5] and plan.notes == {} and plan.deleted == set()


def _assumed(order, slots: dict[int, int], bound: set[int], count: int) -> SlotAssignment:
    assignment = SlotAssignment(dict(slots), {2: NOTE_DUPLICATE}, {2: 1})
    assume_bound_pages(assignment, order, bound, list(range(count)))
    return assignment


def test_an_unrecognised_page_with_shared_marks_keeps_its_place_and_the_later_pages_too():
    """Page 2 has hardly any print: a gap before it pushed the corrected page 3 to place 4."""
    assignment = _assumed((1, 2, 3), {1: 0, 3: 2}, {2}, 3)
    assert assignment.slot_of == {1: 0, 2: 1, 3: 2} and assignment.assumed == {2} and assignment.rival_of == {}
    plan = insert_new_pages((1, 2, 3), set(), _findings(3), assignment, [0, 1, 2])
    assert plan.order == [1, 2, 3] and plan.notes == {2: NOTE_UNSURE}


def test_an_extra_sheet_without_shared_marks_is_no_exam_page_but_moves_nobody_either():
    assignment = _assumed((1, 2, 3), {1: 0, 3: 2}, set(), 3)
    assert assignment.slot_of == {1: 0, 3: 2}
    assert insert_new_pages((1, 2, 3), set(), _findings(3), assignment, [0, 1, 2]).order == [1, _GAP(1), 3, 2]


def test_which_page_it_is_follows_from_its_place_or_stays_open():
    assert _assumed((1, 2, 3), {1: 0, 3: 3}, {2}, 4).slot_of[2] == 1  # Grundseite 2 and 3 are missing, it lies on place 2
    assert _assumed((1, _GAP(2), 2, 3), {1: 0, 3: 3}, {2}, 4).slot_of[2] == 2  # the gap is the other one
    assert 4 not in _assumed((1, 2, 3, 4), {1: 0, 2: 1, 3: 2}, {4}, 3).slot_of  # nothing is missing
    assert 2 not in _assumed((1, 2), {1: 2}, {2}, 5).slot_of  # Grundseite 4 or 5? It lies on neither place


def test_white_old_pages_stay_white_new_ones_go_and_only_new_pages_get_hints():
    assignment = SlotAssignment({1: 0}, {4: NOTE_DUPLICATE, 2: NOTE_DUPLICATE}, {4: 1})
    plan = insert_new_pages((1, 2, 3, 4, 5, 6), {4, 5, 6}, _findings(6, blank={3, 5}), assignment, [0])
    assert plan.order == [1, 2, 3, 4, 6, 5] and plan.deleted == {5}  # 2 and 3 are behind Grundseite 1 already
    assert plan.notes == {4: NOTE_DUPLICATE, 5: NOTE_BLANK, 6: NOTE_UNMATCHED}


def test_a_gap_belongs_to_the_last_free_grundseite_between_its_neighbours():
    assert slot_for_gap([1, _GAP(1), 2], {1: 0, 2: 3}, [0, 1, 2, 3], 1) == 2
    assert slot_for_gap([1, _GAP(1), 2], {1: 0, 2: 1}, [0, 1], 1) is None


def test_the_better_new_scan_does_not_take_the_grundseite_from_the_old_page():
    old = assign_slots([PageFinding(1, scores=(0.6, 0.1)), PageFinding(2, scores=(0.1, 0.7))], _T)
    new = assign_slots([PageFinding(3, scores=(0.95, 0.1)), PageFinding(4, scores=(0.1, 0.9)), PageFinding(5, scores=(0.8, 0.1))], _T)
    person = assign_scans([old, new])
    assert person.slot_of == {1: 0, 2: 1}
    assert person.notes == dict.fromkeys((3, 4, 5), NOTE_DUPLICATE)
    assert person.rival_of == {3: 1, 4: 2, 5: 3}


def test_only_within_one_scan_does_the_order_of_the_pdf_vote():
    """Page 2 was missing and comes behind page 3 in the PDF: that says nothing about the order of the exam."""
    old, new = {1: 0, 2: 2}, {3: 0, 4: 1, 5: 2}
    assert consensus_slot_order([old, new, old, old], 3, template_order=False) == [0, 1, 2]


def test_a_page_missing_for_everyone_takes_shared_bereiche_and_marks_along():
    """Page 2 was in nobody's first scan. Ann gets it now, Ben still lacks it: old page 2 is place 3 for both, with its Bereich and marks."""
    students = [StudentExam("a", "Ann", "a.pdf", 3, added_pages=(3,)), StudentExam("b", "Ben", "b.pdf", 2)]
    region = RegionAssignment("r", "", 2, RegionBox(0.0, 0.0, 200.0, 200.0), ["1A"], ["A"])
    marks = [PdfAnnotation(f"m{pdf}", pdf, 2, "symbol", "✓", "#ff0000", 50.0, 60.0, task_code="1A", region_id="r") for pdf in ("a.pdf", "b.pdf")]
    exam = ExamProject("e", "Mathe", "x", "", "", 2, students=students, regions=[region], tasks=[TaskDefinition("1A", "1A", 2.0)], pdf_annotations=marks)
    slots = {"a.pdf": SlotAssignment({1: 0, 2: 2, 3: 1}), "b.pdf": SlotAssignment({1: 0, 2: 2})}
    plans = {}
    for student in students:
        pages = student.pdf_page_count
        order = insert_new_pages(tuple(range(1, pages + 1)), {3} if pages == 3 else set(), _findings(pages), slots[student.pdf_filename], [0, 1, 2]).order
        plans[student.pdf_filename] = PdfPagePlan(
            mapping={page: place for place, page in enumerate(order, start=1) if not isinstance(page, MissingPage)},
            transforms={page: PageTransform(595.0, 842.0, 0.0) for page in range(1, pages + 1)}, new_page_count=pages,
            missing_pages=tuple(place for place, page in enumerate(order, start=1) if isinstance(page, MissingPage)),
        )
    result = remap_exam(exam, plans)
    assert (result.dropped, result.moved_pages) == ((), {})
    assert result.exam.regions[0].page_number == 3
    assert [(mark.page_number, mark.region_id, mark.x, mark.y) for mark in result.exam.pdf_annotations] == [(3, "r", 50.0, 60.0)] * 2
    assert [(student.missing_pages, student.added_pages) for student in result.exam.students] == [((), (2,)), ((2,), ())]
