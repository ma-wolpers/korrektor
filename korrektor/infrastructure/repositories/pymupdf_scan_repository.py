from __future__ import annotations

from pathlib import Path

from bw_gui.files import find_files

from korrektor.core.ports.repositories import PdfScanRepository
from korrektor.infrastructure.pdf.pdf_io import open_pdf


class PyMuPdfScanRepository(PdfScanRepository):
    def scan_exam_folder(self, folder_path: Path) -> list[tuple[str, int]]:
        pdf_files = find_files(folder_path, "*.pdf")
        entries: list[tuple[str, int]] = []
        for pdf_file in pdf_files:
            with open_pdf(pdf_file) as document:
                entries.append((pdf_file.name, document.page_count))
        return entries
