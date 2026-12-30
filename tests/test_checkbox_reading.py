"""Ankreuzfelder (Schulpilot Stufe 2.12): the scoring formula and reading crosses from synthetic scans only."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import fitz
import pytest
from PIL import ImageDraw

from stammbuch.checkbox_scoring import ALL_OR_NOTHING, PER_BOX, PER_BOX_PENALTY

from korrektor.core.domain.checkbox_scoring import (
    KIND_CHOICE,
    CHECKED,
    EMPTY,
    UNCLEAR,
    AnswerField,
    answer_fields_of,
    code_points,
    fields_by_code,
    scoring_key,
)
from korrektor.core.domain.model_regions import RegionBox
from korrektor.core.domain.print_layout import STATUS_OK, STATUS_OUTDATED, LayoutError, PrintLayout
from korrektor.infrastructure.imaging.checkbox_detection import read_boxes, read_checkboxes
from tests.scan_fixtures import image_pdf, render_gray, scan_image

_DPI = 200
"""A usual class scan."""
_HALF = Decimal("0.5")
"""The default point step."""


def _box(option: int, correct: bool, *, code: str = "3A", group: int = 0) -> AnswerField:
    x = 100.0 + 70 * option
    return AnswerField("mc", code, None, 7, group, option, correct, 1, RegionBox(x, 200.0, x + 9.7, 215.0))


# -- formula --------------------------------------------------------------------------------

_FIELDS = [_box(0, True), _box(1, False), _box(2, True), _box(3, False)]  # two right, two wrong: one share = 1 P


def _states(*ticked: int) -> dict:
    return {item.key: CHECKED if item.option in ticked else EMPTY for item in _FIELDS}


@pytest.mark.parametrize(
    ("scoring", "ticked", "points"),
    [
        (PER_BOX, (0, 2), "2"),
        (PER_BOX, (0, 1), "1"),  # a wrong cross costs nothing
        (PER_BOX_PENALTY, (0, 1), "0"),  # ... here it takes the share off
        (PER_BOX_PENALTY, (0, 1, 3), "0"),  # never below 0
        (PER_BOX_PENALTY, (0, 2, 1), "1"),
        (ALL_OR_NOTHING, (0, 2), "2"),
        (ALL_OR_NOTHING, (0,), "0"),
        (ALL_OR_NOTHING, (0, 1, 2), "0"),
        (PER_BOX, (), "0"),
    ],
)
def test_the_agreed_formula(scoring, ticked, points):
    assert code_points(scoring, Decimal(2), _FIELDS, _states(*ticked)) == Decimal(points)


def test_shares_are_rounded_to_the_hundredth_and_an_unclear_box_gives_no_points():
    fields = [_box(0, True), _box(1, True), _box(2, True)]
    ticked = {item.key: CHECKED if item.option < 2 else EMPTY for item in fields}
    assert code_points(PER_BOX, Decimal(2), fields, ticked) == Decimal("1.33")
    assert code_points(PER_BOX, Decimal(2), fields, {**ticked, fields[2].key: UNCLEAR}) is None
    assert code_points(PER_BOX, Decimal(2), fields, {fields[0].key: CHECKED}) is None  # a box not read counts as unclear
    assert code_points(PER_BOX, Decimal(2), [_box(0, False)], {(7, 0, 0): CHECKED}) is None  # no right box to score by


def test_scoring_keys_and_fields_from_a_layout():
    assert scoring_key(None) == PER_BOX_PENALTY and scoring_key("per_box") == PER_BOX and scoring_key("halb") is None
    raw = {"kind": "mc", "code": "3a", "part": None, "block": 7, "group": 0, "option": 1, "correct": True, "page": 1, "box": [1, 2, 3, 4]}
    choice = {**raw, "kind": "choice", "code": None, "part": "B", "correct": None}
    layout = PrintLayout(STATUS_OK, pages=((595.0, 842.0),), answer_fields=(raw, choice), template="x/vorlage.pdf")
    fields = answer_fields_of(layout)
    assert [(f.kind, f.code, f.part, f.correct) for f in fields] == [("mc", "3A", None, True), ("choice", None, "B", None)]
    assert list(fields_by_code(fields)) == ["3A"]
    assert answer_fields_of(PrintLayout(STATUS_OUTDATED, "neu exportieren")) == () and answer_fields_of(None) == ()
    with pytest.raises(LayoutError):
        answer_fields_of(PrintLayout(STATUS_OK, pages=((595.0, 842.0),), answer_fields=({**raw, "page": 2},), template="x"))


# -- reading --------------------------------------------------------------------------------


def _template(path: Path) -> Path:
    """One A4 page with five printed boxes (7.7 pt squares in the lower part of their 9.7 × 15 pt cell) and labels."""
    document = fitz.open()
    page = document.new_page(width=595, height=842)
    for option in range(5):
        x = 100.0 + 70 * option
        page.draw_rect(fitz.Rect(x + 1, 206, x + 8.7, 213.8), color=(0, 0, 0), width=0.8)
        page.insert_text((x + 12, 213), f"Antwort {option}", fontsize=9)
    document.save(path)
    document.close()
    return path


def _scan(template: Path, path: Path, *, shift_mm: tuple[float, float] = (0.0, 0.0), tilt_deg: float = 0.0) -> Path:
    """The print with a cross in box 0, a tick in 1, a speck in 2, box 3 filled in, box 4 empty."""
    document = fitz.open(template)
    image = render_gray(document, 1, dpi=_DPI).convert("L")
    document.close()
    draw = ImageDraw.Draw(image)
    px = _DPI / 72
    pen = round(px)  # about 1 pt, a ballpoint

    def at(box: int, x: float, y: float) -> tuple[float, float]:
        """Point ``x`` pt right of box ``box``'s cell edge, at height ``y`` pt, in pixels."""
        return ((100.0 + 70 * box + x) * px, y * px)

    draw.line([at(0, 0.5, 204.5), at(0, 9.5, 215)], fill=20, width=pen)
    draw.line([at(0, 9.5, 204.5), at(0, 0.5, 215)], fill=20, width=pen)
    draw.line([at(1, 1.5, 210), at(1, 4, 213.5), at(1, 10, 203)], fill=30, width=pen)
    draw.point(at(2, 4.8, 210), fill=60)
    draw.rectangle([at(3, 1, 206), at(3, 8.7, 213.8)], fill=40)
    return image_pdf(path, [scan_image(image, shift_mm=shift_mm, tilt_deg=tilt_deg, dpi=_DPI)], dpi=_DPI)


def _fields() -> list[AnswerField]:
    return [AnswerField("mc", "3A", None, 7, 0, option, option == 0, 1, RegionBox(100.0 + 70 * option, 199.0, 109.7 + 70 * option, 214.0)) for option in range(5)]


def _read(tmp_path: Path, **scan) -> dict:
    template = fitz.open(_template(tmp_path / "vorlage.pdf"))
    scanned = fitz.open(_scan(tmp_path / "vorlage.pdf", tmp_path / "a.pdf", **scan))
    try:
        return {key[2]: state for key, state in read_boxes(scanned.load_page(0), template.load_page(0), _fields()).items()}
    finally:
        template.close()
        scanned.close()


def test_cross_and_tick_count_a_speck_does_not_and_a_filled_box_is_for_the_teacher(tmp_path):
    assert _read(tmp_path) == {0: CHECKED, 1: CHECKED, 2: EMPTY, 3: UNCLEAR, 4: EMPTY}


@pytest.mark.parametrize("scan", [{"shift_mm": (0.25, -0.2)}, {"shift_mm": (0.5, 0.4)}, {"shift_mm": (-0.8, 0.6)}, {"tilt_deg": 0.3}], ids=str)
def test_what_an_alignment_leaves_is_found_box_by_box(tmp_path, scan):
    """Up to about 1 mm off or a little tilt: each box finds its printed border and reads as on the exact print."""
    assert _read(tmp_path, **scan) == {0: CHECKED, 1: CHECKED, 2: EMPTY, 3: UNCLEAR, 4: EMPTY}


def test_a_page_that_does_not_lie_on_the_print_is_never_read(tmp_path):
    assert set(_read(tmp_path, shift_mm=(3.0, 0.0)).values()) == {UNCLEAR}


def test_the_run_reads_every_person_and_names_missing_pages(tmp_path):
    template = fitz.open(_template(tmp_path / "vorlage.pdf"))
    scanned = fitz.open(_scan(tmp_path / "vorlage.pdf", tmp_path / "a.pdf"))
    run = read_checkboxes(["anna", "ben"], _fields(), template, lambda student, page: scanned.load_page(0) if student == "anna" else None)
    progress = []
    try:
        while True:
            progress.append(str(next(run)))
    except StopIteration as stop:
        states, missing = stop.value
    finally:
        template.close()
        scanned.close()
    assert progress == ["Kreuze lesen … 50 %", "Kreuze lesen … 100 %"]
    assert list(states) == ["anna"] and states["anna"][(7, 0, 0)] == CHECKED and missing == {"ben": [1]}


# -- plan -----------------------------------------------------------------------------------


def _plan_exam():
    """Anna, Ben, Cem; 1A (2 P) has four boxes (two right), 1B (1 P) one; Cem is "fertig" with 1A."""
    from catalog_fixtures import catalog_data

    from korrektor.core.domain.catalog_link import CatalogLink
    from korrektor.core.domain.model_students import PersonTaskCompletion
    from korrektor.core.domain.models import ExamProject, StudentExam, TaskDefinition, utc_now_iso

    now = utc_now_iso()
    exam = ExamProject(
        exam_id="e", exam_name="Probe", folder_path="unused", created_at=now, updated_at=now, standard_page_count=1,
        students=[StudentExam(student_id=s, display_name=s.title(), pdf_filename=f"{s}.pdf", pdf_page_count=1) for s in ("anna", "ben", "cem")],
        tasks=[TaskDefinition("1A", "1A", 2.0), TaskDefinition("1B", "1B", 1.0)],
    )
    exam.person_task_completions = [PersonTaskCompletion("cem", "1A", True)]
    exam.catalog_link = CatalogLink("probe.kbw", now, catalog_data())
    fields = [_box(option, option in (0, 2), code="1A") for option in range(4)]
    fields += [_box(0, True, code="1B", group=1), _box(1, False, code="2", group=2)]
    fields.append(AnswerField(KIND_CHOICE, None, "B", 9, 0, 0, None, 1, RegionBox(0, 0, 10, 10)))
    return exam, fields


def test_the_plan_writes_new_asks_for_hand_points_names_unclear_and_leaves_finished_alone():
    from korrektor.core.domain.checkbox_reading import plan_read_points

    exam, fields = _plan_exam()
    key = {(f.code, f.option, f.group): f.key for f in fields}
    states = {
        "anna": {**{f.key: EMPTY for f in fields}, key[("1A", 0, 0)]: CHECKED, key[("1A", 2, 0)]: CHECKED, (9, 0, 0): CHECKED},
        "ben": {**{f.key: EMPTY for f in fields}, key[("1A", 1, 0)]: UNCLEAR, key[("1B", 0, 1)]: CHECKED},
        "cem": {f.key: CHECKED for f in fields},
    }
    stored = {"anna": {"1B": 0.0}, "ben": {"1B": 0.5}}
    plan = plan_read_points(exam, exam.catalog_link.catalog, fields, states, {"ben": [2]}, stored, _HALF)
    assert plan.new == (("anna", "1A", Decimal("2.00")), ("cem", "1B", Decimal("1")))
    assert plan.same == 1  # Anna's 1B: nothing ticked = 0, as stored
    assert plan.hand == (("ben", "1B", Decimal("1"), 0.5),)  # never replaced without asking
    assert plan.unclear == {"ben": ["1A"]} and plan.finished == {"cem": ["1A"]}
    assert plan.not_cut == ("2",) and plan.missing_pages == {"ben": [2]} and plan.chosen_parts == {"anna": ["B"], "cem": ["B"]}
    assert plan.off_step == ()


def test_a_share_off_the_point_step_writes_nothing_for_anyone_and_is_named_once():
    """1A: 2 P on three correct boxes = 0,67 P per box, the step is 0,5 (user decision 2026-12-30: never rounded)."""
    from korrektor.core.domain.checkbox_reading import plan_read_points

    exam, fields = _plan_exam()
    fields = [_box(option, option != 3, code="1A") if f.code == "1A" else f for option, f in enumerate(fields)]
    states = {sid: {f.key: CHECKED for f in fields} for sid in ("anna", "ben")}
    plan = plan_read_points(exam, exam.catalog_link.catalog, fields, states, {}, {}, _HALF)
    assert plan.off_step == (("1A", Decimal("2"), 3),)
    assert all(code != "1A" for _sid, code, _points in plan.new) and plan.unclear == {}
    assert plan_read_points(exam, exam.catalog_link.catalog, fields, states, {}, {}, Decimal("0.1")).off_step == (("1A", Decimal("2"), 3),)


def test_the_texts_name_people_and_say_nothing_when_all_went_well():
    from korrektor.adapters.gui.checkbox_reading_texts import hand_points_question, reading_message, reading_status
    from korrektor.core.domain.checkbox_reading import ReadPlan

    names = {"a": "Anna", "b": "Ben"}
    assert reading_message(ReadPlan(), names, _HALF) == ""
    plan = ReadPlan(hand=(("b", "1A", Decimal("2"), 1.5),), unclear={"a": ["1B", "2"]}, missing_pages={"b": [2]}, chosen_parts={"a": ["B"]})
    assert "• Ben 1A: 1,5 → 2 P" in hand_points_question(plan, names)
    message = reading_message(plan, names, _HALF)
    assert "• Anna: 1B, 2" in message and "• Ben: Seite 2" in message and "Gewählter Wahlteil:\n• Anna: B" in message
    assert reading_status(3, plan) == "Kreuze lesen: 3 Punktwert(e) übernommen, 2 zu prüfen – „Fertig“ setzt du selbst"
    off = reading_message(ReadPlan(off_step=(("1A", Decimal("2"), 3),)), names, _HALF)
    assert "kleinsten Punkteschritt 0,5 P" in off and "• 1A: 2 P auf 3 richtige Kästchen = 0,67 P je Kreuz" in off
