""""Kreuze lesen": from the read check boxes to what is written, asked and named (pure; Schulpilot Stufe 2.12).

`plan_read_points` takes what reading found (`infrastructure/imaging/checkbox_detection`)
and decides per person and code, following the rules of the plan:

* points only for codes the exam has as a task (the Zuschnitt made them; their
  maximum is this exam's), whose catalog entry names a known scoring
  (`checkbox_scoring.scoring_key`), and when every box of the code was read clearly
  (`checkbox_scoring.code_points`);
* never for a person who is "fertig" with the code: that is locked, as everywhere;
* a stored value that is the same stays (nothing to write), a stored value that
  differs is **hand points** - never replaced silently, the caller asks once for all
  (`ReadPlan.hand`);
* unclear codes get nothing and are named ("zu prüfen"): the person stays unscored
  and not "fertig", so the teacher's normal round reaches them;
* a code whose share does not fit the user's point step (2 P on 3 correct boxes =
  0,67 P per box, step 0,5; `stammbuch.share_fits`) gets nothing for anyone and is
  named once: the exam needs other points (Blattwerk warns already while writing), a
  rounded value would score differently than written (user decision 2026-12-30);
* pages a scan lacks are named, a chosen exam part is told (choice boxes).

"Fertig" is never set by reading.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from korrektor.core.domain.checkbox_scoring import CHECKED, KIND_CHOICE, AnswerField, FieldKey, code_points, correct_count, fields_by_code, scoring_key
from korrektor.core.domain.grading_catalog import GradingCatalog
from korrektor.core.domain.models import ExamProject
from stammbuch.checkbox_scoring import share_fits

ReadPoints = tuple[str, str, Decimal]
"""``(student_id, code, points)``."""


@dataclass(frozen=True)
class ReadPlan:
    """What one reading means for the exam (see the module docstring).

    Attributes:
        new: Points for codes without a stored value.
        hand: Points for codes whose stored value differs, with that value: ``(student_id, code, points, stored)``.
        same: How many read values equal the stored one (nothing to write).
        unclear: Per person the codes with a box to look at.
        finished: Per person the codes left alone because the person is "fertig" with them.
        missing_pages: Per person the pages of the print with boxes their scan lacks.
        not_cut: Codes with boxes the exam has no task for yet (Zuschnitt).
        unknown_scoring: Codes whose catalog entry names a scoring the Korrektor does not know.
        chosen_parts: Per person the exam parts whose choice box is ticked.
        off_step: Codes left out because their share does not fit the point step, with
            their points and correct boxes: ``(code, max_points, correct_boxes)``.
    """

    new: tuple[ReadPoints, ...] = ()
    hand: tuple[tuple[str, str, Decimal, float], ...] = ()
    same: int = 0
    unclear: dict[str, list[str]] = field(default_factory=dict)
    finished: dict[str, list[str]] = field(default_factory=dict)
    missing_pages: dict[str, list[int]] = field(default_factory=dict)
    not_cut: tuple[str, ...] = ()
    unknown_scoring: tuple[str, ...] = ()
    chosen_parts: dict[str, list[str]] = field(default_factory=dict)
    off_step: tuple[tuple[str, Decimal, int], ...] = ()


def plan_read_points(
    exam: ExamProject,
    catalog: GradingCatalog,
    fields: Sequence[AnswerField],
    states: Mapping[str, Mapping[FieldKey, str]],
    missing_pages: Mapping[str, list[int]],
    stored: Mapping[str, Mapping[str, float]],
    step: Decimal,
) -> ReadPlan:
    """Decide what reading the boxes means (rules in the module docstring).

    Args:
        exam: The open exam (tasks, persons, "fertig").
        catalog: Its catalog (scoring per code).
        fields: Every box of the print.
        states: Per person the state of every box read on their pages.
        missing_pages: Per person the pages their scan lacks.
        stored: The stored points per person and code (`ScoreRepository.load_scores`).
        step: The user's smallest point step (`stammbuch.point_step_of`).
    """
    tasks = {task.code: task for task in exam.tasks}
    finished = {(item.student_id, item.task_code) for item in exam.person_task_completions if item.is_finished}
    by_code = fields_by_code(fields)
    not_cut = tuple(code for code in by_code if code not in tasks)
    scorings = {code: scoring_key(entry.scoring if (entry := catalog.task(code)) is not None else None) for code in by_code}
    unknown = tuple(code for code, key in scorings.items() if key is None and code in tasks)
    worth = {code: Decimal(str(tasks[code].max_points)) for code in by_code if code in tasks}
    off_step = tuple(
        (code, worth[code], correct_count(boxes))
        for code, boxes in by_code.items()
        if code in worth and scorings[code] is not None and not share_fits(scorings[code], worth[code], correct_count(boxes), step)
    )
    skipped = set(not_cut) | {code for code, _worth, _count in off_step}
    new, hand, same = [], [], 0
    unclear: dict[str, list[str]] = {}
    left: dict[str, list[str]] = {}
    for student in exam.students:
        sid = student.student_id
        seen = states.get(sid)
        if seen is None:
            continue
        for code, boxes in by_code.items():
            if code in skipped or scorings[code] is None or not any(box.key in seen for box in boxes):
                continue
            if (sid, code) in finished:
                left.setdefault(sid, []).append(code)
                continue
            points = code_points(scorings[code], worth[code], boxes, seen)
            if points is None:
                unclear.setdefault(sid, []).append(code)
            elif (before := stored.get(sid, {}).get(code)) is None:
                new.append((sid, code, points))
            elif Decimal(str(before)).quantize(Decimal("0.01")) == points:
                same += 1
            else:
                hand.append((sid, code, points, before))
    parts = {
        sid: [box.part for box in fields if box.kind == KIND_CHOICE and box.part and seen.get(box.key) == CHECKED]
        for sid, seen in states.items()
    }
    return ReadPlan(
        tuple(new), tuple(hand), same, unclear, left, {sid: list(pages) for sid, pages in missing_pages.items() if pages},
        not_cut, unknown, {sid: chosen for sid, chosen in parts.items() if chosen}, off_step,
    )
