"""Scan-Werkstatt with pages missing in the scan: entering, moving, filling and applying gaps (Tk-free)."""

from __future__ import annotations

from korrektor.adapters.gui.scan_workshop_session import ScanWorkshopSession
from korrektor.adapters.gui.scan_workshop_state import PdfEditState
from korrektor.adapters.gui.scan_workshop_texts import page_row, slot_assigned_text, superpage_row
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.scan_page_order import MissingPage
from korrektor.infrastructure.imaging.scan_autocorrect import AutoPagePlan
from korrektor.infrastructure.pdf.page_editing import PageEdit


def _session(*counts: int, missing: dict[int, tuple[int, ...]] | None = None, locked: tuple[int, ...] = ()) -> ScanWorkshopSession:
    """Persons ``p0.pdf``, ``p1.pdf`` ... with the given page counts and gaps."""
    return ScanWorkshopSession([
        StudentExam(f"p{i}", f"P{i}", f"p{i}.pdf", count, stats_report_appended=i in locked, missing_pages=(missing or {}).get(i, ()))
        for i, count in enumerate(counts)
    ])


def _shown(session, pdf: str) -> list[int | None]:
    """Order of a person with gaps as ``None``."""
    return [None if isinstance(page, MissingPage) else page for page in session.states[pdf].order]


def _with_slots(*orders: list[int], count: int = 3) -> ScanWorkshopSession:
    """Session after an Auto-Korrektur: person i has Grundseiten ``orders[i]`` on pages 1, 2, ..."""
    session = _session(*(len(order) for order in orders))
    session.apply_auto_plan(
        {f"p{i}.pdf": AutoPagePlan(list(range(1, len(slots) + 1)), {}, dict(enumerate(slots, start=1)), {}, []) for i, slots in enumerate(orders)}, count
    )
    return session


def test_known_gaps_are_shown_at_their_place_and_count_as_unchanged():
    session = _session(2, missing={0: (2,)})
    assert _shown(session, "p0.pdf") == [1, None, 2] and session.changed_pdfs() == []
    assert session.states["p0.pdf"].page_mapping() == {1: 1, 2: 3}
    session.go_page(1)
    assert session.shows_missing_page()


def test_insert_puts_a_gap_before_the_shown_page_and_entf_takes_it_out_again():
    session = _session(2, 3)
    session.go_page(1)
    assert session.insert_missing()
    state = session.current_state
    assert _shown(session, "p0.pdf") == [1, None, 2] and session.position == 2 and session.shows_missing_page()
    assert state.page_mapping() == {1: 1, 2: 3} and state.missing_places() == (2,)
    assert session.changed_pdfs() == ["p0.pdf"]

    assert session.toggle_delete()
    assert _shown(session, "p0.pdf") == [1, 2] and session.changed_pdfs() == []


def test_a_gap_can_move_to_the_end_and_nothing_can_be_turned_on_it():
    session = _session(2)
    session.go_page(1)
    session.insert_missing()
    assert not session.rotate_by(2.0) and not session.set_offset(1.0) and session.target_edits() == []
    assert session.move_page(1) and session.position == 3
    assert _shown(session, "p0.pdf") == [1, 2, None] and session.current_state.missing_places() == (3,)


def test_gaps_are_refused_for_locked_persons_and_in_the_superpage():
    session = _session(2, 2, locked=(0,))
    assert not session.insert_missing()
    session.go_student(1)
    session.set_superpage(True)
    assert not session.insert_missing()


def test_the_superpage_shows_only_real_pages_and_entf_removes_a_place_nobody_has():
    session = _session(1, 2, missing={0: (1, 3), 1: (3,)})
    session.set_superpage(True)
    assert session.superpage_pages() == [("p1.pdf", 1)] and not session.shows_missing_page()
    assert session.rotate_by(1.0) and session.states["p0.pdf"].edits == {}
    assert session.superpage_pages(2) == [("p0.pdf", 1), ("p1.pdf", 2)]

    session.go_page(2)
    assert session.shows_missing_page() and session.toggle_delete()
    assert _shown(session, "p0.pdf") == [None, 1] and _shown(session, "p1.pdf") == [1, 2]


def test_an_entered_gap_gets_the_grundseite_that_is_missing_there():
    session = _with_slots([1, 2, 3, 4], [1, 4], count=4)
    session.go_student(1)
    session.go_page(1)
    session.insert_missing()  # directly before GS 4
    session.insert_missing()  # before that gap
    assert [session.slot_number("p1.pdf", page) for page in session.states["p1.pdf"].order] == [1, 2, 3, 4]
    session.insert_missing()  # nothing left between 1 and 2
    assert session.slot_number("p1.pdf", session.current_page) is None


def test_moving_a_grundseite_moves_the_gaps_too():
    session = _with_slots([1, 2, 3], [1, 3])
    session.go_student(1)
    session.go_page(1)
    session.insert_missing()
    session.go_student(-1)
    session.show("p0.pdf", 3)
    assert session.move_page(-1)  # GS 3 before GS 2 for everyone
    assert _shown(session, "p0.pdf") == [1, 3, 2] and _shown(session, "p1.pdf") == [1, 2, None]


def test_deleting_a_grundseite_drops_its_gaps_as_well():
    session = _with_slots([1, 2, 3], [1, 3])
    session.go_student(1)
    session.go_page(1)
    session.insert_missing()
    session.show("p0.pdf", 2)
    assert session.toggle_delete()
    assert session.states["p1.pdf"].missing_places() == () and session.states["p1.pdf"].page_mapping() == {1: 1, 2: 2}
    assert session.toggle_delete()  # restore
    assert session.states["p1.pdf"].missing_places() == (2,)


def test_giving_a_nachscan_its_grundseite_fills_the_gap():
    session = _with_slots([1, 2, 3], [1, 3])
    session.go_student(1)
    session.go_page(1)
    session.insert_missing()
    state = session.states["p1.pdf"]
    state.initial = (*state.initial, 3)  # a page appended by a Nachscan, not recognised yet
    state.order.append(3)
    session.show("p1.pdf", 3)

    filled = session.assign_slot(2)

    assert isinstance(filled, MissingPage) and "füllt dort die Lücke" in slot_assigned_text(2, filled)
    assert _shown(session, "p1.pdf") == [1, 3, 2] and session.position == 2
    assert [session.slot_number("p1.pdf", page) for page in state.order] == [1, 2, 3]


def test_grundseiten_of_pages_and_gaps_survive_applying():
    applied = _with_slots([1, 2, 3], [1, 3])
    applied.go_student(1)
    applied.go_page(1)
    applied.insert_missing()
    session = _session(3, 2, missing={1: (2,)})
    session.carry_slots_from(applied)
    assert [session.slot_number("p1.pdf", page) for page in session.states["p1.pdf"].order] == [1, 2, 3]


def test_discard_brings_the_saved_gaps_back():
    session = _session(2, missing={0: (1,)})
    session.toggle_delete()
    assert _shown(session, "p0.pdf") == [1, 2]
    session.discard()
    assert _shown(session, "p0.pdf") == [None, 1, 2] and session.changed_pdfs() == []


def test_list_rows_name_gaps():
    assert page_row(2, MissingPage(1), PageEdit(), 2, "") == (2, "–", 2, "", "", "fehlt im Scan")
    assert page_row(2, MissingPage(1), PageEdit(deleted=True), None, "")[5] == "gelöscht"
    assert superpage_row(2, [PageEdit()], [None], [""], 2)[1::4] == ("1×", "2 fehlen")
    assert superpage_row(2, [], [], [], 1)[5] == "1 fehlt"


def test_fresh_state_numbers_only_real_pages():
    state = PdfEditState.fresh(2, (1, 4))
    assert [page for page in state.order if not isinstance(page, MissingPage)] == [1, 2] and state.page_count == 2
    assert state.missing_places() == (1, 4)
