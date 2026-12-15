"""Korrektur: expectation horizon of the current task below the points field (Blattwerk addon).

In the Abhakeliste (`MainWindowCorrectionChecklistMixin`) each numbered
expectation is drawn with an embedded bw-gui `Switch` labelled with its
number instead of the plain number; the title row carries the mode switch
"Abhakeliste" and a hint line names the digit keys of the mode.

GRENZE: expectations on task level of a task with subtasks (``target=task``,
`BlattwerkCatalog.notes_for`) are shown as text below every subtask, never
with a switch - they belong to no single code, so they cannot be scored.

Shown only when the exam has a linked Blattwerk exam whose catalog knows the
current code; otherwise the row is removed from the grid and the form looks
as before. The content comes from `expectation_horizon.horizon_sections`
(sections and the one numbering) and is written with bw-gui's doc tags
(`insert_runs`), so bold/italic of the `.kbw` (``!!Operator!!``, ``*…*``)
survive and colours follow the theme.
"""

from __future__ import annotations

from app.core.domain.blattwerk_catalog import CatalogTask, Expectation, points_text
from app.core.domain.expectation_horizon import DEDUCTIONS, OPTIONS, PATH, HorizonItem, HorizonSection, horizon_sections
from app.core.domain.models import SCORING_CHECKLIST

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.runtime import on_resize, ui, widgets
from bw_gui.widgets import Switch, TextRun, ZoomableDocText, insert_runs

_MAX_LINES = 14
_NOTES_TITLE = "Zur ganzen Aufgabe"


def section_title(section: HorizonSection) -> str | None:
    """Heading of a section (``None`` for the shared expectations, which need none)."""
    if section.role == PATH:
        return f"Weg {section.path}"
    if section.role == OPTIONS:
        return "Auswahl" + (f" – zusammen höchstens {points_text(section.cap)} P" if section.cap is not None else "")
    if section.role == DEDUCTIONS:
        return "Abzüge"
    return None


def expectation_runs(expectation: Expectation) -> list[TextRun]:
    """Kind symbol, the text with its emphasis, then the points: "Fs Schleife: *wiederhole* (1 P)"."""
    runs = [TextRun(f"{expectation.kind_symbol} ")] if expectation.kind_symbol else []
    runs += [TextRun(run.text, bold=run.bold, italic=run.italic, code=run.kind == "code") for run in expectation.runs]
    if expectation.points is not None:
        runs.append(TextRun(f"  ({points_text(expectation.points)} P)"))
    return runs


class MainWindowCorrectionExpectationsMixin:
    """Builds and fills the horizon row (grid row 1 of the correction form, between points and comment)."""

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
        self._attach_hover_help(self._scoring_mode_switch, label="Punkte aus abgehakten Erwartungen berechnen (gilt für die ganze Klausur)")
        self._expectation_hint_var = ui.StringVar(value="")
        widgets.Label(frame, textvariable=self._expectation_hint_var, style="Muted.TLabel", wraplength=360, justify=ui.LEFT).pack(anchor=ui.W)
        self._expectation_switches: dict[int, Switch] = {}
        self._expectation_view = ZoomableDocText(frame)
        self._expectation_view.text.configure(height=1, padx=4, pady=2)
        self._expectation_view.pack(fill=ui.X)
        on_resize(self._expectation_view.text, lambda _event: self._fit_expectation_height())
        frame.grid_remove()
        self._expectation_frame = frame

    def _current_catalog_task(self) -> CatalogTask | None:
        """Catalog entry of the current correction task, or ``None`` (no link, code unknown, no task)."""
        exam = self._current_exam
        if exam is None or exam.blattwerk is None:
            return None
        code, _max = self._selected_correction_task()
        return exam.blattwerk.catalog.task(code) if code else None

    def _refresh_correction_expectations(self) -> None:
        """Show the horizon of the current task, or hide the row when there is none."""
        task = self._current_catalog_task()
        notes = self._current_exam.blattwerk.catalog.notes_for(task.code) if task is not None else ()
        if task is None or not (task.expectations or notes):
            self._clear_expectation_switches()
            self._expectation_frame.grid_remove()
            return
        self._expectation_title_var.set(f"Erwartungshorizont {task.code} (aus Blattwerk)")
        self._scoring_mode_var.set(self._current_exam.scoring_mode == SCORING_CHECKLIST)
        self._expectation_hint_var.set(self._checklist_hint())
        checklist = self._checklist_active()
        ticks = self._current_ticks(task) if checklist else set()
        if checklist:
            self._show_saved_points()
        text = self._expectation_view.text
        text.configure(state="normal")
        self._clear_expectation_switches()
        text.delete("1.0", ui.END)
        for section in horizon_sections(task.expectations):
            title = section_title(section)
            if title:
                self._insert_expectation_line([TextRun(title, bold=True)], block_tag="body")
            for item in section.items:
                if checklist and item.number is not None:
                    self._embed_expectation_switch(item, ticked=item.expectation.index in ticks)
                    self._insert_expectation_line([TextRun(" "), *expectation_runs(item.expectation)])
                    continue
                lead = f"{item.number}  " if item.number is not None else "•  "
                self._insert_expectation_line([TextRun(lead, bold=True), *expectation_runs(item.expectation)])
        if notes:
            self._insert_expectation_line([TextRun(_NOTES_TITLE, bold=True)], block_tag="body")
            for note in notes:
                self._insert_expectation_line([TextRun("•  ", bold=True), *expectation_runs(note)])
        text.delete("end-2c", "end-1c")  # no empty last line
        text.configure(state="disabled")
        self._expectation_frame.grid()
        self._fit_expectation_height()

    def _clear_expectation_switches(self) -> None:
        """Destroy the embedded switches of the last task (deleting the text alone would leave the widgets)."""
        for switch in self._expectation_switches.values():
            switch.destroy()
        self._expectation_switches.clear()

    def _embed_expectation_switch(self, item: HorizonItem, *, ticked: bool) -> None:
        """Put a numbered `Switch` for ``item`` at the end of the view (the digit keys find it by number)."""
        text = self._expectation_view.text
        switch = Switch(
            text,
            text=str(item.number),
            variable=ui.BooleanVar(value=ticked),
            on_change=lambda requested, index=item.expectation.index: self._on_expectation_switched(index, requested),
            takefocus=False,
        )
        text.window_create(ui.END, window=switch)
        self._expectation_switches[item.number] = switch

    def _insert_expectation_line(self, runs: list[TextRun], *, block_tag: str = "list_item") -> None:
        """One line of the horizon (``list_item`` = hanging indent for wrapped text)."""
        text = self._expectation_view.text
        insert_runs(text, runs, block_tag=block_tag)
        text.insert(ui.END, "\n")

    def _fit_expectation_height(self) -> None:
        """Make the view exactly as tall as its wrapped lines, at most ``_MAX_LINES`` (then it scrolls)."""
        text = self._expectation_view.text
        counted = text.count("1.0", "end-1c", "displaylines")
        lines = (counted[0] if isinstance(counted, tuple) else counted or 0) + 1
        wanted = max(1, min(_MAX_LINES, lines))
        if int(text.cget("height")) != wanted:
            text.configure(height=wanted)
