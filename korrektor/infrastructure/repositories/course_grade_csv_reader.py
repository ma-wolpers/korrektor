"""Liest eine Noten-CSV (z. B. aus Kartographs „Spalte als CSV exportieren“) von der Platte.

Nur Datei und Zeichensatz; was in der Datei steht, wertet
``core/domain/course_grade_import.parse_grade_table`` aus.
"""

from __future__ import annotations

from pathlib import Path

from bw_gui.files import read_bytes

from korrektor.core.domain.course_grade_import import GradeTable, parse_grade_table


def decode_csv_text(data: bytes) -> str:
    """Text der Datei: UTF-8 (mit oder ohne BOM, Kartograph schreibt mit), sonst Windows-1252 (Excel „CSV (Trennzeichen-getrennt)“).

    Args:
        data: Dateiinhalt.
    """
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_grade_table(path: Path) -> GradeTable:
    """Liest und prüft die Noten-CSV unter *path*.

    Args:
        path: Gewählte Datei.

    Raises:
        bw_gui.files.FileServiceError: Datei nicht lesbar.
        GradeTableError: Inhalt ist keine Notentabelle (Text für die Nutzerin).
    """
    return parse_grade_table(decode_csv_text(read_bytes(path)))
