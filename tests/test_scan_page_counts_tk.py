"""Scan-Werkstatt with PDFs that do not have the pages the exam data expect (synthetic data only)."""

from __future__ import annotations

import pytest
from test_restore_originals_tk import dialogs  # noqa: F401  (fixture)
from test_scan_workshop_tk import _open_exam, scan_window  # noqa: F401  (fixture)
from tk_test_support import build_pdf, pdf_texts, settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.submission_roster import adopt_page_counts
from korrektor.infrastructure.imaging.scan_autocorrect import AutoPagePlan
from korrektor.infrastructure.pdf.page_counts import page_count_mismatches
from korrektor.infrastructure.pdf.pdf_document_writer import append_marked_stats_page


def _student(pages: int, missing: tuple[int, ...] = (), name: str = "a") -> StudentExam:
    return StudentExam(name, name.upper(), f"{name}.pdf", pages, missing_pages=missing)


def test_mismatches_name_the_person_and_do_not_count_the_auswertungsseite(tmp_path):
    for name, pages in (("a", 3), ("b", 1), ("d", 2)):
        build_pdf(tmp_path / f"{name}.pdf", pages, name)
    append_marked_stats_page(tmp_path / "d.pdf", (tmp_path / "b.pdf").read_bytes(), replace_existing=False)
    students = [_student(3), _student(2, name="b"), _student(1, name="c"), _student(2, name="d")]
    assert [item.text() for item in page_count_mismatches(tmp_path, students)] == [
        "B: Die PDF hat 1 Seite, erwartet sind 2.", "C: Die PDF fehlt oder ist nicht lesbar.",
    ]


@pytest.mark.parametrize(
    ("known", "missing", "actual", "expected"),
    [(3, (), 5, (5, ())), (4, (), 2, (2, (3, 4))), (3, (2,), 2, (2, (2, 4))), (2, (3,), 3, (3, (3,)))],
)
def test_adopting_keeps_every_place(known, missing, actual, expected):
    from types import SimpleNamespace

    student = _student(known, missing)
    exam = SimpleNamespace(students=[student], standard_page_count=0)
    adopt_page_counts(exam, {"a": actual})
    assert (student.pdf_page_count, student.missing_pages) == expected
    assert exam.standard_page_count == student.place_count >= known + len(missing)


@pytest.fixture
def mismatch(korrektor_window, tmp_path, dialogs, monkeypatch):  # noqa: F811
    """Exam with Anna's PDF exchanged for one with five pages; ``choose`` answers the question on entering."""
    window = korrektor_window
    folder = _open_exam(window, tmp_path)
    build_pdf(folder / "a.pdf", 5, "neu")
    answers = {"choose": None}

    def askchoice(_title, message, options, **_kwargs):
        dialogs["asked"].append(message)
        dialogs["options"].append(options)
        return answers["choose"]

    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", askchoice)
    yield window, folder, answers, dialogs
    if window._scan_session is not None:
        window._scan_session.discard()
        window._leave_scan_workshop()
    window._return_to_overview()
    window.update()


def test_cancelling_locks_only_this_person(mismatch):
    window, _folder, _answers, seen = mismatch
    window._start_scan_workshop()
    settle(window, 200)
    assert "• Anna: Die PDF hat 5 Seiten, erwartet sind 3." in seen["asked"][0] and "Ben" not in seen["asked"][0]
    assert [option.enabled for option in seen["options"][0]] == [False, True]  # no earlier state to go back to
    assert "gesperrt: PDF passt nicht zur Klausur" in window._scan_view.info_var.get()
    window._scan_rotate_key(1)
    assert not window._scan_session.changed_pdfs()
    window._scan_go_student(1)
    window._scan_rotate_key(1)
    assert window._scan_session.changed_pdfs() == ["b.pdf"]
    window._start_scan_autocorrect()  # the question names who is left out; None = cancelled
    assert "• Anna: PDF passt nicht zur Klausur" in seen["asked"][-1]


def test_adopting_shows_all_pages_and_can_be_undone(mismatch):
    window, folder, answers, seen = mismatch
    answers["choose"] = "adopt"
    window._start_scan_workshop()
    settle(window, 200)
    session = window._scan_session
    assert len(session.current_state.order) == 5 and not session.locked and not seen["errors"]
    window._scan_move_page(1)
    assert window._apply_scan_workshop()
    assert pdf_texts(folder / "a.pdf") == ["neu 2", "neu 1", "neu 3", "neu 4", "neu 5"]  # no page left out
    window._controller.undo()
    window._controller.undo()
    settle(window)
    assert window._current_exam.students[0].pdf_page_count == 3 and "a.pdf" in window._scan_session.locked


def test_originals_copied_back_by_hand_are_solved_by_restoring(scan_window, dialogs, monkeypatch):  # noqa: F811
    """The case that led to this check: Werkstatt applied, then the originals put back in the file manager."""
    window, folder = scan_window
    original = (folder / "a.pdf").read_bytes()
    window._scan_toggle_delete()
    assert window._apply_scan_workshop() and len(pdf_texts(folder / "a.pdf")) == 2
    window._leave_scan_workshop()
    (folder / "a.pdf").write_bytes(original)
    answers = iter(["restore", None])
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda _t, _m, options, **_k: next(answers) or options[-1].key)
    window._start_scan_workshop()
    settle(window)
    assert window._current_exam.students[0].pdf_page_count == 3 and not window._scan_session.locked
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2", "A 3"] and not dialogs["errors"]


def test_a_pdf_exchanged_while_the_werkstatt_is_open_is_never_written(scan_window, dialogs):  # noqa: F811
    window, folder = scan_window
    window._scan_rotate_key(1)
    build_pdf(folder / "a.pdf", 5, "neu")
    assert not window._apply_scan_workshop()
    assert "Anna: Die PDF hat 5 Seiten, erwartet sind 3." in dialogs["errors"][0]
    assert len(pdf_texts(folder / "a.pdf")) == 5
    with pytest.raises(ValueError, match="Anna: Die PDF hat jetzt eine andere Seitenzahl"):
        window._scan_session.apply_auto_plan({"a.pdf": AutoPagePlan([1, 2, 3, 4, 5], {}, {}, {})}, 0)
