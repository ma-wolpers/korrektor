from __future__ import annotations

from app.adapters.gui.canvas_zoom import ZOOM_STEP_PERCENT
from app.core.domain.models import StudentExam
from bw_gui.contracts.hsm import ESCAPE_CLOSE_POPUP, ESCAPE_EXIT_INLINE_EDITOR, ESCAPE_POP_PARENT

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.contracts.events import EventResult
from bw_gui.runtime import topmost_window, ui, widgets


class MainWindowDispatchMixin:
    def _on_escape(self, _event: object) -> None:
        """Resolve one Escape press via the HSM contract: close popup, leave an inline
        editor/active mode (reading, extra, naming, correction), or pop back to the overview."""
        widget = self.root.focus_get()
        # Juengster Overlay-Eintrag mit Toplevel ausser TRANSIENT (frueher PopupPolicyRegistry.active_popup()).
        popup = topmost_window(self.root)
        action = self._hsm_contract.resolve_escape_action(
            has_popup=popup is not None,
            has_inline_editor=isinstance(widget, (ui.Entry, widgets.Entry))
            or self._correction_mode_active
            or self._reading_active
            or self._extra_mode_active
            or self._active_view == "scan_workshop",
            has_parent_state=self._current_exam is not None,
        )

        if action == ESCAPE_CLOSE_POPUP:
            if popup is not None:
                try:
                    popup.destroy()  # beendet auch die Overlay-Anmeldung
                except Exception:
                    pass
                return

        if action == ESCAPE_EXIT_INLINE_EDITOR:
            if isinstance(widget, (ui.Entry, widgets.Entry)):
                self.root.focus_set()
                return

            if self._correction_mode_active:
                self._stop_correction_mode()
                return

            if self._reading_active or self._extra_mode_active:
                self._leave_reading_view()
                return

            if self._active_view == "scan_workshop":
                self._leave_scan_workshop()
                return

        if action != ESCAPE_POP_PARENT or self._current_exam is None:
            self._status_var.set("Bereits in Gesamtübersicht")
            return

        self._current_exam = None
        self._detail_name.set("-")
        self._detail_pages.set("Standardseiten: -")
        self._detail_students.set("Schüler:innen: -")
        self._detail_regions.set("Fertig korrigiert -")
        self._detail_status.set("Status: -")
        self._active_student.set("Aktive Person: -")
        self._reading_active = False
        self._extra_mode_active = False
        self._extra_sequence = []
        self._pending_student_names.clear()
        self._end_naming_window()
        self._correction_mode_active = False
        self._correction_student_indices = []
        self._reading_info_var.set("Zuschnitt: nicht aktiv")
        self._draft_regions.clear()
        self._reading_canvas.delete("all")
        self._hide_correction_controls()
        self._close_extra_popup()
        self._return_to_overview()

    def _on_points_focus_out(self, _event: object) -> None:
        """Commit the points form when the points field loses focus."""
        self._commit_points_if_possible()

    def _on_points_commit(self, _event: object) -> None:
        """Enter/Escape in the points form: commit, leave the field unless the input was rejected (see `CommitGuard`)."""
        if self._commit_points_if_possible():
            self.root.focus_set()

    _on_points_escape = _on_points_commit

    def _on_reading_fields_focus_out(self, _event: object) -> None:
        """Commit the Aufgaben/Punkte editor when it loses focus."""
        self._commit_reading_fields_if_possible()

    def _on_reading_fields_commit(self, _event: object) -> None:
        """Commit the Aufgaben/Punkte editor on <Return>; leave the field unless the input was rejected.

        After a rejection the focus stays in the field so the input can be
        corrected right away; leaving it here would trigger <FocusOut> and
        thus a second commit with the same error message (see `CommitGuard`).
        """
        if self._commit_reading_fields_if_possible():
            self.root.focus_set()

    def _on_reading_fields_escape(self, _event: object) -> None:
        """Leave the Aufgaben/Punkte editor on <Escape> without a direct commit.

        No commit call here: leaving the field triggers <FocusOut>, which is
        the single commit path (see _commit_reading_fields_if_possible).
        """
        self.root.focus_set()

    def _on_left_key(self, _event: object) -> None:
        """Dispatch Left to the active mode's "previous" action (student/page)."""
        if self._arrow_keys_stay_in_field():
            return
        if self._active_view == "correction" and self._correction_mode_active:
            self._change_correction_student(-1)
            return
        if self._extra_step_active():
            self._change_extra_student(-1)
            return
        if self._active_view == "reading" and self._detail_submode == "reading" and self._reading_active:
            self._change_reading_page(-1)
            return
        if self._active_view == "scan_workshop":
            self._scan_go_student(-1)
            return
        self._move_student(-1)

    def _on_right_key(self, _event: object) -> None:
        """Dispatch Right to the active mode's "next" action (student/page)."""
        if self._arrow_keys_stay_in_field():
            return
        if self._active_view == "correction" and self._correction_mode_active:
            self._change_correction_student(1)
            return
        if self._extra_step_active():
            self._change_extra_student(1)
            return
        if self._active_view == "reading" and self._detail_submode == "reading" and self._reading_active:
            self._change_reading_page(1)
            return
        if self._active_view == "scan_workshop":
            self._scan_go_student(1)
            return
        self._move_student(1)

    def _extra_step_active(self) -> bool:
        """True while Zuschnitt Schritt 2 (Einzelseiten) is the shown view."""
        return self._active_view == "reading" and self._detail_submode == "extra" and self._extra_mode_active

    def _on_ctrl_arrow_key(self, direction: int):
        """Strg+←/→: rotate in the Scan-Werkstatt; in Zuschnitt Schritt 2 the next Abgabe with exactly this page.

        One binding per key (same PREVIEW mode, a second binding would collide), like
        Shift+←/→ in `_on_shift_arrow_key`. ``None`` elsewhere and while typing, so a
        text field keeps its own Strg+←/→ (word jump).
        """
        if self._scan_active():
            return self._scan_rotate_key(direction)
        if self._extra_step_active() and not self._arrow_keys_stay_in_field():
            self._change_extra_student(direction, exact=True)
            return EventResult.HANDLED
        return None

    def _on_up_key(self, _event: object) -> None:
        """Up: previous (sub)task in Korrektur-Schritt 1, previous page in Zuschnitt/Korrektur-Schritt 2 and the Scan-Werkstatt."""
        self._step_up_down(-1)

    def _on_down_key(self, _event: object) -> None:
        """Down: next (sub)task in Korrektur-Schritt 1, next page in Zuschnitt/Korrektur-Schritt 2 and the Scan-Werkstatt."""
        self._step_up_down(1)

    def _step_up_down(self, delta: int) -> None:
        """Shared body of Up/Down (one dispatch for both directions)."""
        if self._arrow_keys_stay_in_field():
            return
        if self._active_view == "correction" and self._correction_in_results_step():
            self._change_results_page(delta)
        elif self._active_view == "correction" and self._correction_mode_active:
            self._cycle_correction_task(delta)
        elif self._active_view == "scan_workshop":
            self._scan_go_page(delta)
        elif self._extra_step_active():
            self._change_extra_page(delta)

    def _on_ctrl_up_key(self, _event: object) -> None:
        if self._arrow_keys_stay_in_field() or self._correction_in_results_step():
            return
        if self._active_view == "correction" and self._correction_mode_active:
            self._cycle_correction_main_task(-1)
        elif self._active_view == "scan_workshop":
            self._scan_move_page(-1)

    def _on_ctrl_down_key(self, _event: object) -> None:
        if self._arrow_keys_stay_in_field() or self._correction_in_results_step():
            return
        if self._active_view == "correction" and self._correction_mode_active:
            self._cycle_correction_main_task(1)
        elif self._active_view == "scan_workshop":
            self._scan_move_page(1)

    def _on_ctrl_e_key(self, _event: object):
        self._menu_export_scores()
        return EventResult.HANDLED

    def _zoom_active_view(self, delta: int | None):
        """Strg++/-/0: zoom the active page canvas (Korrekturmodus or Scan-Werkstatt); ``delta=None`` resets to 100 %.

        One key binding serves both views (they share the PREVIEW mode, so a
        second binding of the same key would collide); ``None`` elsewhere.
        """
        if self._active_view == "correction" and self._correction_mode_active:
            change, reset = self._change_correction_zoom, self._reset_correction_zoom
        elif self._scan_active():
            change, reset = self._change_scan_zoom, self._reset_scan_zoom
        else:
            return None
        if delta is None:
            reset()
        else:
            change(delta)
        return EventResult.HANDLED

    def _on_ctrl_plus_key(self, _event: object):
        return self._zoom_active_view(ZOOM_STEP_PERCENT)

    def _on_ctrl_minus_key(self, _event: object):
        return self._zoom_active_view(-ZOOM_STEP_PERCENT)

    def _on_ctrl_zero_key(self, _event: object):
        return self._zoom_active_view(None)

    def _on_ctrl_c_key(self, _event: object):
        if self._active_view != "correction" or not self._correction_mode_active:
            return None
        self._copy_selected_correction_annotation()
        return EventResult.HANDLED

    def _on_ctrl_x_key(self, _event: object):
        if self._active_view != "correction" or not self._correction_mode_active:
            return None
        self._cut_selected_correction_annotation()
        return EventResult.HANDLED

    def _on_ctrl_v_key(self, _event: object):
        if self._active_view != "correction" or not self._correction_mode_active:
            return None
        self._paste_correction_annotation()
        return EventResult.HANDLED

    def _commit_points_if_possible(self) -> bool:
        """Save the points form (correction mode: points and comment of the current task).

        Not re-entrant (`CommitGuard`, its return contract): ``False`` only if
        an input was rejected with a message, ``True`` if saved or nothing
        to save.
        """
        return self._points_commit_guard.run(self._commit_points_once)

    def _commit_points_once(self) -> bool:
        """One commit attempt of `_commit_points_if_possible` (same return contract, see there)."""
        if self._correction_mode_active:
            score_ok = self._save_current_correction_score()
            comment_ok = self._save_current_correction_comment()
            return score_ok and comment_ok
        if not self._controller or not self._current_exam or not self._current_exam.students:
            return True
        student = self._current_exam.students[self._student_cursor]
        return self._controller.save_score_immediate(
            exam=self._current_exam,
            student_id=student.student_id,
            task_code=self._task_code_var.get(),
            points_text=self._points_var.get(),
            max_points_text=self._max_points_var.get(),
        )

    def _current_canvas_context(self) -> tuple[StudentExam, int] | None:
        if self._current_exam is None:
            return None
        if self._extra_mode_active and self._extra_sequence:
            student_index, page_number = self._extra_sequence[self._extra_cursor]
            return self._current_exam.students[student_index], page_number
        student = self._get_reading_student()
        if student is None:
            return None
        return student, self._reading_page

    def _rerender_active_page(self) -> None:
        if self._extra_mode_active:
            self._render_current_extra_page()
            return
        self._render_current_reading_page()
