"""Scan-Werkstatt core: page model (order/rotation/deletion), geometry and PDF output."""

import random
from pathlib import Path

import fitz
import pytest

from korrektor.adapters.gui.scan_workshop_session import ScanWorkshopSession
from korrektor.adapters.gui.scan_workshop_state import PdfEditState
from korrektor.adapters.gui.scan_workshop_texts import page_row
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.page_geometry import PageTransform, normalize_rotation, quarter_turns
from korrektor.core.domain.scan_page_order import MissingPage, grundseiten_first
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoPagePlan
from korrektor.infrastructure.pdf.page_editing import PageEdit, render_edited_page, source_transform, write_edited_pdf


def _student(pdf: str, pages: int, *, stats: bool = False) -> StudentExam:
    return StudentExam(student_id=pdf, display_name=pdf, pdf_filename=pdf, pdf_page_count=pages, stats_report_appended=stats)


def _pdf(path: Path, pages: int) -> Path:
    document = fitz.open()
    for index in range(pages):
        document.new_page(width=595, height=842).insert_text((100, 100), f"P{index + 1}", fontsize=20)
    document.save(path)
    document.close()
    return path


_CM = 72.0 / 2.54


def _texts(path: Path) -> list[str]:
    document = fitz.open(path)
    try:
        return [page.get_text().strip() for page in document]
    finally:
        document.close()


def _word_center(page, word):
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        if text == word:
            return (x0 + x1) / 2, (y0 + y1) / 2
    return None


def test_reorder_only_maps_positions():
    session = ScanWorkshopSession([_student("a.pdf", 3)])
    session.go_page(2)  # position 3 (page 3)
    session.move_page(-1)  # page 3 -> position 2

    state = session.current_state
    assert state.order == [1, 3, 2] and session.position == 2 and session.current_page == 3
    assert state.page_mapping() == {1: 1, 2: 3, 3: 2}
    assert session.changed_pdfs() == ["a.pdf"]


def test_reorder_plus_delete_and_rotation_stay_with_the_original_page():
    session = ScanWorkshopSession([_student("a.pdf", 3)])
    session.go_page(2)
    session.rotate_by(2.0)
    session.move_page(-2)  # page 3 now first, still rotated
    session.go_page(2)  # position 3 = page 2
    session.toggle_delete()

    state = session.current_state
    assert state.order == [3, 1, 2]
    assert state.edit_for(3) == PageEdit(rotation_deg=2.0)
    assert state.edit_for(2).deleted
    assert state.page_mapping() == {1: 2, 2: None, 3: 1}
    assert state.kept_order() == [3, 1]


def test_rotation_normalization_and_quarter_turns():
    assert normalize_rotation(270) == -90 and normalize_rotation(-180) == 180 and normalize_rotation(360) == 0
    assert quarter_turns(92) == 1 and quarter_turns(-90) == 3 and quarter_turns(3.5) == 0
    session = ScanWorkshopSession([_student("a.pdf", 1)])
    session.rotate_quarter(1)
    session.rotate_by(-90)
    assert session.current_state.edits == {}  # back to unchanged


def test_locked_student_cannot_be_edited_and_crosshair_persists():
    session = ScanWorkshopSession([_student("a.pdf", 2), _student("b.pdf", 2, stats=True)])
    session.set_crosshair(0.2, 1.4)
    session.go_student(1)

    assert session.is_current_locked()
    assert not session.rotate_by(2) and not session.toggle_delete() and not session.move_page(1)
    assert session.crosshair == (0.2, 1.0)
    session.go_student(-1)
    assert session.crosshair == (0.2, 1.0)


def test_navigation_keeps_position_where_possible():
    session = ScanWorkshopSession([_student("a.pdf", 4), _student("b.pdf", 2)])
    session.go_page(3)
    session.go_student(1)
    assert session.position == 2
    assert not session.go_student(1) and not session.go_page(1)


def test_transform_rotates_clockwise_around_center_and_swaps_size_on_quarter_turns():
    transform = PageTransform(100.0, 200.0, 90.0)
    assert transform.target_size == (200.0, 100.0)
    assert transform.map_point(50.0, 0.0) == pytest.approx((200.0, 50.0))  # top edge -> right edge
    assert PageTransform(100.0, 200.0, 10.0).map_point(50.0, 100.0) == pytest.approx((50.0, 100.0))


def test_written_pdf_follows_order_and_deletion(tmp_path):
    source = _pdf(tmp_path / "a.pdf", 3)
    target = tmp_path / "out.pdf"

    count = write_edited_pdf(source, [3, 1, 2], {2: PageEdit(deleted=True)}, target)

    assert count == 2 and _texts(target) == ["P3", "P1"]


def test_fine_rotation_keeps_size_scale_and_matches_transform(tmp_path):
    source_path = _pdf(tmp_path / "a.pdf", 1)
    target = tmp_path / "out.pdf"
    write_edited_pdf(source_path, [1], {1: PageEdit(rotation_deg=10.0)}, target)

    source = fitz.open(source_path)
    edited = fitz.open(target)
    try:
        expected = source_transform(source, 1, PageEdit(rotation_deg=10.0)).map_point(*_word_center(source[0], "P1"))
        assert edited[0].rect.width == pytest.approx(595) and edited[0].rect.height == pytest.approx(842)
        assert _word_center(edited[0], "P1") == pytest.approx(expected, abs=1.5)
    finally:
        source.close()
        edited.close()


def test_quarter_turn_swaps_page_size_and_preview_equals_result(tmp_path):
    source_path = _pdf(tmp_path / "a.pdf", 1)
    target = tmp_path / "out.pdf"
    write_edited_pdf(source_path, [1], {1: PageEdit(rotation_deg=90.0)}, target)
    source = fitz.open(source_path)
    edited = fitz.open(target)
    try:
        assert (edited[0].rect.width, edited[0].rect.height) == pytest.approx((842, 595))
        preview = render_edited_page(source, 1, PageEdit(rotation_deg=90.0), zoom=0.5)
        result = edited[0].get_pixmap(matrix=fitz.Matrix(0.5, 0.5), alpha=False)
        assert (preview.width, preview.height) == (result.width, result.height)
        assert preview.samples == result.samples
    finally:
        source.close()
        edited.close()


def test_existing_rotate_flag_is_respected_as_visible_orientation(tmp_path):
    path = tmp_path / "rot.pdf"
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.insert_text((100, 100), "R", fontsize=20)
    page.set_rotation(90)
    document.save(path)
    document.close()
    source = fitz.open(path)
    try:
        transform = source_transform(source, 1, PageEdit(rotation_deg=2.0))
        assert (transform.source_width, transform.source_height) == pytest.approx((842, 595))
    finally:
        source.close()


@pytest.mark.parametrize("page_rotation", [90, 180, 270])
@pytest.mark.parametrize("edit", [PageEdit(offset_x_pt=_CM),PageEdit(rotation_deg=2.0), PageEdit(rotation_deg=-90.0)])
def test_rotate_flag_source_content_follows_the_visible_page(tmp_path, page_rotation, edit):
    """Regression: `show_pdf_page` ignores the source's /Rotate, so edited scan pages turned by it (e.g. 90° + step)."""
    path = tmp_path / "rot.pdf"
    document = fitz.open()
    page = document.new_page(width=842, height=595)
    page.insert_text((100, 100), "R", fontsize=20)
    page.set_rotation(page_rotation)
    document.save(path)
    document.close()
    target = tmp_path / "out.pdf"
    write_edited_pdf(path, [1], {1: edit}, target)
    source, edited = fitz.open(path), fitz.open(target)
    try:
        raw_x, raw_y = _word_center(source[0], "R")  # get_text: unrotated coordinates
        visible = fitz.Point(raw_x, raw_y) * source[0].rotation_matrix
        expected = source_transform(source, 1, edit).map_point(visible.x, visible.y)
        assert _word_center(edited[0], "R") == pytest.approx(expected, abs=1.5)
    finally:
        source.close()
        edited.close()


def test_deleting_every_page_is_rejected(tmp_path):
    source = _pdf(tmp_path / "a.pdf", 1)
    with pytest.raises(ValueError, match="alle Seiten"):
        write_edited_pdf(source, [1], {1: PageEdit(deleted=True)}, tmp_path / "out.pdf")


def test_fresh_state_is_unchanged():
    assert not PdfEditState.fresh(3).is_changed()


def test_shift_is_applied_after_rotation_in_edited_page_coordinates():
    transform = PageTransform(100.0, 200.0, 90.0, offset_x=10.0, offset_y=-5.0)
    assert transform.target_size == (200.0, 100.0)  # a shift never changes the page size
    assert transform.map_point(50.0, 0.0) == pytest.approx((210.0, 45.0))
    assert PageTransform(100.0, 200.0, 0.0, 3.0, 4.0).map_point(1.0, 2.0) == pytest.approx((4.0, 6.0))


@pytest.mark.parametrize("edit", [PageEdit(offset_x_pt=0.5 * _CM), PageEdit(rotation_deg=2.0, offset_y_pt=-_CM), PageEdit(rotation_deg=90.0, offset_x_pt=_CM)])
def test_shifted_content_lands_where_map_point_says_and_preview_equals_result(tmp_path, edit):
    source_path = _pdf(tmp_path / "a.pdf", 1)
    target = tmp_path / "out.pdf"
    write_edited_pdf(source_path, [1], {1: edit}, target)
    source, edited = fitz.open(source_path), fitz.open(target)
    try:
        expected = source_transform(source, 1, edit).map_point(*_word_center(source[0], "P1"))
        assert _word_center(edited[0], "P1") == pytest.approx(expected, abs=1.5)
        preview = render_edited_page(source, 1, edit, zoom=0.5)
        result = edited[0].get_pixmap(matrix=fitz.Matrix(0.5, 0.5), alpha=False)
        assert preview.samples == result.samples
    finally:
        source.close()
        edited.close()


def test_half_centimetre_shift_moves_the_word_by_14_17_points(tmp_path):
    source_path = _pdf(tmp_path / "a.pdf", 1)
    write_edited_pdf(source_path, [1], {1: PageEdit(offset_x_pt=0.5 * _CM)}, tmp_path / "out.pdf")
    source, edited = fitz.open(source_path), fitz.open(tmp_path / "out.pdf")
    try:
        before, after = _word_center(source[0], "P1"), _word_center(edited[0], "P1")
        assert after[0] - before[0] == pytest.approx(14.17, abs=0.05) and after[1] == pytest.approx(before[1], abs=0.05)
    finally:
        source.close()
        edited.close()


def test_order_delete_rotate_and_shift_combine_independently(tmp_path):
    """A2: all four edits at once; deletion/order semantics unchanged, edits stay with the original page."""
    session = ScanWorkshopSession([_student("a.pdf", 3)])
    session.go_page(2)  # page 3
    session.rotate_by(2.0)
    session.shift_by(5.0, -3.0)
    session.move_page(-2)  # page 3 to the front
    session.go_page(2)  # position 3 = page 2
    session.toggle_delete()
    state = session.current_state
    assert state.order == [3, 1, 2] and state.page_mapping() == {1: 2, 2: None, 3: 1}
    assert state.edit_for(3) == PageEdit(rotation_deg=2.0, offset_x_pt=5.0, offset_y_pt=-3.0)

    count = write_edited_pdf(_pdf(tmp_path / "a.pdf", 3), state.order, state.edits, tmp_path / "out.pdf")
    assert count == 2 and _texts(tmp_path / "out.pdf") == ["P3", "P1"]


def test_set_offset_and_reset_to_unchanged():
    session = ScanWorkshopSession([_student("a.pdf", 1)])
    session.shift_by(2.0, 0.0)
    session.set_offset(y_pt=4.0)
    assert session.current_edit == PageEdit(offset_x_pt=2.0, offset_y_pt=4.0) and session.changed_pdfs() == ["a.pdf"]
    session.set_offset(0.0, 0.0)
    assert session.current_state.edits == {} and not session.changed_pdfs()


def test_shift_step_setting_is_clamped():
    from korrektor.infrastructure.repositories.json_app_settings_repository import clamp_scan_shift_step

    assert clamp_scan_shift_step("0,5") == 0.5 and clamp_scan_shift_step(9) == 5.0 and clamp_scan_shift_step(0) == 0.1
    assert clamp_scan_shift_step("abc") == 0.5


# --- Auto-Justierung in the session ------------------------------------------------------

def _plan(order, edits=None, notes=None, slots=None) -> AutoPagePlan:
    return AutoPagePlan(order=order, edits=edits or {}, slot_of=slots or {}, notes=notes or {})


def test_auto_plan_replaces_pending_edits_and_keeps_its_hints_until_discard():
    session = ScanWorkshopSession([_student("a.pdf", 3), _student("b.pdf", 2)])
    session.rotate_by(5.0)  # manual edit, replaced by the suggestion
    changed = session.apply_auto_plan({
        "a.pdf": _plan([2, 1, 3], {3: PageEdit(deleted=True), 1: PageEdit(rotation_deg=1.5)}, {3: "leer", 1: "unsicher"}, {2: 1, 1: 2}),
        "b.pdf": _plan([1, 2]),
    }, 2)
    state = session.states["a.pdf"]
    assert changed == ["a.pdf", "b.pdf"] and state.order == [2, 1, 3]
    assert state.edit_for(1).rotation_deg == 1.5 and state.edit_for(2) == PageEdit() and state.edit_for(3).deleted
    assert session.note_for("a.pdf", 1) == "unsicher" and [session.slot_number("a.pdf", page) for page in (1, 2, 3)] == [2, 1, None]
    assert session.review_count() == 1  # the white page is shown as deleted, no extra check
    assert session.go_first_review() and (session.student_index, session.position) == (0, 2)
    session.discard()
    assert not session.changed_pdfs() and session.review_count() == 0 and session.note_for("a.pdf", 1) == ""


def test_auto_plan_skips_locked_persons_and_refuses_plans_that_lose_a_page():
    session = ScanWorkshopSession([_student("a.pdf", 2), _student("b.pdf", 2, stats=True)])
    assert session.apply_auto_plan({"a.pdf": _plan([2, 1]), "b.pdf": _plan([2, 1])}, 0) == ["a.pdf"]
    assert session.states["b.pdf"].order == [1, 2]
    with pytest.raises(ValueError):
        session.apply_auto_plan({"a.pdf": _plan([1, 1])}, 0)
    assert session.states["a.pdf"].order == [2, 1]  # nothing changed by the refused plan


def test_page_row_shows_grundseite_state_and_hint():
    assert page_row(1, 3, PageEdit(rotation_deg=1.5), 2, "unsicher") == (1, 3, 2, "1.5°", "", "geändert · unsicher")
    assert page_row(4, 4, PageEdit(deleted=True), None, "leer")[5] == "gelöscht"
    assert page_row(4, 4, PageEdit(deleted=True), None, "", copy_of="3")[5] == "gelöscht · Dopplung von 3"
    assert page_row(2, 2, PageEdit(), None, "vermutlich leer")[2:] == ("", "0°", "", "vermutlich leer")


# --- Superseiten-Modus ------------------------------------------------------------------


def _three_persons() -> ScanWorkshopSession:
    return ScanWorkshopSession([_student("a.pdf", 3), _student("b.pdf", 2), _student("c.pdf", 3, stats=True)])


def test_superpage_edits_every_unlocked_person_at_the_position_relative_or_absolute():
    session = _three_persons()
    session.rotate_by(1.0)  # a's own fine correction before switching
    assert session.set_superpage(True) and session.superpage_pdfs() == ["a.pdf", "b.pdf"]  # c is locked
    assert not session.go_student(1) and session.page_count_shown() == 3

    session.rotate_by(2.0)  # relative: each keeps its own correction
    assert [session.states[pdf].edit_for(1).rotation_deg for pdf in ("a.pdf", "b.pdf", "c.pdf")] == [3.0, 2.0, 0.0]
    assert session.target_common(lambda edit: edit.rotation_deg) is None
    session.set_rotation(-1.5)  # the field: absolute for all
    assert session.target_common(lambda edit: edit.rotation_deg) == -1.5
    session.shift_by(10.0, 0.0)
    assert session.target_common(lambda edit: edit.offset_x_pt) == 10.0 and session.states["c.pdf"].edit_for(1) == PageEdit()


def test_superpage_delete_toggles_all_together_and_moving_needs_the_target_everywhere():
    session = _three_persons()
    session.set_superpage(True)
    session.toggle_delete()
    assert all(edit.deleted for edit in session.target_edits())
    session.states["a.pdf"].edits.pop(1)  # mixed state: one restored by hand
    session.toggle_delete()  # not all deleted -> delete all
    assert all(edit.deleted for edit in session.target_edits())
    session.toggle_delete()
    assert not any(edit.deleted for edit in session.target_edits())

    assert session.move_page(1) and session.position == 2
    assert session.states["a.pdf"].order == [2, 1, 3] and session.states["b.pdf"].order == [2, 1]
    assert not session.move_page(1)  # b has no position 3: nothing moves
    assert session.states["a.pdf"].order == [2, 1, 3] and session.position == 2

    assert session.go_page(1) and session.superpage_pdfs() == ["a.pdf"]  # only a has position 3
    assert session.set_superpage(False) is True and session.position == 3  # current person a has 3 pages


def test_superpage_needs_an_unlocked_person():
    session = ScanWorkshopSession([_student("c.pdf", 2, stats=True)])
    assert not session.set_superpage(True) and not session.superpage


# --- Grundseiten gemeinsam bearbeiten ---------------------------------------------------


def _with_slots() -> ScanWorkshopSession:
    """a: GS 1-3 (scanned as 2, 1, 3) + Zusatzblatt; b: without GS 2; c: complete; d: locked."""
    session = ScanWorkshopSession([_student("a.pdf", 4), _student("b.pdf", 2), _student("c.pdf", 3), _student("d.pdf", 3, stats=True)])
    session.apply_auto_plan({
        "a.pdf": _plan([2, 1, 3, 4], {2: PageEdit(rotation_deg=1.0)}, slots={2: 1, 1: 2, 3: 3}),
        "b.pdf": _plan([1, 2], slots={1: 1, 2: 3}),
        "c.pdf": _plan([1, 2, 3], slots={1: 1, 2: 2, 3: 3}),
    }, 3)
    return session


def _numbers(session, pdf):
    return [session.slot_number(pdf, page) for page in session.states[pdf].order]


def test_edits_of_a_grundseite_apply_to_that_grundseite_of_everyone():
    session = _with_slots()
    session.rotate_by(2.0)
    session.shift_by(5.0, 0.0)
    assert [session.states[pdf].edit_for(page) for pdf, page in (("a.pdf", 2), ("b.pdf", 1), ("c.pdf", 1))] == [
        PageEdit(3.0, offset_x_pt=5.0), PageEdit(2.0, offset_x_pt=5.0), PageEdit(2.0, offset_x_pt=5.0)]
    assert not session.states["d.pdf"].is_changed()
    session.toggle_delete()
    assert len(session.target_edits()) == 3 and all(edit.deleted for edit in session.target_edits())
    session.toggle_delete()
    assert not any(edit.deleted for edit in session.target_edits())

    session.position = 4  # Zusatzblatt: only this page
    session.rotate_by(4.0)
    assert session.states["a.pdf"].edit_for(4).rotation_deg == 4.0 and len(session.target_edits()) == 1


def test_field_sets_the_shown_page_and_moves_the_group_by_the_difference():
    session = _with_slots()
    session.set_rotation(1.5)  # shown page a: 1.0 -> 1.5
    session.set_offset(x_pt=3.0)
    assert session.current_edit == PageEdit(1.5, offset_x_pt=3.0)
    assert session.states["c.pdf"].edit_for(1) == PageEdit(0.5, offset_x_pt=3.0)


def test_moving_a_grundseite_moves_it_for_everyone_and_renumbers():
    session = _with_slots()
    session.position = 3  # a: GS 3 past GS 2
    assert session.move_page(-1) and session.position == 2
    assert session.states["a.pdf"].order == [2, 3, 1, 4] and session.states["c.pdf"].order == [1, 3, 2]
    assert session.states["b.pdf"].order == [1, 2]  # has no GS 2: already right
    assert _numbers(session, "a.pdf") == [1, 2, 3, None] and _numbers(session, "c.pdf") == [1, 2, 3] and _numbers(session, "b.pdf") == [1, 2]
    assert session.move_page(1) and session.states["c.pdf"].order == [1, 2, 3] and session.position == 3


def test_an_extra_sheet_never_changes_places_with_a_page_of_the_exam():
    session = _with_slots()
    session.position = 3
    assert session.move_problem(1) == "extra_behind" and not session.move_page(1)
    session.position = 4
    assert session.move_problem(-1) == "extra_behind" and not session.move_page(-1)
    assert session.states["a.pdf"].order == [2, 1, 3, 4] and session.move_problem(1) == "no_target"


def test_extra_sheets_change_places_among_themselves_for_this_person_only():
    session = ScanWorkshopSession([_student("a.pdf", 3), _student("b.pdf", 3)])
    session.apply_auto_plan({pdf: _plan([1, 2, 3], slots={1: 1}) for pdf in ("a.pdf", "b.pdf")}, 1)
    session.position = 3
    assert session.move_page(-1) and session.states["a.pdf"].order == [1, 3, 2] and session.states["b.pdf"].order == [1, 2, 3]


def test_superpage_moves_grundseiten_and_refuses_mixed_positions():
    session = _with_slots()
    session.set_superpage(True)
    assert session.move_problem(1) == "mixed_slots" and not session.move_page(1)  # position 2: GS 2 and (b) GS 3
    session.locked["b.pdf"] = "Test"
    assert session.move_page(1) and session.position == 2
    assert session.states["a.pdf"].order == [1, 2, 3, 4] and _numbers(session, "c.pdf") == [1, 2, 3] and session.states["c.pdf"].order == [2, 1, 3]


def test_locked_person_with_recognised_page_changes_nobody():
    session = _with_slots()
    session.locked["a.pdf"] = "Test"
    assert not session.rotate_by(1.0) and not session.move_page(1) and session.target_edits() == []


def test_grundseiten_survive_applying_with_the_new_page_numbers():
    session = _with_slots()
    session.position = 2
    session.toggle_delete()  # GS 2 deleted for everyone
    fresh = ScanWorkshopSession([_student("a.pdf", 3), _student("b.pdf", 2), _student("c.pdf", 2)])
    fresh.carry_slots_from(session)
    assert fresh.slot_of == {"a.pdf": {1: 1, 2: 3}, "b.pdf": {1: 1, 2: 3}, "c.pdf": {1: 1, 2: 3}}
    fresh.rotate_by(1.0)
    assert fresh.changed_pdfs() == ["a.pdf", "b.pdf", "c.pdf"]


def _order(session, pdf: str) -> list[int | None]:
    """Original pages in order, ``None`` for a gap."""
    return [None if isinstance(page, MissingPage) else page for page in session.states[pdf].order]


def test_an_uncoupled_page_goes_behind_the_exam_pages_and_leaves_a_gap():
    session = _with_slots()
    session.notes["a.pdf"] = {2: "unsicher"}
    assert session.assign_slot(None) is None and session.note_for("a.pdf", 2) == ""
    assert _order(session, "a.pdf") == [None, 1, 3, 2, 4] and _numbers(session, "a.pdf") == [1, 2, 3, None, None]
    assert session.current_page == 2  # the view follows the page
    session.rotate_by(2.0)
    assert session.states["a.pdf"].edit_for(2).rotation_deg == 3.0 and not session.states["c.pdf"].is_changed()

    assert isinstance(session.assign_slot(1), MissingPage)  # back again: it fills its gap
    assert _order(session, "a.pdf") == [2, 1, 3, 4] and session.position == 1


def test_an_extra_sheet_takes_the_place_of_the_page_that_was_that_grundseite():
    session = _with_slots()
    session.position = 4
    assert session.assign_slot(3) == 3
    assert _order(session, "a.pdf") == [2, 1, 4, 3] and _numbers(session, "a.pdf") == [1, 2, 3, None] and session.position == 3
    session.rotate_by(1.0)
    assert session.states["a.pdf"].edit_for(4).rotation_deg == session.states["b.pdf"].edit_for(2).rotation_deg == 1.0


def test_a_page_given_to_another_grundseite_leaves_a_gap_and_moves_nobody_else():
    session = _with_slots()
    session.student_index, session.position = 1, 2  # b: GS 1, GS 3 (no gap entered for GS 2)
    assert session.assign_slot(2) is None
    assert _order(session, "b.pdf") == [1, 2, None] and _numbers(session, "b.pdf") == [1, 2, 3]
    assert session.states["a.pdf"].order == [2, 1, 3, 4]


def test_a_gap_entered_before_an_extra_sheet_goes_to_the_exam_pages():
    session = ScanWorkshopSession([_student("a.pdf", 3)])
    session.apply_auto_plan({"a.pdf": _plan([1, 2, 3], slots={1: 1})}, 2)
    session.position = 3
    assert session.insert_missing() and _order(session, "a.pdf") == [1, None, 2, 3] and _numbers(session, "a.pdf") == [1, 2, None, None]


@pytest.mark.parametrize("seed", range(12))
def test_whatever_is_edited_the_exam_pages_stay_in_front(seed):
    """Random moves, assignments, gaps, deletions, undo and redo: `grundseiten_first` holds for everyone, and no page gets lost."""
    rng, session = random.Random(seed), _with_slots()
    for _step in range(60):
        session.student_index = rng.randrange(3)
        session.position = rng.randint(1, len(session.current_state.order))
        rng.choice([
            lambda: session.move_page(rng.choice([-1, 1])), lambda: session.assign_slot(rng.choice([None, 1, 2, 3])),
            session.insert_missing, session.toggle_delete, session.history.undo, session.history.redo,
        ])()
        for pdf, state in session.states.items():
            slots = session.slot_of.get(pdf, {})
            if pdf != "d.pdf" and session.slot_order:
                assert state.order == grundseiten_first(state.order, slots), pdf
            assert sorted(page for page in state.order if not isinstance(page, MissingPage)) == list(range(1, state.page_count + 1))
            assert len(set(slots.values())) == len(slots) and set(slots) <= set(state.order)


def test_grundseite_cannot_be_assigned_without_auto_correction_locked_or_in_the_superpage():
    assert not ScanWorkshopSession([_student("a.pdf", 1)]).can_assign_slot()
    session = _with_slots()
    session.set_superpage(True)
    assert not session.can_assign_slot() and session.assign_slot(None) is None and session.slot_at("a.pdf", 2) == 1
    session.set_superpage(False)
    session.student_index = 3
    assert not session.can_assign_slot()


def test_urposition_resets_rotation_and_shift_of_the_group_but_not_order_and_deletion():
    session = _with_slots()
    session.rotate_by(2.0)
    session.shift_by(3.0, 4.0)
    session.toggle_delete()
    session.reset_position()
    assert all(edit == PageEdit(deleted=True) for edit in session.target_edits()) and len(session.target_edits()) == 3
    session.toggle_delete()
    assert session.states["c.pdf"].edits == {} and session.states["a.pdf"].order == [2, 1, 3, 4]


def test_a_second_copy_names_its_original_until_it_is_undone_or_discarded():
    session = ScanWorkshopSession([_student("a.pdf", 3)])
    plan = AutoPagePlan(order=[1, 3, 2], edits={2: PageEdit(deleted=True)}, slot_of={}, notes={}, copy_of={2: 1})
    session.apply_auto_plan({"a.pdf": plan}, 0)
    assert session.original_of("a.pdf", 2) == 1 and session.original_of("a.pdf", 1) is None and session.review_count() == 0
    session.history.undo()
    assert session.original_of("a.pdf", 2) is None
    session.history.redo()
    assert session.original_of("a.pdf", 2) == 1
    session.discard()
    assert session.original_of("a.pdf", 2) is None
