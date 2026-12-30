"""Korrektur: expectation horizon of the current task below the points field (Blattwerk addon).

In the Abhakeliste (`MainWindowCorrectionChecklistMixin`) each numbered
expectation is drawn with an embedded bw-gui `Checkbox` labelled with its
number instead of the plain number - a tick on the content, not a mode (bw-gui
toggle contract R8). A deduction per mistake (`expectation_scoring.is_counted`)
gets a bw-gui `CountBox` instead: the box shows how often it applies, up to
`max_count`. The title row carries the mode switch "Abhakeliste" (a
mode, so a `Switch`) and a hint line names the digit keys of the mode.

GRENZE: expectations on task level of a task with subtasks (``target=task``,
`GradingCatalog.notes_for`) are shown as text below every subtask, never
with a box - they belong to no single code, so they cannot be scored.

Shown only when the exam has a linked Blattwerk exam whose catalog knows the
current code; otherwise the row is removed from the grid and the form looks
as before. "Bearbeiten…" in the title row opens the editor (`ExpectationEditor`);
a task without expectations shows the row too, so the first one can be added. The content comes from `expectation_horizon.horizon_sections`
(sections and the one numbering) and is written with bw-gui's doc tags
(`insert_runs`), so bold/italic of the `.kbw` (``!!Operator!!``, ``*…*``)
survive and colours follow the theme. Formulas of the `.kbw` (``$…$`` and
``$$…$$``) are set as pictures in the line (`formula_image`, bw-gui ``ImageRun``);
one that cannot be set stays readable as its source.
"""

from __future__ import annotations

from functools import partial
from typing import NamedTuple

from korrektor.adapters.gui.expectation_editor import ExpectationEditor
from korrektor.core.domain.grading_catalog import CatalogTask, Expectation, points_text
from korrektor.core.domain.expectation_horizon import DEDUCTIONS, OPTIONS, PATH, HorizonItem, HorizonSection, horizon_sections
from korrektor.core.domain.expectation_scoring import is_counted, max_count
from korrektor.core.domain.models import SCORING_CHECKLIST
from korrektor.infrastructure.rendering.formula_renderer import render_formula

from bw_gui.runtime import ui, widgets
from bw_gui.widgets import Checkbox, CountBox, ImageRun, InlineImage, Switch, TextRun, ZoomableDocText, insert_runs

_NOTES_TITLE = "Zur ganzen Aufgabe"
_EMPTY_TEXT = "Noch keine Erwartungen."


class ExpectationBox(NamedTuple):
    """One embedded box, keyed by the shown number: catalog index (what is stored), the widget and its variable.

    ``counted``: a deduction per mistake - the widget is a `CountBox` with an
    ``IntVar`` (how often), otherwise a `Checkbox` with a ``BooleanVar``.
    Both take ``invoke()`` (+1 / tick), ``state([...])`` and ``instate([...])``.
    """

    index: int
    box: Checkbox | CountBox
    variable: ui.BooleanVar | ui.IntVar
    counted: bool


def section_title(section: HorizonSection) -> str | None:
    """Heading of a section (``None`` for the shared expectations, which need none)."""
    if section.role == PATH:
        return f"Weg {section.path}"
    if section.role == OPTIONS:
        return "Auswahl" + (f" – zusammen höchstens {points_text(section.cap)} P" if section.cap is not None else "")
    if section.role == DEDUCTIONS:
        return "Abzüge"
    return None


def formula_image(source: str, em_px: float, color_hex: str) -> InlineImage | None:
    """The formula ``source`` as a picture for bw-gui's text line, or ``None`` if it cannot be set (`render_formula`)."""
    formula = render_formula(source, em_px, color_hex)
    if formula is None:
        return None
    return InlineImage(formula.png, formula.width_px, formula.height_px, formula.depth_px)


def expectation_runs(expectation: Expectation) -> list[TextRun | ImageRun]:
    """Kind symbol, the text with its emphasis and formulas, then the points: "Fs Schleife: *wiederhole* (1 P)"."""
    runs: list[TextRun | ImageRun] = [TextRun(f"{expectation.kind_symbol} ")] if expectation.kind_symbol else []
    for run in expectation.runs:
        if run.kind == "math":
            runs.append(ImageRun(run.text, partial(formula_image, run.text)))
        else:
            runs.append(TextRun(run.text, bold=run.bold, italic=run.italic, code=run.kind == "code"))
    if expectation.points is not None:
        runs.append(TextRun(f"  ({points_text(expectation.points)} P)"))
    return runs


class MainWindowCorrectionExpectationsMixin:
    """Builds and fills the horizon row (grid row 1 of the correction form, below the points)."""

    def _build_correction_expectations(self, form) -> None:
        """Create the (hidden) horizon row: title with the "Abhakeliste" switch, key hint, and a read-only doc view sized to its content."""
        frame = widgets.Frame(form, style="Surface.TFrame")
        frame.grid(row=1, column=0, columnspan=3, sticky=ui.EW, pady=(0, 4))
        title_row = widgets.Frame(frame, style="Surface.TFrame")
        title_row.pack(fill=ui.X)
        self._expectation_title_var = ui.StringVar(value="")
        widgets.Label(title_row, textvariable=self._expectation_title_var, style="Muted.TLabel").pack(side=ui.LEFT)
        self._scoring_mode_var = ui.BooleanVar(value=False)
        self._scoring_mode_switch = Switch(
            title_row, text="Abhakeliste", variable=self._scoring_mode_var, on_change=self._on_scoring_mode_switched, takefocus=False
        )
        self._scoring_mode_switch.pack(side=ui.RIGHT)
        self._edit_expectations_button = widgets.Button(title_row, text="Bearbeiten…", command=self._open_expectation_editor, takefocus=False)
        if self.deps.catalog_source is not None:  # editing the `.kbw` only with a source (Schulpilot, `CatalogSource`)
            self._edit_expectations_button.pack(side=ui.RIGHT, padx=(0, 8))
        self._attach_hover_help(self._edit_expectations_button, label="Text und Punkte der Erwartungen in der Blattwerk-Klausur ändern")
        self._attach_hover_help(self._scoring_mode_switch, label="Punkte aus abgehakten Erwartungen berechnen (gilt für die ganze Klausur)")
        self._expectation_hint_var = ui.StringVar(value="")
        widgets.Label(frame, textvariable=self._expectation_hint_var, style="Muted.TLabel", wraplength=360, justify=ui.LEFT).pack(anchor=ui.W)
        self._expectation_boxes: dict[int, ExpectationBox] = {}
        # fit_content: always as tall as all expectations (boxes included), never an
        # own scroll area - the whole correction panel scrolls instead, and the wheel over
        # the horizon reaches it (bw-gui ZoomableDocText, SCROLLABILITY_CONTRACT).
        self._expectation_view = ZoomableDocText(frame, fit_content=True)
        self._expectation_view.text.configure(padx=4, pady=2)
        self._expectation_view.pack(fill=ui.X)
        frame.grid_remove()
        self._expectation_frame = frame

    def _current_catalog_task(self) -> CatalogTask | None:
        """Catalog entry of the current correction task, or ``None`` (no link, code unknown, no task)."""
        exam = self._current_exam
        if exam is None or exam.catalog_link is None:
            return None
        code, _max = self._selected_correction_task()
        return exam.catalog_link.catalog.task(code) if code else None

    def _refresh_correction_expectations(self) -> None:
        """Show the horizon of the current task, or hide the row when there is none."""
        task = self._current_catalog_task()
        notes = self._current_exam.catalog_link.catalog.notes_for(task.code) if task is not None else ()
        if task is None:
            self._clear_expectation_boxes()
            self._expectation_frame.grid_remove()
            return
        self._expectation_title_var.set(f"Erwartungshorizont {task.code} (aus Blattwerk)")
        self._scoring_mode_var.set(self._current_exam.scoring_mode == SCORING_CHECKLIST)
        self._expectation_hint_var.set(self._checklist_hint())
        checklist = self._checklist_active()
        ticks = self._current_ticks(task) if checklist else []
        if checklist:
            self._show_saved_points()
        text = self._expectation_view.text
        text.configure(state="normal")
        self._clear_expectation_boxes()
        text.delete("1.0", ui.END)
        for section in horizon_sections(task.expectations):
            title = section_title(section)
            if title:
                self._insert_expectation_line([TextRun(title, bold=True)], block_tag="body")
            for item in section.items:
                if checklist and item.number is not None:
                    self._embed_expectation_box(item, count=ticks.count(item.expectation.index))
                    self._insert_expectation_line([TextRun(" "), *expectation_runs(item.expectation)])
                    continue
                lead = f"{item.number}  " if item.number is not None else "•  "
                self._insert_expectation_line([TextRun(lead, bold=True), *expectation_runs(item.expectation)])
        if not (task.expectations or notes):
            self._insert_expectation_line([TextRun(_EMPTY_TEXT)], block_tag="body")
        if notes:
            self._insert_expectation_line([TextRun(_NOTES_TITLE, bold=True)], block_tag="body")
            for note in notes:
                self._insert_expectation_line([TextRun("•  ", bold=True), *expectation_runs(note)])
        text.delete("end-2c", "end-1c")  # no empty last line
        text.configure(state="disabled")
        self._expectation_frame.grid()
        self._expectation_view.fit_height()
        self._sync_expectation_boxes()  # lock + Supercheck of the new boxes

    def _open_expectation_editor(self) -> None:
        """"Bearbeiten…": save the open fields, read the `.kbw` and open the editor for the current task.

        The points are committed first because saving redraws the form from
        storage. If the `.kbw` had changed, the controller re-reads it before
        editing; the form then already shows the new state behind the window.
        """
        task = self._current_catalog_task()
        if self._controller is None or task is None or not self._commit_points_if_possible():
            return
        started = self._controller.start_expectation_edit(exam=self._current_exam)
        if started is None:
            return
        exam, version = started
        if exam is not self._current_exam:
            self.refresh_exam_content_in_place()
        entry = exam.catalog_link.catalog.task(task.code)
        if entry is None:
            self.set_status(f"{task.code} steht nicht mehr in der Blattwerk-Klausur")
            return
        self._expectation_editor = ExpectationEditor(
            self.root,
            theme_key=self._tooltip_theme_key,
            task=entry,
            view=version.view,
            save=lambda edits: self._controller.save_expectations_immediate(exam=exam, version=version, edits=edits, name=entry.code),
            on_saved=self.refresh_exam_content_in_place,
            key_context={"hsm_contract": self._hsm_contract, "on_dispatch": self._record_laufkern_intent_dispatch},
        )

    def _clear_expectation_boxes(self) -> None:
        """Destroy the embedded boxes of the last task (deleting the text alone would leave the widgets)."""
        for item in self._expectation_boxes.values():
            item.box.destroy()
        self._expectation_boxes.clear()

    def _embed_expectation_box(self, item: HorizonItem, *, count: int) -> None:
        """Put a numbered box for ``item`` at the end of the view (the digit keys find it by number).

        * A `Checkbox`, not a `Switch`: ticking an expectation marks the content
          and changes no mode of the program, even though it saves at once (bw-gui
          toggle contract R8, no submit action in the correction panel).
          Ctrl+click is the group action "bei allen Abgaben" (bw-gui R9,
          `_on_expectation_ticked_all`).
        * A `CountBox` for a deduction per mistake (`is_counted`): click +1 up to
          `max_count` (the deduction alone uses up the task), then 0; Shift+click
          -1 (`_on_expectation_counted`). No group action (user decision).
        Lock and Supercheck come from `_sync_expectation_boxes`; ``count`` is how
        often the index is stored (0/1 for a tick). The maximum uses the exam's
        task points - the same source the controller checks against.
        """
        text = self._expectation_view.text
        index = item.expectation.index
        if is_counted(item.expectation):
            _code, max_points = self._selected_correction_task()
            variable = ui.IntVar(value=count)
            box = CountBox(
                text, text=str(item.number), variable=variable, maximum=max_count(item.expectation, max_points),
                on_change=lambda requested: self._on_expectation_counted(index, requested),
            )
        else:
            variable = ui.BooleanVar(value=bool(count))
            box = Checkbox(
                text,
                text=str(item.number),
                variable=variable,
                on_select=lambda requested: self._on_expectation_ticked(index, requested),
                on_select_all=lambda number=item.number: self._on_expectation_ticked_all(number),
                takefocus=False,
            )
        text.window_create(ui.END, window=box)
        self._expectation_boxes[item.number] = ExpectationBox(index, box, variable, is_counted(item.expectation))

    def _insert_expectation_line(self, runs: list[TextRun | ImageRun], *, block_tag: str = "list_item") -> None:
        """One line of the horizon (``list_item`` = hanging indent for wrapped text)."""
        text = self._expectation_view.text
        insert_runs(text, runs, block_tag=block_tag)
        text.insert(ui.END, "\n")
