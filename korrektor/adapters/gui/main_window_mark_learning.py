"""Learn from confirmed regions how the task marks look: from the open exam by itself, from earlier ones on request.

The samples of the open exam are derived from its saved regions, never
collected on the way: whenever a run starts or the exam is closed, the pages read
in this session are looked at again and replace what was known about them. So
an undone or corrected region is right in the store as well.
"""

from __future__ import annotations

from collections.abc import Generator

from bw_gui.files import FileServiceError
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.sliced_run import SlicedRun
from korrektor.core.domain.mark_samples import MarkSample, page_key
from korrektor.core.domain.mark_suggestions import SettledFrame
from korrektor.core.domain.models import ExamProject
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.mark_classifier import load_classifier
from korrektor.infrastructure.imaging.mark_learning import samples_from
from korrektor.infrastructure.imaging.mark_reading_run import Place, read_places

_TITLE = "Aus bisherigen Klausuren lernen"
_PAGES_PER_MINUTE = 45


def saved_frames(exam: ExamProject, pdf: str) -> list[SettledFrame]:
    """The saved Einzelseiten-Bereiche of one person."""
    return [
        SettledFrame(region.page_number, (region.box.x0, region.box.y0, region.box.x1, region.box.y1), tuple(region.task_codes))
        for region in exam.regions
        if region.student_pdf == pdf and region.task_codes
    ]


def samples_of_exam(exam: ExamProject, pages: dict) -> list[MarkSample]:
    """What the read ``pages`` (`Place` -> `ReadPlaces`) of an exam teach."""
    samples: list[MarkSample] = []
    for (pdf, number), read in pages.items():
        frames = [frame for frame in saved_frames(exam, pdf) if frame.page == number]
        samples += samples_from(read, frames, page_key(exam.exam_id, pdf, number))
    return samples


class MainWindowMarkLearningMixin:
    """Learning from the open exam and the menu entries "Aus bisherigen Klausuren lernen…" and "Gelerntes löschen…"."""

    def _learn_from_open_exam(self) -> None:
        """Bring the store up to date for all pages read in this session; quick, no page is read again."""
        exam, pages = self._current_exam, self._read_pages
        if exam is None or not pages:
            return
        keys = {page_key(exam.exam_id, pdf, number) for pdf, number in pages}
        try:
            self.deps.mark_sample_repository.replace_pages(keys, samples_of_exam(exam, pages))
        except FileServiceError as exc:  # closing the exam must not fail because of this
            self._status_var.set(f"Gelernte Handschrift nicht gespeichert: {exc}")

    def _learn_menu_label(self) -> str:
        """Menu text: start, or stop with the progress."""
        return "Handschrift aus bisherigen Klausuren lernen…" if self._learn_run is None else f"Lernen abbrechen ({self._learn_progress})"

    def _cancel_learning(self) -> bool:
        """Stop learning from earlier exams, nothing is stored; ``True`` if it was running."""
        run, self._learn_run = self._learn_run, None
        if run is None:
            return False
        run.cancel()
        self._status_var.set("Lernen abgebrochen – nichts verändert")
        return True

    def _menu_learn_from_exams(self) -> None:
        """Ask, then read all pages with Einzelseiten-Bereiche of all exams in the list; while that runs, stop it."""
        if self._cancel_learning():
            return
        if self._auto_run is not None:
            messagebox.showinfo(_TITLE, "Es werden gerade Aufgaben erkannt. Bitte warten oder mit Esc abbrechen.")
            return
        exams = self._exams_to_learn_from()
        count = sum(len(places) for _exam, places in exams)
        if not count:
            messagebox.showinfo(_TITLE, "Keine Klausur der Übersicht hat Einzelseiten-Bereiche.")
            return
        minutes = max(1, round(count / _PAGES_PER_MINUTE))
        if not messagebox.askyesno(
            _TITLE,
            f"{count} Seite(n) aus {len(exams)} Klausur(en) lesen? Das dauert etwa {minutes} Minute(n), du kannst weiterarbeiten.\n\n"
            "Gespeichert werden nur kleine Bilder der Marken wie „2a)“, ohne Namen und nur auf diesem Rechner.",
        ):
            return
        self._learn_run = SlicedRun(
            self.root,
            self._read_exams(exams),
            on_progress=self._show_learn_progress,
            on_done=self._finish_learning,
            on_failed=self._learning_failed,
        )
        self._learn_progress = "startet"
        self._status_var.set(self._learn_progress)
        self._learn_run.start()

    def _show_learn_progress(self, progress: Progress) -> None:
        """Progress for menu and status line; there it never replaces a message of what the user does meanwhile."""
        shown = self._status_var.get() == self._learn_progress
        self._learn_progress = str(progress)
        if shown:
            self._status_var.set(self._learn_progress)

    def _learning_failed(self, exc: Exception) -> None:
        """Reading raised: nothing was stored."""
        self._learn_run = None
        messagebox.showerror(_TITLE, f"Das Lernen ist fehlgeschlagen:\n{exc}\n\nEs wurde nichts verändert.")

    def _exams_to_learn_from(self) -> list[tuple[ExamProject, list[Place]]]:
        """Exams of the overview with Einzelseiten-Bereiche and the pages these lie on; unreadable exams are left out."""
        repository = self.deps.exam_repository
        result = []
        for exam_file in repository.list_exam_files():
            try:
                exam = repository.load_exam(exam_file)
            except Exception:
                continue
            known = {student.pdf_filename for student in exam.students}
            places = sorted({(region.student_pdf, region.page_number) for region in exam.regions if region.student_pdf in known})
            if places:
                result.append((exam, places))
        return result

    def _read_exams(self, exams: list[tuple[ExamProject, list[Place]]]) -> Generator[Progress, None, tuple[set[str], list[MarkSample], int]]:
        """Read one exam after the other with the shipped model; returns page keys, samples and the number of regions looked at.

        Only the samples are kept, not the pages, and nothing is stored before the end.
        """
        total = sum(len(places) for _exam, places in exams)
        keys: set[str] = set()
        samples: list[MarkSample] = []
        done = regions = 0
        for exam, places in exams:
            reading = read_places(places, lambda place, exam=exam: self._draw_for_reading(exam, place), load_classifier())
            while True:
                try:
                    progress = next(reading)
                except StopIteration as stop:
                    pages = stop.value
                    break
                yield Progress(done + progress.done, total, "Aus Klausuren lernen")
            done += len(places)
            keys |= {page_key(exam.exam_id, pdf, number) for pdf, number in pages}
            samples += samples_of_exam(exam, pages)
            regions += sum((pdf, frame.page) in pages for pdf in {pdf for pdf, _number in pages} for frame in saved_frames(exam, pdf))
        return keys, samples, regions

    def _finish_learning(self, result: tuple[set[str], list[MarkSample], int]) -> None:
        """Store the samples and say what it was good for."""
        self._learn_run = None
        keys, samples, regions = result
        try:
            self.deps.mark_sample_repository.replace_pages(keys, samples)
        except FileServiceError as exc:
            self._learning_failed(exc)
            return
        text = f"{regions} Bereiche gelesen, {len(samples)} Marken gelernt, {regions - len(samples)} ohne erkennbare Marke."
        self._status_var.set(text)
        messagebox.showinfo(_TITLE, f"{text}\n\n„Aufgaben erkennen…“ nutzt das Gelernte ab jetzt.")

    def _menu_forget_learned(self) -> None:
        """Delete everything learned after a question."""
        repository = self.deps.mark_sample_repository
        count = len(repository.load())
        if not count:
            messagebox.showinfo("Gelerntes löschen", "Korrektor hat noch keine Marken gelernt.")
        elif messagebox.askyesno("Gelerntes löschen", f"{count} gelernte Marken löschen? Das lässt sich nicht zurücknehmen; Klausuren bleiben unverändert."):
            repository.clear()
            self._status_var.set("Gelerntes gelöscht")
