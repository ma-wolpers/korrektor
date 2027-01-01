"""Scan-Werkstatt: PDFs whose number of pages does not fit the exam data are reported on entering and locked until solved.

Why it matters: the Werkstatt writes only the pages it knows of, so applying
edits to such a PDF would silently leave the others out.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from bw_gui.dialogs import ChoiceOption

from korrektor.adapters.gui.dialog_services import choicedialog
from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.gui.scan_workshop_session import ScanWorkshopSession
from korrektor.core.domain.page_origin import new_places, pdf_pages
from korrektor.infrastructure.pdf.page_counts import PageCountMismatch

_RESTORE, _ADOPT = "restore", "adopt"
PAGE_COUNT_LOCK = "PDF passt nicht zur Klausur (Scan-Werkstatt neu öffnen)"
"""Lock reason of these persons."""


def mismatch_question(mismatches: Sequence[PageCountMismatch]) -> str:
    """What is wrong, for whom, and what happens if nothing is chosen."""
    return (
        "PDF und Klausurdaten passen nicht zusammen:\n"
        + bullet_listing([item.text() for item in mismatches])
        + "\n\nMeist wurde die PDF außerhalb von Korrektor ersetzt, oder die Cloud ist noch nicht fertig. "
        "Mit „Abbrechen“ bleiben diese Personen in der Werkstatt gesperrt, alle anderen kannst du bearbeiten."
    )


class MainWindowScanWorkshopPageCountsMixin:
    """Compare pages whenever a Werkstatt session starts; ask only on entering."""

    def _checked_scan_session(self) -> ScanWorkshopSession:
        """A fresh session of the open exam; persons whose PDF does not fit are locked and kept in ``_scan_mismatches``."""
        exam = self._current_exam
        self._scan_mismatches = self._controller.scan_page_mismatches(exam=exam) if self._controller is not None else []
        return ScanWorkshopSession(
            exam.students,
            blocked={item.student.pdf_filename: PAGE_COUNT_LOCK for item in self._scan_mismatches},
            new_pages={student.pdf_filename: pdf_pages(student, new_places(exam, student)) for student in exam.students},
            folder=Path(exam.folder_path),
        )

    def _ask_about_page_counts(self) -> None:
        """Offer the two ways out for ``_scan_mismatches``; cancelling leaves these persons locked."""
        mismatches = self._scan_mismatches
        if not mismatches:
            return
        countable = [item for item in mismatches if item.actual is not None]
        choice = choicedialog.askchoice(
            "Seitenzahl stimmt nicht",
            mismatch_question(mismatches),
            (
                ChoiceOption(
                    _RESTORE, "Früheren Stand wiederherstellen…", "PDFs und Klausurdaten gemeinsam zurückholen.",
                    enabled=bool(self._controller.restore_points(exam=self._current_exam)),
                ),
                ChoiceOption(
                    _ADOPT, "Seitenzahl aus den PDFs übernehmen",
                    "Zusätzliche Seiten kommen ans Ende, fehlende werden am Ende als „fehlende Seite“ eingetragen. "
                    "Die Reihenfolge wird nicht geprüft: Bitte danach die Seiten ansehen.",
                    enabled=bool(countable),
                ),
            ),
        )
        if choice == _RESTORE:
            self._restore_scan_originals()
        elif choice == _ADOPT:
            updated = self._controller.adopt_page_counts_immediate(exam=self._current_exam, mismatches=countable)
            if updated is not None:
                self._show_replaced_scans(updated)
