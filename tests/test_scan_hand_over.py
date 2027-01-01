"""Scan-Werkstatt: give a wrongly split page to another person - the pending edit, and what moves along on applying (synthetic data)."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from test_scan_workshop_apply import _setup, dialogs  # noqa: F401  (fixture)
from tk_test_support import pdf_texts

from korrektor.adapters.gui.scan_workshop_session import ScanWorkshopSession
from korrektor.adapters.gui.scan_workshop_texts import moved_score_lines, page_row
from korrektor.core.domain.models import PdfAnnotation, RegionAssignment, RegionBox, StudentExam, TaskDefinition, UnscoredPage
from korrektor.core.domain.scan_page_order import MissingPage, grundseiten_first
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoPagePlan
from korrektor.infrastructure.pdf.page_editing import PageEdit

_FOLDER = Path("klausur")


def _session(*counts: int, slots: tuple[tuple[int, ...], ...] = (), slot_count: int = 3, locked: tuple[int, ...] = ()) -> ScanWorkshopSession:
    """Persons p0, p1, ... with ``counts`` pages; ``slots[i]`` are the Grundseiten of the first pages of person i, in order."""
    students = [StudentExam(f"s{i}", f"P{i}", f"p{i}.pdf", count, stats_report_appended=i in locked) for i, count in enumerate(counts)]
    session = ScanWorkshopSession(students, folder=_FOLDER)
    if slots:
        plans = {}
        for i, count in enumerate(counts):
            order = [page for _slot, page in sorted((slot, page) for page, slot in enumerate(slots[i], start=1))]
            order += [page for page in range(1, count + 1) if page not in order]
            plans[f"p{i}.pdf"] = AutoPagePlan(order, {}, {page: slot for page, slot in enumerate(slots[i], start=1)}, {})
        session.apply_auto_plan(plans, slot_count)
    return session


def _shown(session: ScanWorkshopSession, pdf: str) -> list[str | None]:
    """What lies on each place: ``"p0:3"`` = page 3 of p0's PDF, ``None`` = gap."""
    result = []
    for page in session.states[pdf].order:
        source = None if isinstance(page, MissingPage) else session.source_of(pdf, page)
        result.append(None if source is None else f"{source.path.stem}:{source.page_number}")
    return result


def test_a_page_goes_to_the_end_of_the_other_abgabe_and_the_view_stays():
    session = _session(4, 2)
    session.position = 3
    session.rotate_by(5.0)
    assert session.hand_over("p1.pdf") == 3
    assert _shown(session, "p0.pdf") == ["p0:1", "p0:2", "p0:4"] and _shown(session, "p1.pdf") == ["p1:1", "p1:2", "p0:3"]
    assert (session.current_pdf, session.position, session.current_page) == ("p0.pdf", 3, 4)  # the next page can follow at once
    arrived = session.states["p1.pdf"].order[-1]
    assert session.states["p1.pdf"].edit_for(arrived) == PageEdit(rotation_deg=5.0) and session.states["p0.pdf"].edits == {}
    assert session.owner_name("p1.pdf", arrived) == "P0" and session.owner_name("p1.pdf", 1) == ""
    assert page_row(3, "+3", PageEdit(rotation_deg=5.0), None, "", owner="P0")[5] == "von P0 · geändert"


def test_two_mixed_up_pages_change_places_in_one_step_and_undo_takes_it_back():
    session = _session(3, 3)
    session.position = 2
    assert session.rival_page("p1.pdf") == 2
    assert session.hand_over("p1.pdf", swap=True) == 2
    assert _shown(session, "p0.pdf") == ["p0:1", "p1:2", "p0:3"] and _shown(session, "p1.pdf") == ["p1:1", "p0:2", "p1:3"]
    session.history.undo()
    assert session.changed_pdfs() == [] and _shown(session, "p0.pdf") == ["p0:1", "p0:2", "p0:3"]
    session.history.redo()
    session.hand_over("p1.pdf", swap=True)  # changing back by hand is no change at all
    assert session.changed_pdfs() == []


def test_with_known_grundseiten_the_page_goes_to_its_place_and_leaves_a_gap():
    session = _session(3, 2, slots=((1, 2, 3), (1, 3)))
    session.position = 2
    assert session.rival_page("p1.pdf") is None
    assert session.hand_over("p1.pdf") == 2
    assert _shown(session, "p0.pdf") == ["p0:1", None, "p0:3"] and _shown(session, "p1.pdf") == ["p1:1", "p0:2", "p1:2"]
    assert [session.slot_number("p1.pdf", page) for page in session.states["p1.pdf"].order] == [1, 2, 3]
    assert session.slot_number("p0.pdf", session.current_page) == 2  # the gap is Grundseite 2


def test_a_page_whose_place_is_taken_goes_behind_or_changes_places():
    session = _session(2, 2, slots=((1, 2), (1, 2)), slot_count=2)
    assert session.hand_over("p1.pdf") == 3 and _shown(session, "p0.pdf") == [None, "p0:2"]
    assert session.slot_at("p1.pdf", session.states["p1.pdf"].order[2]) is None
    session.history.undo()
    assert session.hand_over("p1.pdf", swap=True) == 1
    assert [session.slot_number(pdf, page) for pdf in ("p0.pdf", "p1.pdf") for page in session.states[pdf].order] == [1, 2, 1, 2]


def test_an_entered_gap_at_the_same_place_is_filled_without_an_auto_justierung():
    session = _session(3, 2)
    session.go_student(1)
    session.position = 2
    session.insert_missing()
    session.go_student(-1)
    assert session.hand_over("p1.pdf") == 2 and _shown(session, "p1.pdf") == ["p1:1", "p0:2", "p1:2"]


def test_what_cannot_be_handed_over():
    session = _session(1, 2, 2, locked=(2,))
    assert session.hand_over_targets() == ["p1.pdf"] and not session.can_hand_over()  # the only page
    assert session.hand_over("p1.pdf") is None
    session.go_student(1)
    assert session.hand_over("p2.pdf") is None and session.hand_over("p1.pdf") is None  # locked, oneself
    session.toggle_delete()
    session.position = 2
    assert not session.can_hand_over()  # the other page is to be deleted: this would be the last
    session.set_superpage(True)
    assert not session.can_hand_over() and not session.states["p0.pdf"].is_changed()


@pytest.mark.parametrize("known", [False, True], ids=["ohne-grundseiten", "mit-grundseiten"])
@pytest.mark.parametrize("seed", range(6))
def test_no_page_is_ever_lost_or_doubled(seed, known):
    """Random moves between three persons, with everything else one can do: every page lies with exactly one person."""
    rng = random.Random(seed)
    session = _session(3, 3, 2, slots=((1, 2, 3), (2, 1, 3), (1, 3)) if known else ())
    everything = sorted(page for pdf in session.pdfs for page in _shown(session, pdf))
    for _step in range(60):
        session.student_index = rng.randrange(3)
        session.position = rng.randint(1, len(session.current_state.order))
        rng.choice([
            lambda: session.hand_over(rng.choice(session.pdfs), swap=rng.random() < 0.5), lambda: session.hand_over(rng.choice(session.pdfs)),
            lambda: session.move_page(rng.choice([-1, 1])), lambda: session.assign_slot(rng.choice([None, 1, 2, 3])),
            session.insert_missing, session.toggle_delete, session.history.undo, session.history.redo,
        ])()
        assert sorted(page for pdf in session.pdfs for page in _shown(session, pdf) if page) == everything
        for pdf, state in session.states.items():
            slots = session.slot_of.get(pdf, {})
            assert set(slots) <= set(state.order) and len(set(slots.values())) == len(slots)
            assert not session.slot_order or state.order == grundseiten_first(state.order, slots)


# --- applying -------------------------------------------------------------------------

_BOX = RegionBox(10.0, 10.0, 200.0, 200.0)


def _mark(mark_id: str, pdf: str, place: int, region: str, **extra) -> PdfAnnotation:
    return PdfAnnotation(mark_id, pdf, place, "symbol", "✓", "#ff0000", 50.0, 60.0, region_id=region, **extra)


@pytest.fixture
def mixed_up(tmp_path, dialogs):  # noqa: F811
    """Anna "A 1".."A 3", Ben "B 1", "B 2"; a shared Bereich on page 2, Anna's own one on page 3, marks and "ohne Bewertung"."""
    controller, exam, folder, exam_file = _setup(tmp_path)
    exam.regions = [RegionAssignment("all", "", 2, _BOX, ["1A"], ["A"]), RegionAssignment("own", "a.pdf", 3, _BOX, ["2A"], ["B"])]
    exam.tasks = [TaskDefinition("1A", "1A", 2.0), TaskDefinition("2A", "2A", 2.0)]
    exam.pdf_annotations = [
        _mark("a2", "a.pdf", 2, "all", task_code="1A", sync_group_id="g"), _mark("b2", "b.pdf", 2, "all", task_code="1A", sync_group_id="g"),
        _mark("a3", "a.pdf", 3, "own", task_code="2A"),
    ]
    exam.unscored_pages = [UnscoredPage("a.pdf", 1)]
    repository = controller._deps.exam_repository
    repository.save_exam(exam)
    return controller, repository.load_exam(exam_file), folder, exam_file


def _apply(controller, exam, edit):
    """``(remap, saved exam)`` of the pending changes ``edit(session)`` makes."""
    session = ScanWorkshopSession(exam.students, folder=Path(exam.folder_path))
    edit(session)
    states = {pdf: session.states[pdf] for pdf in session.changed_pdfs()}
    remap = controller.plan_scan_workshop_apply(exam=exam, states=states)
    return remap, controller.apply_scan_workshop_immediate(exam=exam, states=states, remap=remap)


def _marks(exam) -> dict[str, tuple[str, int, str]]:
    return {mark.annotation_id: (mark.student_pdf, mark.page_number, mark.region_id) for mark in exam.pdf_annotations}


def test_marks_and_own_bereiche_go_along_to_the_other_person_and_strg_z_brings_all_back(mixed_up):
    controller, exam, folder, exam_file = mixed_up

    def edit(session):
        session.position = 3
        session.shift_by(10.0, 0.0)
        session.hand_over("b.pdf")

    remap, saved = _apply(controller, exam, edit)
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2"] and pdf_texts(folder / "b.pdf") == ["B 1", "B 2", "A 3"]
    assert remap.handed_over == ("Anna: Seite 3 → Ben, Seite 3",) and remap.dropped == ()
    assert _marks(saved)["a3"] == ("b.pdf", 3, "own") and saved.pdf_annotations[2].x == 60.0  # moved with the content
    own = next(region for region in saved.regions if region.region_id == "own")
    assert (own.student_pdf, own.page_number, own.box.x0) == ("b.pdf", 3, 20.0)
    assert [(student.pdf_page_count, student.added_pages) for student in saved.students] == [(2, ()), (3, (3,))]
    assert moved_score_lines(exam.students, remap.moved_pages, {"a": {"2A": 1.0}}) == ["Anna: Seite 3 geht an Ben (Aufgabe 2A)"]

    assert controller.undo()
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2", "A 3"] and pdf_texts(folder / "b.pdf") == ["B 1", "B 2"]
    assert _marks(controller._deps.exam_repository.load_exam(exam_file)) == _marks(exam)


def test_swapped_pages_take_their_marks_in_the_shared_bereich_along(mixed_up):
    controller, exam, folder, _exam_file = mixed_up

    def edit(session):
        session.position = 2
        session.hand_over("b.pdf", swap=True)

    remap, saved = _apply(controller, exam, edit)
    assert pdf_texts(folder / "a.pdf") == ["A 1", "B 2", "A 3"] and pdf_texts(folder / "b.pdf") == ["B 1", "A 2"]
    assert _marks(saved)["a2"] == ("b.pdf", 2, "all") and _marks(saved)["b2"] == ("a.pdf", 2, "all")
    assert all(mark.position_detached for mark in saved.pdf_annotations if mark.annotation_id in ("a2", "b2"))
    assert remap.dropped == () and remap.followed == () and next(region for region in saved.regions if region.region_id == "all").page_number == 2
    lines = moved_score_lines(exam.students, remap.moved_pages, {"a": {"1A": 1.0}, "b": {"1A": 2.0}})
    assert lines == ["Anna: Seite 2 geht an Ben (Aufgabe 1A)", "Ben: Seite 2 geht an Anna (Aufgabe 1A)"]


def test_a_page_marked_ohne_bewertung_stays_so_and_a_page_deleted_afterwards_is_gone(mixed_up):
    controller, exam, folder, _exam_file = mixed_up

    def edit(session):
        session.hand_over("b.pdf", swap=True)  # page 1 of both
        session.position = 3
        session.hand_over("b.pdf")
        session.show("b.pdf", session.states["b.pdf"].order[-1])
        session.toggle_delete()

    remap, saved = _apply(controller, exam, edit)
    assert pdf_texts(folder / "b.pdf") == ["A 1", "B 2"]
    assert [(page.student_pdf, page.page_number) for page in saved.unscored_pages] == [("b.pdf", 1)]
    assert any("Symbol „✓“ auf Seite 3 (gelöscht)" in line for line in remap.dropped)
