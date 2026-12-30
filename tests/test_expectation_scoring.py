"""Abhakeliste: points from ticks (shared, best path, capped options, deductions, clamp), contract check, controller."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from catalog_fixtures import catalog_data
from test_upsert_region_immediate import _reload, _setup, dialogs  # noqa: F401 - fixture

from korrektor.adapters.gui import ui_intent_controller_checklist as checklist_module
from korrektor.adapters.gui.ui_intent_controller_checklist import BulkTickResult
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.grading_catalog import catalog_from_dict
from korrektor.core.domain.expectation_scoring import awarded, checklist_problem, is_counted, max_count, with_count
from korrektor.core.domain.models import SCORING_CHECKLIST, SCORING_POINTS, StudentExam, TaskDefinition


def _task(code):
    return catalog_from_dict(catalog_data()).task(code)


def test_shared_plus_best_path_minus_deduction_clamped():
    task = _task("1B")  # 0: shared 1 · 1: path a 2 · 2, 3: path b 1+1 · 4: deduction -0.5
    assert awarded(task.expectations, [], 3) == 0
    assert awarded(task.expectations, [0, 1], 3) == Decimal("3")
    assert awarded(task.expectations, [0, 1, 2], 3) == Decimal("3")  # only the best path counts
    assert awarded(task.expectations, [2, 3], 3) == Decimal("2")
    assert awarded(task.expectations, [0, 4], 3) == Decimal("0.5")
    assert awarded(task.expectations, [4], 3) == 0  # never below 0
    assert awarded(task.expectations, [0, 1], 2) == Decimal("2")  # never above the exam's maximum


def test_deductions_count_per_mistake_except_the_lernhilfe(monkeypatch):
    task = _task("1B")  # 4: deduction -0.5 (counted), task 3 P
    deduction = next(item for item in task.expectations if item.index == 4)
    assert is_counted(deduction) and max_count(deduction, 3) == 6
    assert awarded(task.expectations, [0, 1, 4, 4], 3) == Decimal("2")  # 3 - 2 x 0.5
    assert awarded(task.expectations, [0, 0, 1], 3) == Decimal("3")  # a positive tick counts once
    assert not is_counted(replace(deduction, kind="lernhilfe"))
    assert awarded([replace(deduction, kind="lernhilfe"), *task.expectations[:2]], [0, 1, 4, 4], 3) == Decimal("2.5")
    assert not is_counted(task.expectations[0])
    assert with_count([0, 4, 4, 1], 4, 3) == [0, 1, 4, 4, 4] and with_count([4, 4], 4, 0) == []


def test_options_count_up_to_their_cap():
    task = _task("2")  # three options of 1 P, together at most 2 P
    assert awarded(task.expectations, [0], 2) == 1
    assert awarded(task.expectations, [0, 1, 2], 2) == 2


def test_contract_check_names_why_the_list_is_off():
    assert checklist_problem(_task("1B"), 3.0) is None
    assert checklist_problem(_task("1B"), 4.0) == "1B hat in dieser Klausur 4 P, in Blattwerk 3 P."
    raw = catalog_data()
    raw["tasks"][0]["points"] = "3"
    assert "ergeben 2 P, die Aufgabe hat 3 P" in checklist_problem(catalog_from_dict(raw).task("1A"), 3.0)
    raw["tasks"][0]["expectations"] = []
    assert checklist_problem(catalog_from_dict(raw).task("1A"), 3.0) == "Für 1A gibt es keine Erwartungen mit Punkten."


@pytest.fixture
def linked(tmp_path, dialogs):  # noqa: F811
    """Controller and exam with tasks 1A (2 P) and 1B (3 P) in region A, linked to the catalog."""
    controller, exam = _setup(tmp_path)
    exam.tasks = [TaskDefinition(code="1A", name="1A", max_points=2.0), TaskDefinition(code="1B", name="1B", max_points=3.0)]
    exam.regions[0].task_codes = ["1A", "1B"]
    exam.catalog_link = CatalogLink("probe.kbw", "t", catalog_data())
    controller._deps.exam_repository.save_exam(exam)
    return controller, _reload(controller)


def _points(controller, exam, code="1B"):
    return controller.load_saved_points(exam=exam, student_id="alice", task_code=code)


def test_a_tick_writes_ticks_and_points_as_one_undo_step(linked):
    controller, exam = linked
    exam = controller.toggle_expectation_immediate(exam=exam, student_id="alice", task_code="1b", index=1)
    exam = controller.toggle_expectation_immediate(exam=exam, student_id="alice", task_code="1B", index=0)
    assert exam.expectation_ticks == {"alice": {"1B": [0, 1]}} and _points(controller, exam) == "3.00"

    assert controller.undo()
    exam = _reload(controller)
    assert exam.expectation_ticks == {"alice": {"1B": [1]}} and _points(controller, exam) == "2.00"
    assert controller.redo()
    exam = _reload(controller)
    assert exam.expectation_ticks == {"alice": {"1B": [0, 1]}} and _points(controller, exam) == "3.00"

    exam = controller.toggle_expectation_immediate(exam=exam, student_id="alice", task_code="1B", index=0)
    exam = controller.toggle_expectation_immediate(exam=exam, student_id="alice", task_code="1B", index=1)
    assert exam.expectation_ticks == {"alice": {"1B": []}} and _points(controller, exam) == "0.00"  # deliberately 0


def test_points_by_hand_drop_the_ticks_in_the_same_undo_step(linked):
    controller, exam = linked
    exam = controller.toggle_expectation_immediate(exam=exam, student_id="alice", task_code="1B", index=1)
    assert controller.save_score_immediate(exam=exam, student_id="alice", task_code="1B", points_text="2", max_points_text="3")
    assert _reload(controller).expectation_ticks == {"alice": {"1B": [1]}}  # same value: ticks stay

    assert controller.save_score_immediate(exam=exam, student_id="alice", task_code="1B", points_text="2,5", max_points_text="3")
    assert _reload(controller).expectation_ticks == {} and "verworfen" in controller._app.status_messages[-1]
    assert controller.undo()
    exam = _reload(controller)
    assert exam.expectation_ticks == {"alice": {"1B": [1]}} and _points(controller, exam) == "2.00"


def test_one_expectation_for_several_people_is_one_undo_step_and_skips_points_by_hand(linked):
    controller, exam = linked
    exam.students.append(StudentExam(student_id="cleo", display_name="Cleo", pdf_filename="Cleo.pdf", pdf_page_count=1))
    controller._deps.exam_repository.save_exam(exam)
    exam = controller.toggle_expectation_immediate(exam=_reload(controller), student_id="alice", task_code="1B", index=1)
    assert controller.save_score_immediate(exam=exam, student_id="cleo", task_code="1B", points_text="1,5", max_points_text="3")

    exam, result = controller.set_expectation_for_persons_immediate(
        exam=_reload(controller), student_ids=["alice", "bob", "cleo"], task_code="1B", index=1, ticked=True
    )
    assert result == BulkTickResult(changed=1, skipped_hand_points=1)  # alice had it, cleo typed by hand
    assert exam.expectation_ticks == {"alice": {"1B": [1]}, "bob": {"1B": [1]}}
    assert _points(controller, exam) == "2.00" and controller.load_saved_points(exam=exam, student_id="cleo", task_code="1B") == "1.50"
    assert controller.load_saved_points(exam=exam, student_id="bob", task_code="1B") == "2.00"
    assert controller.undo_label() == "Erwartung abgehakt („Mathe“, Bob, 1B)"

    exam, result = controller.set_expectation_for_persons_immediate(
        exam=exam, student_ids=["alice", "bob", "cleo"], task_code="1B", index=1, ticked=False
    )
    assert result == BulkTickResult(changed=2, skipped_hand_points=0)
    assert exam.expectation_ticks == {"alice": {"1B": []}, "bob": {"1B": []}}
    assert controller.load_saved_points(exam=exam, student_id="bob", task_code="1B") == "0.00"

    assert controller.undo() and controller.undo()  # both bulk steps
    exam = _reload(controller)
    assert exam.expectation_ticks == {"alice": {"1B": [1]}}
    assert controller.load_saved_points(exam=exam, student_id="bob", task_code="1B") is None  # unscored again
    label = controller.undo_label()

    unchanged, result = controller.set_expectation_for_persons_immediate(
        exam=exam, student_ids=["alice"], task_code="1B", index=1, ticked=True
    )
    assert unchanged is exam and result.changed == 0 and controller.undo_label() == label  # no undo step


def test_a_counted_deduction_is_stored_once_per_mistake_and_bounded(linked, monkeypatch):
    controller, exam = linked
    exam = controller.toggle_expectation_immediate(exam=exam, student_id="alice", task_code="1B", index=0)
    exam = controller.toggle_expectation_immediate(exam=exam, student_id="alice", task_code="1B", index=1)
    exam = controller.set_expectation_count_immediate(exam=exam, student_id="alice", task_code="1B", index=4, count=3)
    assert exam.expectation_ticks == {"alice": {"1B": [0, 1, 4, 4, 4]}} and _points(controller, exam) == "1.50"
    assert controller.undo_label() == "Abzug 3× gezählt („Mathe“, Alice, 1B)"
    exam = controller.toggle_expectation_immediate(exam=exam, student_id="alice", task_code="1B", index=4)  # untick: all gone
    assert exam.expectation_ticks == {"alice": {"1B": [0, 1]}}

    shown = []
    monkeypatch.setattr(checklist_module.messagebox, "showerror", lambda title, text, **_: shown.append(text))
    assert controller.set_expectation_count_immediate(exam=exam, student_id="alice", task_code="1B", index=4, count=7) is None
    assert controller.set_expectation_count_immediate(exam=exam, student_id="alice", task_code="1B", index=0, count=2) is None
    assert len(shown) == 2 and _reload(controller).expectation_ticks == {"alice": {"1B": [0, 1]}}


def test_several_people_with_an_unknown_person_change_nothing(linked, monkeypatch):
    controller, exam = linked
    shown = []
    monkeypatch.setattr(checklist_module.messagebox, "showerror", lambda title, text, **_: shown.append(text))
    updated, result = controller.set_expectation_for_persons_immediate(
        exam=exam, student_ids=["alice", "nobody"], task_code="1B", index=1, ticked=True
    )
    assert updated is None and result.changed == 0 and shown and _reload(controller).expectation_ticks == {}


def test_mode_is_stored_per_exam_and_refusals_change_nothing(linked, monkeypatch):
    controller, exam = linked
    exam = controller.set_scoring_mode_immediate(exam=exam, mode=SCORING_CHECKLIST)
    assert _reload(controller).scoring_mode == SCORING_CHECKLIST
    assert controller.undo() and _reload(controller).scoring_mode == SCORING_POINTS

    exam = _reload(controller)
    exam.tasks[1].max_points = 4.0  # Zuschnitt value deviates from the kbw: no Abhakeliste for 1B
    controller._deps.exam_repository.save_exam(exam)
    shown = []
    monkeypatch.setattr(checklist_module.messagebox, "showinfo", lambda title, text, **_: shown.append(text))
    assert controller.toggle_expectation_immediate(exam=_reload(controller), student_id="alice", task_code="1B", index=0) is None
    assert shown == ["1B hat in dieser Klausur 4 P, in Blattwerk 3 P."] and _reload(controller).expectation_ticks == {}
