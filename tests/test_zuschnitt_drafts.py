"""Open Zuschnitt drafts: where they lie (`open_draft_lines`), whether they still fit (`drafts_still_placeable`), the capped list."""

from __future__ import annotations

from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.gui.main_window_types import DraftRegion
from korrektor.adapters.gui.zuschnitt_drafts import drafts_still_placeable, one_line_tasks, open_draft_lines
from korrektor.core.domain.models import ExamProject, StudentExam, utc_now_iso


def _exam(*students: tuple[str, int]) -> ExamProject:
    now = utc_now_iso()
    return ExamProject(
        exam_id="exam-drafts",
        exam_name="Mathe",
        folder_path="unused",
        created_at=now,
        updated_at=now,
        standard_page_count=2,
        students=[StudentExam(student_id=n.lower(), display_name=n, pdf_filename=f"{n}.pdf", pdf_page_count=pages) for n, pages in students],
    )


def _draft(draft_id: str, student_pdf: str, page: int, label: str) -> DraftRegion:
    return DraftRegion(draft_id=draft_id, student_pdf=student_pdf, page_number=page, box=(0, 0, 10, 10), area_codes=[label])


def test_lines_name_superseiten_by_page_then_einzelseiten_by_person_and_page():
    exam = _exam(("Ben", 3), ("anna", 3))
    drafts = {
        d.draft_id: d
        for d in (
            _draft("1", "Ben.pdf", 1, "F"),
            _draft("2", "", 2, "C"),
            _draft("3", "anna.pdf", 3, "E"),
            _draft("4", "", 1, "D"),
        )
    }
    assert open_draft_lines(exam, drafts) == [
        "Superseite S. 1: Bereich D",
        "Superseite S. 2: Bereich C",
        "Einzelseite anna, S. 3: Bereich E",
        "Einzelseite Ben, S. 1: Bereich F",
    ]


def test_lines_fall_back_to_file_name_and_question_mark():
    exam = _exam(("Anna", 2))
    draft = DraftRegion(draft_id="x", student_pdf="Weg.pdf", page_number=1, box=(0, 0, 1, 1), area_codes=[])
    assert open_draft_lines(exam, {"x": draft}) == ["Einzelseite Weg.pdf, S. 1: Bereich ?"]


def test_still_placeable_drops_removed_person_and_pages_not_everybody_has():
    exam = _exam(("Anna", 3), ("Ben", 2))
    drafts = {
        "keep-super": _draft("keep-super", "", 2, "A"),
        "drop-super": _draft("drop-super", "", 3, "B"),  # Ben has no page 3 (rule A4)
        "keep-single": _draft("keep-single", "Anna.pdf", 3, "C"),
        "drop-person": _draft("drop-person", "Cem.pdf", 1, "D"),
        "drop-page": _draft("drop-page", "Ben.pdf", 3, "E"),
    }
    kept, dropped = drafts_still_placeable(exam, drafts)
    assert list(kept) == ["keep-super", "keep-single"] and dropped == 3


def test_bullet_listing_caps_with_a_count_of_the_rest():
    assert bullet_listing([]) == ""
    assert bullet_listing(["a", "b"]) == "• a\n• b"
    assert bullet_listing(["a", "b", "c"], limit=2) == "• a\n• b\n… und 1 weitere"
    assert bullet_listing(["a", "b"], limit=0) == "• a\n… und 1 weitere"


def test_one_line_tasks_joins_both_editor_modes_without_parsing():
    assert one_line_tasks("4a:2\n 5b:1 \n\n") == "4a:2; 5b:1"
    assert one_line_tasks("4a-;;  6c") == "4a-; 6c"  # invalid text stays as typed
    assert one_line_tasks("  ") == ""
