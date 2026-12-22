from __future__ import annotations

from app.adapters.gui.dialog_services import messagebox
from app.adapters.gui.zuschnitt_drafts import one_line_tasks
from app.core.domain.catalog_tasks import reference_codes
from app.core.domain.task_spec import TaskSpec, TaskSpecParseResult, expand_main_task_references, format_task_specs, parse_task_specs

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.runtime import ui


class MainWindowRegionSpecsMixin:
    """Reine Formatierungs-/Parsing-/Lookup-Helfer für den Region-Editor, ohne geteilten mutable State.

    Bewusst getrennt von `main_window_region_editor.py`: dort liegt der
    geteilte Treeview-/Selektions-/Draft-Mechanismus (echter mutable State,
    Superseiten und Einzelseiten gemeinsam), hier nur zustandslose
    Formatierung/Parsing/Lookup.
    """

    def _refresh_task_input_mode(self) -> None:
        """Show the quick entry or the form text with a matching example."""
        mode = self._assignment_mode_var.get()
        if mode == "form":
            self._quick_tasks_entry.pack_forget()
            self._form_tasks_text.pack_forget()
            self._form_tasks_text.pack(fill=ui.X, pady=(4, 0))
            self._task_input_example_var.set(
                "Beispiel (Formular):\n4a-d:1,4,2,3\n5a:2\n2c:2? (Bonusaufgabe)\n6c (vorhandene Aufgabe, ohne Punkte)\n"
                "2 oder 1-4 (ganze Aufgaben = alle ihre Teilaufgaben)"
            )
        else:
            self._form_tasks_text.pack_forget()
            self._quick_tasks_entry.pack_forget()
            self._quick_tasks_entry.pack(fill=ui.X)
            self._task_input_example_var.set(
                "Beispiel: 4a-d:1,4,2,3; 5a:2 (4a-d = 4a bis 4d); Bonusaufgabe mit ?: 2c:2?; "
                "vorhandene Aufgaben auch ohne Punkte: 6c, ganze Aufgaben: 2 oder 1-4 (= alle ihre Teilaufgaben)"
            )

        self._task_input_example_label.pack_forget()
        self._task_input_example_label.pack(fill=ui.X, pady=(4, 0))

    def _read_task_specs_from_editor(self) -> list[TaskSpec] | None:
        """Parse the task editor (quick or form mode) with the shorthand grammar.

        Points are optional: a code without points references an existing
        task (``6c``) or a whole task (``2``, ``1-4``, see
        `_parse_task_editor_text`); whether it exists is checked when saving.
        Returns the specs, ``[]`` for an empty editor, or ``None`` after
        showing the parser's German error message.
        """
        raw = self._task_editor_text()
        if not raw:
            return []
        result = self._parse_task_editor_text(raw)
        if result.error is not None:
            messagebox.showerror("Ungültige Aufgabeneingabe", result.error)
            return None
        return list(result.items)

    def _task_editor_text(self) -> str:
        """Current text of the active editor mode (quick entry or form text), stripped.

        The only place that reads the task editor: saving
        (`_read_task_specs_from_editor`) and the checklist
        (`MainWindowTaskChecklistMixin`) both go through it, so they always
        see the same mode's text.
        """
        if self._assignment_mode_var.get() == "form":
            return self._form_tasks_text.get("1.0", ui.END).strip()
        return self._quick_tasks_var.get().strip()

    def _parse_task_editor_text(self, raw: str) -> TaskSpecParseResult:
        """Parse task editor text and replace whole-task references by their existing subtasks.

        Single parse path of the Zuschnitt task editor (saving and the
        checklist, `MainWindowTaskChecklistMixin`), so both see the same codes:
        ``2`` becomes ``2A; 2B`` when the exam has these subtasks but no task
        ``2`` (`expand_main_task_references`); ``1-4`` is first a run of four
        references, each replaced the same way. With a linked Blattwerk exam
        the catalog's codes count as existing too (`reference_codes`), so
        ``2`` expands to its catalog subtasks before any of them is a task;
        their points are filled only when saving (`with_catalog_points` in
        `upsert_region_immediate`), never here - the text keeps ``2A``.
        """
        result = parse_task_specs(raw, require_points=False)
        if result.error is not None or self._current_exam is None:
            return result
        existing = reference_codes(self._current_exam)
        return TaskSpecParseResult(items=tuple(expand_main_task_references(result.items, existing)))

    def _show_task_specs_in_editor(self, task_specs: list) -> None:
        """Fill both editor modes with ``task_specs`` in shorthand (runs compressed, see `format_task_specs`).

        Used for a region's tasks, after a checklist tick and to empty the
        editor (``[]``). ``task_specs`` are `TaskSpec`s or
        ``(code, points[, bonus])`` tuples.
        """
        self._write_task_editor(format_task_specs(task_specs), format_task_specs(task_specs, separator="\n"))

    def _show_task_text_in_editor(self, text: str) -> None:
        """Fill both editor modes with a draft's typed ``text`` as it was typed (not parsed, so also invalid text).

        The quick entry gets it on one line (`one_line_tasks`), the form text
        verbatim; the parser reads ``;`` and line breaks in either mode.
        """
        self._write_task_editor(one_line_tasks(text), text)

    def _write_task_editor(self, quick_text: str, form_text: str) -> None:
        """The only place that writes the task editor (both modes); the selected draft keeps the result.

        Every write ends in `_remember_draft_text`, so a draft's
        ``typed_text`` follows programmatic changes (checklist ticks, a newly
        drawn draft starting empty) exactly as it follows keys.
        """
        self._quick_tasks_var.set(quick_text)
        self._form_tasks_text.delete("1.0", ui.END)
        self._form_tasks_text.insert("1.0", form_text)
        self._remember_draft_text()

    @staticmethod
    def _format_area_label(area_codes: list[str]) -> str:
        """Display label(s) of a region for lists (``"-"`` if none)."""
        labels = [code.strip().upper() for code in area_codes if code.strip()]
        return ", ".join(labels) if labels else "-"
