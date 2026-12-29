"""Hintergrund-Takt: the working PDFs follow the marks by themselves, one PDF per quiet moment.

When: only in the correction view, and only after ``IDLE_SECONDS`` without a
change and without keyboard or mouse input (bw-gui `user_idle_ms`, system-wide;
no own bindings - the event contracts forbid them, and a binding in front
that stops a key would hide it). A change is noticed by a cheap
signature - exam id, the open exam's ``updated_at`` (every mark, region and
undo/redo step saves the exam) and the score file's ``mtime`` (points, which
Superpositions show) - polled every ``POLL_MS``; nothing has to call in.
What: `MainWindowPdfMarkSyncMixin._write_next_pending_pdf` - at most one PDF
per tick, without dialogs and without saving the exam. Paused while a mark is
dragged, a Tk grab is active (open dropdown, modal popup) or a foreground write
("PDFs jetzt schreiben", batch export) is running. All of it runs in the Tk
thread (PyMuPDF and the preview's document cache stay single-threaded).

"Spätestens" points write everything still pending in the foreground
(`_flush_pending_pdfs`, failures only in the status line): leaving the
correction, closing or switching the exam, closing the app. The batch export
uses "PDFs jetzt schreiben" with its dialogs instead and stops on a failure.

GRENZE(pdf-takt): the write runs in the Tk thread - a large PDF can halt the
window for about 0.2-0.5 s, which is why it waits for a quiet moment.
GRENZE(pdf-takt): every written PDF is uploaded again by a cloud client; the
quiet period bundles several marks into one write. A changed region geometry
rewrites every PDF that can hold marks of that region.
GRENZE(pdf-takt): a synced copy whose ``mtime`` the cloud client does not keep
counts as changed and is rewritten once on the other computer.
"""

from __future__ import annotations

import time
from pathlib import Path

from bw_gui.files import FileServiceError, file_entry
from bw_gui.runtime import ui, user_idle_ms

from korrektor.adapters.gui.main_window_pdf_mark_sync import pdf_status_text
from korrektor.infrastructure.repositories.csv_score_repository import SCORES_FILENAME

IDLE_SECONDS = 3.0
POLL_MS = 1000
NEXT_PDF_MS = 150


class MainWindowPdfMarkBackgroundMixin:
    """Schedules the background writer and the "spätestens" writes; owns the PDF status text."""

    def _init_pdf_mark_background(self) -> None:
        """State and the first tick (once, from ``build_content``).

        ``_pdf_sync_auto`` switches the timer's work off (tests drive
        `_pdf_sync_step` directly); ``_pdf_sync_clock`` and
        ``_pdf_sync_user_idle_ms`` are replaceable for the same reason.
        """
        self._pdf_sync_auto = True
        self._pdf_sync_clock = time.monotonic
        self._pdf_sync_user_idle_ms = lambda: user_idle_ms(self)
        self._pdf_sync_failed: dict[str, tuple[str, str]] = {}  # PDF -> its fingerprint then, and why
        self._pdf_sync_signature: tuple | None = None
        self._pdf_sync_dirty = False
        self._pdf_sync_changed_at = 0.0
        self._pdf_sync_foreground = False
        self._pdf_sync_after_id: str | None = None
        self._pdf_status_var = ui.StringVar(value="")
        self._schedule_pdf_sync(POLL_MS)

    def _schedule_pdf_sync(self, delay_ms: int) -> None:
        if self._pdf_sync_after_id is None:
            self._pdf_sync_after_id = self.after(delay_ms, self._pdf_sync_tick)

    def _pdf_sync_tick(self) -> None:
        """Timer callback: one step (if switched on), then the next tick - an error never ends the loop."""
        self._pdf_sync_after_id = None
        delay = POLL_MS
        try:
            if self._pdf_sync_auto:
                delay = self._pdf_sync_step()
        except Exception as exc:
            self._pdf_status_var.set("PDFs: Prüfen fehlgeschlagen")
            self._status_var.set(f"PDFs im Hintergrund nicht geprüft: {exc}")
        finally:
            self._schedule_pdf_sync(delay)

    def _pdf_sync_step(self) -> int:
        """Notice changes, wait for quiet, write one pending PDF; returns the delay in ms until the next step."""
        if self._current_exam is None or self._controller is None or not self._correction_mode_active:
            return POLL_MS
        now = self._pdf_sync_clock()
        signature = self._pdf_sync_current_signature()
        if signature != self._pdf_sync_signature:
            first_look = self._pdf_sync_signature is None or self._pdf_sync_signature[0] != signature[0]
            self._pdf_sync_signature = signature
            self._pdf_sync_dirty = True
            self._pdf_sync_changed_at = now
            self._pdf_status_var.set("PDFs werden geprüft …" if first_look else "PDFs: Änderung ausstehend")
            return POLL_MS
        if not self._pdf_sync_dirty or self._pdf_sync_busy() or not self._pdf_sync_quiet(now):
            return POLL_MS
        failed_before = set(self._pdf_sync_failed)
        status = self._write_next_pending_pdf()
        for pdf in set(self._pdf_sync_failed) - failed_before:
            self._status_var.set(f"{pdf} ließ sich nicht schreiben ({self._pdf_sync_failed[pdf][1]})")
        self._pdf_sync_dirty = status.pending > 0
        self._pdf_status_var.set(pdf_status_text(status))
        return NEXT_PDF_MS if status.pending else POLL_MS

    def _pdf_sync_quiet(self, now: float) -> bool:
        """``IDLE_SECONDS`` since the last change and since the last input (unknown input idle: the change alone counts)."""
        idle_ms = self._pdf_sync_user_idle_ms()
        user_quiet = idle_ms is None or idle_ms >= IDLE_SECONDS * 1000
        return user_quiet and now - self._pdf_sync_changed_at >= IDLE_SECONDS

    def _pdf_sync_current_signature(self) -> tuple:
        """``(exam_id, updated_at, score file mtime_ns)`` - changes with every saved change that can alter a PDF."""
        exam = self._current_exam
        try:
            scores = file_entry(Path(exam.folder_path) / SCORES_FILENAME)  # None: no scores yet
        except FileServiceError:
            scores = None
        scores_mtime = scores.mtime_ns if scores is not None else None
        return exam.exam_id, exam.updated_at, scores_mtime

    def _pdf_sync_busy(self) -> bool:
        """Something that must not be interrupted by a write: a drag, a text being typed on the page, a grab (dropdown, modal popup), a foreground write."""
        if self._pdf_sync_foreground or self._mark_gesture is not None or self._mark_text_editor.is_open:
            return True
        try:
            return self.grab_current() is not None
        except Exception:
            return True

    def _flush_pending_pdfs(self) -> None:
        """"Spätestens" point: write every pending PDF of the open exam now, without questions.

        Skipped without an open exam or when its file is gone (deleted
        storage: a save of the updated texts would bring it back). Failures
        only go to the status line - the marks are safe in the exam file and
        the PDF stays pending for the next write.
        """
        if self._current_exam is None or self._controller is None:
            return
        self._leave_mark_text()
        if file_entry(self.deps.exam_repository.exam_file_for(self._current_exam)) is None:
            return
        try:
            result = self._write_pending_pdfs()
        except Exception as exc:
            self._status_var.set(f"PDFs nicht aktualisiert: {exc}")
            return
        if result.failures:
            self._status_var.set("PDFs nicht aktualisiert: " + "; ".join(result.failures))

    def _on_main_window_close(self) -> bool:
        """``on_close`` of the window: stop the timer and write what is still pending; never blocks closing."""
        if self._pdf_sync_after_id is not None:
            try:
                self.after_cancel(self._pdf_sync_after_id)
            except Exception:
                pass
            self._pdf_sync_after_id = None
        self._pdf_sync_auto = False
        self._flush_pending_pdfs()
        return True
