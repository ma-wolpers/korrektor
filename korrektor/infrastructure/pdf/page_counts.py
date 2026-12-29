"""Do the PDFs still have the pages the exam data expect? The one comparison of both.

They drift apart if a PDF is replaced outside Korrektor, or if a cloud client
brings PDF and exam file from different moments. The Scan-Werkstatt would then
write only the pages it knows of, so it has to notice first.

GRENZE: Only the number is compared. A PDF exchanged for another one with the
same number of pages goes unnoticed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from korrektor.core.domain.models import StudentExam
from korrektor.infrastructure.pdf.pdf_document_writer import ends_with_stats_page
from korrektor.infrastructure.pdf.pdf_io import open_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly


@dataclass(frozen=True, slots=True)
class PageCountMismatch:
    """One person whose PDF does not fit the exam data.

    ``actual``: pages of the scan in the PDF, without an appended
    Auswertungsseite; ``None`` if the PDF is missing or unreadable.
    """

    student: StudentExam
    actual: int | None

    def text(self) -> str:
        """``"Anna: Die PDF hat 5 Seiten, erwartet sind 4."``"""
        if self.actual is None:
            return f"{self.student.display_name}: Die PDF fehlt oder ist nicht lesbar."
        pages = "1 Seite" if self.actual == 1 else f"{self.actual} Seiten"
        return f"{self.student.display_name}: Die PDF hat {pages}, erwartet {'ist' if self.student.pdf_page_count == 1 else 'sind'} {self.student.pdf_page_count}."


def page_count_mismatches(folder: Path, students: Iterable[StudentExam], sources: Mapping[str, Path] | None = None) -> list[PageCountMismatch]:
    """Everyone in ``students`` whose PDF has another number of pages than the exam data say.

    Args:
        folder: The exam folder with the working PDFs.
        students: The persons to check.
        sources: ``{student_id: PDF to look at instead of the working one}``,
            e.g. a backup that is about to come back.
    """
    found = []
    for student in students:
        actual = scan_page_count((sources or {}).get(student.student_id, folder / student.pdf_filename))
        if actual != student.pdf_page_count:
            found.append(PageCountMismatch(student, actual))
    return found


def scan_page_count(path: Path) -> int | None:
    """Pages of the scan in ``path``, ``None`` if it cannot be read.

    An appended Auswertungsseite is recognised by its marker in the file, not
    by the exam data: whether both agree is checked where that page is changed.
    """
    document = None
    try:
        document = open_pdf(path)
        return document.page_count - (1 if ends_with_stats_page(document) else 0)
    except Exception:
        return None
    finally:
        close_quietly(document)
