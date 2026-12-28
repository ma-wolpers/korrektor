from __future__ import annotations

import csv
import io
from pathlib import Path

from bw_gui.files import atomic_write_bytes, query, read_bytes

from korrektor.core.domain.models import ExamProject
from korrektor.core.ports.repositories import ScoreExportRepository


def score_export_filename(exam: ExamProject) -> str:
    """File name proposed for the export; it is saved into the exam folder, so deletion looks for it there (`exam_erasure`)."""
    return f"{exam.exam_name}_punkte_export.csv" if exam.exam_name.strip() else "punkte_export.csv"


class CsvScoreExportRepository(ScoreExportRepository):
    def export_scores(
        self,
        *,
        exam: ExamProject,
        output_csv: Path,
    ) -> None:
        task_codes, task_max_points = self._ordered_task_codes_and_max_points(exam)

        source_scores = self._read_scores(Path(exam.folder_path) / "korrektor_scores.csv")
        header = ["student_id", "student_name", *task_codes]
        rows: list[dict[str, str]] = []

        max_row = {"student_id": "", "student_name": "MAX"}
        for task_code in task_codes:
            max_row[task_code] = f"{task_max_points.get(task_code, 0.0):g}"
        rows.append(max_row)

        for student in exam.students:
            source_row = source_scores.get(student.student_id, {})
            row = {
                "student_id": student.student_id,
                "student_name": student.display_name,
            }
            for task_code in task_codes:
                row[task_code] = str(source_row.get(f"{task_code}_points", "") or "").strip()
            rows.append(row)

        self._atomic_write(output_csv, header, rows)

    @staticmethod
    def _ordered_task_codes_and_max_points(exam: ExamProject) -> tuple[list[str], dict[str, float]]:
        ordered_codes: list[str] = []
        max_points_by_code: dict[str, float] = {}
        for task in exam.tasks:
            code = task.code.strip().upper()
            if code and code not in max_points_by_code:
                ordered_codes.append(code)
                max_points_by_code[code] = float(task.max_points)
        return ordered_codes, max_points_by_code

    @staticmethod
    def _read_scores(csv_path: Path) -> dict[str, dict[str, str]]:
        """Rows of the exam's score file by ``student_id`` (empty if it does not exist)."""
        if not query.exists(csv_path):
            return {}
        reader = csv.DictReader(io.StringIO(read_bytes(csv_path).decode("utf-8"), newline=""))
        return {
            str(row.get("student_id", "") or "").strip(): row
            for row in reader
            if str(row.get("student_id", "") or "").strip()
        }

    @staticmethod
    def _atomic_write(output_csv: Path, header: list[str], rows: list[dict[str, str]]) -> None:
        """Write the export atomically (folder created, ``excel`` dialect with CRLF)."""
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=header)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        atomic_write_bytes(output_csv, buffer.getvalue().encode("utf-8"))
