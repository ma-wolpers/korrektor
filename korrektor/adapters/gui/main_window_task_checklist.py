from __future__ import annotations

from korrektor.adapters.gui import blattwerk_texts
from korrektor.adapters.gui.evaluation_format import task_label
from korrektor.core.domain.catalog_tasks import ChecklistEntry, ChecklistGroup, catalog_deviations, checklist_groups, planned_tasks
from korrektor.core.domain.task_spec import TaskSpec, task_sort_key

from bw_gui.runtime import on_key, ui, widgets
from bw_gui.widgets import Checkbox


_COLUMNS = 4
_OWN_TEXT = "Vorhandene Aufgaben anhaken:"
_CATALOG_TEXT = "Aufgaben anhaken (Punkte aus der Blattwerk-Klausur):"
_PLAN_TEXT = "Aufgaben anhaken (aus der Aufgabenliste):"
_OTHER_GROUP_TEXT = "Weitere Aufgaben"


class TaskChecklistRejected(Exception):
    """Raised from a checkbox callback so bw-gui rolls the tick back (the text could not be parsed or saved)."""


class MainWindowTaskChecklistMixin:
    """Zuschnitt: tick tasks for the selected region (Schritt 2 always, Schritt 1 with a known task list).

    Contract (binding, A1): the task **text field is the only draft state**;
    the checklist is a view on it. A tick parses the current text; if that
    fails, the text is left untouched, the tick rolls back and a hint is
    shown. Otherwise only the ticked code is added (without points) or
    removed - every other entry, including new codes with points such as
    ``7A:2`` and points and bonus markers (``2C:2?``) of existing codes, stays - and the text is rewritten
    with `format_task_specs` (via `_show_task_specs_in_editor`; reading goes
    through `_task_editor_text` - both the editor's only access points); a whole-task reference (``2``, ``1-4``) is
    parsed as its subtasks (`_parse_task_editor_text`), so it ticks them and
    a tick rewrites it as those subtasks. The tick is then saved at once
    through the editor's one commit path (user decision: no extra Enter); if
    saving is rejected or declined, text and tick go back. Unticking the last
    task saves nothing yet, because a region needs a task: the next tick or
    leaving the field does. The checkboxes are bw-gui `Checkbox`es whose tick
    applies directly (its rule R8: content, no submit action).

    With a known task list (linked Blattwerk exam or typed,
    `catalog_tasks.planned_tasks`) it offers those codes grouped by task
    (number and, from the `.kbw`, title; at most four per row), then the
    exam's other tasks (`catalog_tasks.checklist_groups`); a tick still
    writes only the code - the planned points are filled when saving.

    The list has its full height and no scrolling of its own: it sits in the
    editor column, which already scrolls as a whole (`_reading_editor_panel`)
    - same as the Erwartungshorizont in the Korrektur. Its checkboxes are
    rebuilt only when the offered tasks change (`_task_checklist_shape`), so
    switching region or page keeps the column where it is.
    """

    def _build_task_checklist(self, parent) -> None:
        """Create the (initially hidden) checklist frame below the task editor."""
        self._task_checklist_frame = widgets.Frame(parent, style="Surface.TFrame")
        self._task_checklist_title_var = ui.StringVar(value=_OWN_TEXT)
        widgets.Label(self._task_checklist_frame, textvariable=self._task_checklist_title_var, style="Muted.TLabel").pack(anchor=ui.W)
        self._task_checklist_body = widgets.Frame(self._task_checklist_frame, style="Surface.TFrame")
        self._task_checklist_body.pack(fill=ui.X, pady=(2, 0))
        self._task_checklist_shape: tuple | None = None
        self._task_checklist_hint_var = ui.StringVar(value="")
        widgets.Label(self._task_checklist_frame, textvariable=self._task_checklist_hint_var, style="Status.TLabel", anchor=ui.W).pack(fill=ui.X)
        self._task_check_vars: dict[str, ui.BooleanVar] = {}
        self._task_check_boxes: dict[str, Checkbox] = {}
        self._task_check_rows: list = []
        for widget in (self._quick_tasks_entry, self._form_tasks_text):
            on_key(widget, lambda _event: self._sync_task_checklist_from_editor(), phase="after")

    def _task_checklist_wanted(self) -> bool:
        """Schritt 2 always; Schritt 1 only when the exam's tasks are known (`planned_tasks`)."""
        exam = self._current_exam
        return self._detail_submode == "extra" or (exam is not None and bool(planned_tasks(exam)))

    def _place_task_checklist(self) -> None:
        """Show or hide the checklist (`_task_checklist_wanted`).

        The only place that packs it; called by
        `_set_detail_submode` and on every checklist refresh, so linking or
        removing a `.kbw` while Schritt 1 is open updates the view at once.
        """
        if self._task_checklist_wanted():
            self._task_checklist_frame.pack(fill=ui.X, pady=(6, 0), before=self._region_actions)
        else:
            self._task_checklist_frame.pack_forget()

    def _refresh_task_checklist(self) -> None:
        """Rebuild the checkboxes from `checklist_groups` and tick those named in the editor text.

        Without a task list this is one ungrouped list of the exam's tasks;
        with one, each planned task gets a heading row (``2 · Titel``)
        and its codes below, four per row, then "Weitere Aufgaben".

        The checkboxes are rebuilt only when the offered tasks (codes, points,
        grouping) differ from the shown ones; otherwise only the ticks follow the
        editor text. A rebuild empties the column for a moment, which made the
        scrolled editor column jump back to the top on every region/page change.
        """
        self._place_task_checklist()
        exam = self._current_exam
        title = _OWN_TEXT if exam is None or not planned_tasks(exam) else _PLAN_TEXT if exam.catalog_link is None else _CATALOG_TEXT
        groups = tuple(checklist_groups(exam)) if exam is not None else ()
        shape = (title, groups)
        if shape == self._task_checklist_shape:
            self._sync_task_checklist_from_editor()
            return
        self._task_checklist_shape = shape
        for row in self._task_check_rows:
            row.destroy()
        self._task_check_rows.clear()
        self._task_check_vars.clear()
        self._task_check_boxes.clear()
        if exam is None:
            return
        self._task_checklist_title_var.set(title)
        for group in groups:
            self._add_checklist_group(group, grouped=title != _OWN_TEXT)
        if not self._task_check_vars:
            self._task_checklist_hint_var.set("Noch keine Aufgaben – in Schritt 1 festlegen oder hier mit Punkten eintippen (z. B. 4a:2).")
        self._sync_task_checklist_from_editor()

    def _add_checklist_group(self, group: ChecklistGroup, *, grouped: bool) -> None:
        """One group: an optional heading row, then its checkboxes (``_COLUMNS`` per row when ``grouped``, else one per row)."""
        parent = self._task_checklist_body
        if grouped:
            heading = f"{group.task} · {group.title}".rstrip(" ·") if group.task is not None else _OTHER_GROUP_TEXT
            label = widgets.Label(parent, text=heading, style="Muted.TLabel", anchor=ui.W)
            label.pack(fill=ui.X, pady=(4, 0))
            self._task_check_rows.append(label)
        columns = _COLUMNS if grouped else 1
        for start in range(0, len(group.entries), columns):
            row = widgets.Frame(parent, style="Surface.TFrame")
            row.pack(fill=ui.X)
            self._task_check_rows.append(row)
            for entry in group.entries[start : start + columns]:
                self._add_checklist_box(row, entry)

    def _add_checklist_box(self, row, entry: ChecklistEntry) -> None:
        """One checkbox for ``entry`` (label with the points saving would use; "ohne Punkte" if the task list has none)."""
        variable = ui.BooleanVar(value=False)
        text = task_label(entry.code, entry.points, entry.bonus) if entry.points is not None else f"{entry.code} (ohne Punkte)"
        box = Checkbox(
            row,
            text=text,
            variable=variable,
            on_select=lambda requested, code=entry.code: self._on_task_checked(code, requested),
            takefocus=False,
        )
        box.pack(side=ui.LEFT, padx=(0, 10))
        self._task_check_vars[entry.code] = variable
        self._task_check_boxes[entry.code] = box

    def _sync_task_checklist_from_editor(self) -> None:
        """Tick exactly the codes named in the editor text (invalid text: leave the ticks, show the problem)."""
        if not self._task_check_vars:
            return
        result = self._parse_task_editor_text(self._task_editor_text())
        if result.error is not None:
            self._task_checklist_hint_var.set(f"Eingabe prüfen: {result.error}")
            return
        named = {item.code for item in result.items}
        for code, variable in self._task_check_vars.items():
            variable.set(code in named)
        if self._selected_region_id is None:
            hint = "Erst einen Bereich ziehen oder auswählen."
        else:
            hint = "" if named else "Mindestens eine Aufgabe anhaken oder eintippen."
        deviations = blattwerk_texts.deviations_text(catalog_deviations(self._current_exam, result.items)) if self._current_exam else ""
        self._task_checklist_hint_var.set(" · ".join(filter(None, [deviations, hint])))

    def _on_task_checked(self, code: str, requested: bool) -> None:
        """Checkbox callback: add/remove exactly ``code`` in the editor text, keep everything else (A1), then save.

        Raises:
            TaskChecklistRejected: The text could not be parsed, or saving was
                rejected or declined; bw-gui then takes the tick back.
        """
        if self._selected_region_id is None:
            self._task_checklist_hint_var.set("Erst einen Bereich ziehen oder auswählen.")
            raise TaskChecklistRejected(code)
        before = self._task_editor_text()
        result = self._parse_task_editor_text(before)
        if result.error is not None:
            self._task_checklist_hint_var.set(f"Eingabe erst korrigieren: {result.error}")
            raise TaskChecklistRejected(code)
        items = [item for item in result.items if item.code != code]
        if requested:
            open_letters = self._codes_without_number(items)  # "C", number missing: the tick is the answer
            items = [item for item in items if item.code not in open_letters]
            items.append(TaskSpec(code, None))
        self._show_task_specs_in_editor(sorted(items, key=lambda item: task_sort_key(item.code)))
        if items and not self._commit_reading_fields_if_possible(confirm=True):
            self._show_task_text_in_editor(before)
            raise TaskChecklistRejected(code)
        self._sync_task_checklist_from_editor()
