"""Supersymbol-Filter: "Nach" - Punkte oder eine Erwartung der Abhakeliste, und die passende Bedingung.

Aus `main_window_supersymbol.py` ausgelagert (Dateigroessen-Regel), wie
`main_window_supersymbol_scope.py`. Rows built here, below "Aufgabe(n)":

* ``Nach [Punkte / 1. … / 2. …]`` - only while the Abhakeliste scores the
  current task and the scope is that single task (an expectation belongs to
  one code; GRENZE in `score_filter`). Otherwise the row is hidden and the
  criterion is "Punkte", so the filter looks as before.
* the condition, whose widgets follow the criterion (shown/hidden, never
  rebuilt): ``Punkte [Op] [Wert]``; for a box ``[abgehakt / nicht abgehakt]``;
  for a deduction per mistake (`is_counted`) ``[Op] [Anzahl] mal``.

All three end in one comparison of one value per person
(`score_filter.filter_matching_student_ids`), built by `_supersymbol_condition`.
"""

from __future__ import annotations

from korrektor.adapters.gui.blattwerk_texts import expectation_choice_label
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.main_window_constants import (
    SUPERSYMBOL_OPERATOR_BY_LABEL,
    SUPERSYMBOL_OPERATOR_LABELS,
    SUPERSYMBOL_POINTS_CRITERION_LABEL,
    SUPERSYMBOL_TICK_STATE_BY_LABEL,
)
from korrektor.core.domain.blattwerk_catalog import Expectation
from korrektor.core.domain.expectation_horizon import numbered
from korrektor.core.domain.expectation_scoring import is_counted
from korrektor.core.domain.score_filter import FilterOperator, compute_student_value, tick_count_values
from korrektor.core.domain.task_regions import absent_tasks

from bw_gui.runtime import on_combobox_select, ui, widgets

POINTS, TICK, COUNT = "points", "tick", "count"
Condition = tuple[dict[str, float | None], FilterOperator, float]


def _whole_number(text: str) -> int | None:
    """``text`` as a whole number >= 0 (how many mistakes), or ``None``."""
    try:
        number = int(text)
    except ValueError:
        return None
    return number if number >= 0 else None


class MainWindowSupersymbolCriterionMixin:
    def _build_supersymbol_condition_rows(self, parent) -> None:
        """Create the (hidden) "Nach" row and the condition row below it; the criterion starts at "Punkte"."""
        self._supersymbol_criterion_options: dict[str, tuple[str, Expectation] | None] = {SUPERSYMBOL_POINTS_CRITERION_LABEL: None}
        row = widgets.Frame(parent, style="Surface.TFrame")
        row.pack(fill=ui.X, pady=(4, 0))
        widgets.Label(row, text="Nach", style="Muted.TLabel").pack(side=ui.LEFT)
        self._supersymbol_criterion_var = ui.StringVar(value=SUPERSYMBOL_POINTS_CRITERION_LABEL)
        combo = widgets.Combobox(row, textvariable=self._supersymbol_criterion_var, state="readonly", width=26, values=())
        combo.pack(side=ui.LEFT, padx=(8, 0))
        on_combobox_select(combo, lambda _event: self._apply_supersymbol_criterion(prefill=True))
        self._attach_hover_help(combo, label="Punkte oder eine Erwartung der Abhakeliste (nur für eine einzelne Teilaufgabe)")
        self._supersymbol_criterion_combo, self._supersymbol_criterion_row = combo, row

        condition = widgets.Frame(parent, style="Surface.TFrame")
        condition.pack(fill=ui.X, pady=(4, 0))
        self._supersymbol_condition_row = condition
        self._supersymbol_operator_var = ui.StringVar(value=SUPERSYMBOL_OPERATOR_LABELS[0])
        self._supersymbol_value_var = ui.StringVar(value="")
        self._supersymbol_tick_state_var = ui.StringVar(value=next(iter(SUPERSYMBOL_TICK_STATE_BY_LABEL)))
        self._supersymbol_condition_parts = {
            "points_label": widgets.Label(condition, text="Punkte", style="Muted.TLabel"),
            "operator": widgets.Combobox(
                condition, textvariable=self._supersymbol_operator_var, state="readonly", width=4, values=SUPERSYMBOL_OPERATOR_LABELS
            ),
            "value": widgets.Entry(condition, textvariable=self._supersymbol_value_var, width=8),
            "times_label": widgets.Label(condition, text="mal", style="Muted.TLabel"),
            "tick_state": widgets.Combobox(
                condition, textvariable=self._supersymbol_tick_state_var, state="readonly", width=16,
                values=tuple(SUPERSYMBOL_TICK_STATE_BY_LABEL),
            ),
        }
        row.pack_forget()
        self._show_supersymbol_condition(POINTS)

    def _refresh_supersymbol_criterion_choices(self, *, prefill: bool) -> None:
        """Offer "Punkte" and the current task's expectations (`_supersymbol_expectation_options`); show "Nach" only if there are some.

        A still offered choice is kept; otherwise the criterion goes back to
        "Punkte" and the condition is prefilled. ``prefill`` prefills anyway
        (scope or task changed, so the old value means nothing any more);
        without it (mode switch, Strg+Z, reload) a typed value survives.
        """
        options: dict[str, tuple[str, Expectation] | None] = {SUPERSYMBOL_POINTS_CRITERION_LABEL: None}
        options.update(self._supersymbol_expectation_options())
        self._supersymbol_criterion_options = options
        self._supersymbol_criterion_combo["values"] = tuple(options)
        if len(options) > 1:
            self._supersymbol_criterion_row.pack(fill=ui.X, pady=(4, 0), before=self._supersymbol_condition_row)
        else:
            self._supersymbol_criterion_row.pack_forget()
        if self._supersymbol_criterion_var.get() not in options:
            self._supersymbol_criterion_var.set(SUPERSYMBOL_POINTS_CRITERION_LABEL)
            prefill = True
        self._apply_supersymbol_criterion(prefill=prefill)

    def _supersymbol_expectation_options(self) -> dict[str, tuple[str, Expectation]]:
        """``{label: (code, expectation)}`` of every numbered expectation, or empty.

        Empty unless the Abhakeliste scores the current task (`_checklist_active`)
        and the scope is exactly that task. Labels come from the one display
        numbering (`numbered`, `expectation_choice_label`); the filter later uses
        the stored ``Expectation.index``, never the number.
        """
        template = self._current_correction_template()
        task = self._current_catalog_task()
        if template is None or task is None or not self._checklist_active():
            return {}
        if self._resolve_supersymbol_task_codes(template) != [task.code]:
            return {}
        return {expectation_choice_label(number, item): (task.code, item) for number, item in numbered(task.expectations).items()}

    def _selected_supersymbol_expectation(self) -> tuple[str, Expectation] | None:
        """``(code, expectation)`` chosen under "Nach", or ``None`` for "Punkte"."""
        return self._supersymbol_criterion_options.get(self._supersymbol_criterion_var.get())

    def _supersymbol_criterion_kind(self) -> str:
        """`POINTS`, `TICK` (a box) or `COUNT` (a deduction per mistake) for the chosen criterion."""
        selected = self._selected_supersymbol_expectation()
        if selected is None:
            return POINTS
        return COUNT if is_counted(selected[1]) else TICK

    def _apply_supersymbol_criterion(self, *, prefill: bool) -> None:
        """Show the condition widgets of the chosen criterion; with ``prefill`` also its starting value.

        Points: the scope's maximum (`_prefill_supersymbol_value_for_scope`);
        a box: "abgehakt"; a deduction per mistake: "≥ 1" (made it at least once).
        """
        kind = self._supersymbol_criterion_kind()
        self._show_supersymbol_condition(kind)
        if not prefill:
            return
        if kind == POINTS:
            self._prefill_supersymbol_value_for_scope(self._current_correction_template())
        elif kind == TICK:
            self._supersymbol_tick_state_var.set(next(iter(SUPERSYMBOL_TICK_STATE_BY_LABEL)))
        else:
            self._supersymbol_operator_var.set("≥")
            self._supersymbol_value_var.set("1")

    def _show_supersymbol_condition(self, kind: str) -> None:
        """Pack the widgets of ``kind`` into the condition row, in order; the others are hidden."""
        names = {
            POINTS: ("points_label", "operator", "value"),
            TICK: ("tick_state",),
            COUNT: ("operator", "value", "times_label"),
        }[kind]
        for widget in self._supersymbol_condition_parts.values():
            widget.pack_forget()
        for position, name in enumerate(names):
            self._supersymbol_condition_parts[name].pack(side=ui.LEFT, padx=(0 if position == 0 else 6, 0))

    def _supersymbol_condition(self, task_codes: list[str]) -> Condition | None:
        """``(value per person, operator, target)`` of the filter, or ``None`` after telling what is wrong.

        Points: the sum of those ``task_codes`` the person has (`compute_student_value`,
        `absent_tasks`: a missing page does not exclude them from "Aufgabe 2 gesamt"). An
        expectation: how often it is ticked (`tick_count_values`) - a box as
        "abgehakt" (``>= 1``) / "nicht abgehakt" (``== 0``), a deduction per
        mistake with the typed whole number. People without a value are never
        matched (`filter_matching_student_ids`).
        """
        exam = self._current_exam
        student_ids = [student.student_id for student in exam.students]
        selected = self._selected_supersymbol_expectation()
        kind = self._supersymbol_criterion_kind()
        if kind == TICK:
            operator, target = SUPERSYMBOL_TICK_STATE_BY_LABEL[self._supersymbol_tick_state_var.get()]
            return tick_count_values(exam.expectation_ticks, student_ids, selected[0], selected[1].index), operator, target
        operator = SUPERSYMBOL_OPERATOR_BY_LABEL.get(self._supersymbol_operator_var.get())
        if operator is None:
            return None
        raw_value = self._supersymbol_value_var.get().strip().replace(",", ".")
        if kind == COUNT:
            count = _whole_number(raw_value)
            if count is None:
                messagebox.showerror("Ungültige Anzahl", "Bitte eine ganze Zahl ab 0 als Anzahl eingeben.")
                return None
            return tick_count_values(exam.expectation_ticks, student_ids, selected[0], selected[1].index), operator, float(count)
        try:
            target_value = float(raw_value)
        except ValueError:
            messagebox.showerror("Ungültiger Wert", "Bitte eine Zahl als Filterwert eingeben.")
            return None
        scores = self._controller.load_scores_for_exam(exam=exam)
        values: dict[str, float | None] = {}
        for student in exam.students:
            points = scores.get(student.student_id, {})
            absent = absent_tasks(exam, student, points)
            values[student.student_id] = compute_student_value(points, [code for code in task_codes if code not in absent])
        return values, operator, target_value
