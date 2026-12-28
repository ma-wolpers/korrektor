from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from pathlib import Path

from bw_gui.files import atomic_write_bytes, query, read_bytes

from korrektor.core.domain.models import ExamProject
from korrektor.core.ports.repositories import ScoreRepository


SCORES_FILENAME = "korrektor_scores.csv"
"""Per-exam score file, stored in the exam folder next to ``korrektor_klausur.json``."""

class CsvScoreRepository(ScoreRepository):
    BASE_HEADER = ["student_id", "student_name"]

    def save_score(
        self,
        *,
        exam: ExamProject,
        student_id: str,
        task_code: str,
        points: float,
        max_points: float,
    ) -> None:
        csv_path = Path(exam.folder_path) / SCORES_FILENAME
        rows, task_columns = self._read_rows(csv_path)

        student_name = next((s.display_name for s in exam.students if s.student_id == student_id), student_id)

        points_col = f"{task_code}_points"
        max_col = f"{task_code}_max"
        if points_col not in task_columns:
            task_columns.append(points_col)
        if max_col not in task_columns:
            task_columns.append(max_col)

        updated = False
        for row in rows:
            if row["student_id"] == student_id:
                row["student_name"] = student_name
                row[points_col] = f"{points:.2f}"
                row[max_col] = f"{max_points:.2f}"
                updated = True
                break

        if not updated:
            new_row = {
                "student_id": student_id,
                "student_name": student_name,
            }
            for column in task_columns:
                new_row[column] = ""
            new_row[points_col] = f"{points:.2f}"
            new_row[max_col] = f"{max_points:.2f}"
            rows.append(
                new_row
            )

        self._atomic_write(csv_path, rows, task_columns)

    def delete_score(self, *, exam: ExamProject, student_id: str, task_code: str) -> None:
        """Empty the points and max cell of one person and task; the file is not touched if nothing is stored.

        The columns stay (other persons may have values); an empty cell is "unscored",
        exactly what `load_scores` already reads it as.
        """
        csv_path = Path(exam.folder_path) / SCORES_FILENAME
        rows, task_columns = self._read_rows(csv_path)
        points_col = f"{task_code}_points"
        row = next((item for item in rows if item.get("student_id") == student_id), None)
        if row is None or not str(row.get(points_col, "") or "").strip():
            return
        row[points_col] = ""
        row[f"{task_code}_max"] = ""
        self._atomic_write(csv_path, rows, task_columns)

    def load_scores(self, *, exam: ExamProject) -> dict[str, dict[str, float]]:
        """Read every stored points value, keyed by student_id then task_code.

        Used by the Supersymbol filter (Korrekturmodus) to evaluate a
        points condition across all students without re-parsing the CSV
        per student/task lookup. Rows/columns with a missing or
        non-numeric points value are simply omitted for that task_code -
        callers must treat an absent task_code as "no score recorded yet",
        never as 0.
        """
        csv_path = Path(exam.folder_path) / SCORES_FILENAME
        rows, task_columns = self._read_rows(csv_path)
        points_columns = [column for column in task_columns if column.endswith("_points")]

        scores: dict[str, dict[str, float]] = {}
        for row in rows:
            student_id = row.get("student_id", "").strip()
            if not student_id:
                continue
            student_scores: dict[str, float] = {}
            for column in points_columns:
                raw_value = row.get(column, "").strip()
                if not raw_value:
                    continue
                try:
                    student_scores[column[: -len("_points")]] = float(raw_value)
                except ValueError:
                    continue
            if student_scores:
                scores[student_id] = student_scores
        return scores

    def write_renamed_copy(self, folder: Path, target_folder: Path, persons: Mapping[str, tuple[str, str]]) -> None:
        """Copy the points of ``folder`` for other ids and names.

        Args:
            folder: Exam folder to read.
            target_folder: Where the copy goes; none is written without points.
            persons: ``{student_id: (new id, new name)}`` in the order of the copy.
                Rows of anybody else are left out (e.g. a submission deleted earlier).
        """
        rows, task_columns = self._read_rows(folder / SCORES_FILENAME)
        by_id = {row.get("student_id", "").strip(): row for row in rows}
        renamed = [
            {**by_id[student_id], "student_id": new_id, "student_name": new_name}
            for student_id, (new_id, new_name) in persons.items()
            if student_id in by_id
        ]
        if renamed:
            self._atomic_write(target_folder / SCORES_FILENAME, renamed, task_columns)

    def load_recorded_max_points(self, *, exam: ExamProject) -> dict[str, tuple[float, int]]:
        """``{task_code: (max_points stored with the scores, number of persons scored)}``.

        Only rows with a points value count. Used when a task code is
        created (again): old scores in the CSV must never be silently reused
        with a different maximum (rule A5 - the CSV itself is never deleted).
        """
        csv_path = Path(exam.folder_path) / SCORES_FILENAME
        rows, task_columns = self._read_rows(csv_path)
        recorded: dict[str, tuple[float, int]] = {}
        for column in task_columns:
            if not column.endswith("_points"):
                continue
            code = column[: -len("_points")]
            for row in rows:
                if not row.get(column, "").strip():
                    continue
                try:
                    max_points = float(row.get(f"{code}_max", "").strip())
                except ValueError:
                    continue
                previous = recorded.get(code)
                recorded[code] = (previous[0] if previous else max_points, (previous[1] if previous else 0) + 1)
        return recorded

    def _read_rows(self, csv_path: Path) -> tuple[list[dict[str, str]], list[str]]:
        """Rows and task columns of the score file (none if it does not exist).

        The bytes are decoded as they are (no newline translation), so quoted cells
        keep their exact content, as with ``open(newline="")`` before.
        """
        if not query.exists(csv_path):
            return [], []
        reader = csv.DictReader(io.StringIO(read_bytes(csv_path).decode("utf-8"), newline=""))
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])
        task_columns = [name for name in fieldnames if name not in self.BASE_HEADER]
        return rows, task_columns

    def _atomic_write(self, csv_path: Path, rows: list[dict[str, str]], task_columns: list[str]) -> None:
        """Write all rows (header = base columns + sorted task columns) atomically, ``excel`` dialect (CRLF)."""
        header = self.BASE_HEADER + sorted(task_columns)
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=header)
        writer.writeheader()
        for row in rows:
            for column in header:
                row.setdefault(column, "")
            writer.writerow(row)
        atomic_write_bytes(csv_path, buffer.getvalue().encode("utf-8"))
