"""Exam state next to the PDF backups, so originals can come back even after a restart.

Every PDF swap (`pdf_replacement`) leaves its originals in
``.korrektor_originale/<aid>/roh/``. ``stand.json`` beside them says what the
exam looked like at that moment; together they are a *restore point*: "the
state before this step". The backups hold only the PDFs that step changed, so
the state before step N takes each person's PDF from the earliest step from N
on that changed it - or the working PDF, if none did (`pdfs_before`).

A step taken back with Strg+Z is no restore point: its results lie in
``bearbeitet/`` then, and the exam is already in the state before it.

GRENZE: Backups from before 2026-12-25 have no ``stand.json`` and are not
offered. A deleted and newly created ``korrektor_klausur.json`` is another exam
(new ``exam_id``); points of the old one are not offered either.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bw_gui.files import atomic_write_json, list_entries, query, read_json_or_default

from korrektor.core.domain.evaluation_snapshot import EvaluationDigests
from korrektor.core.domain.models import StudentExam
from korrektor.infrastructure.pdf.page_counts import scan_page_count
from korrektor.infrastructure.pdf.page_editing import PageSource
from korrektor.infrastructure.pdf.pdf_replacement import BACKUP_DIR_NAME, ReplacementRecord, file_hash

POINT_FILENAME = "stand.json"
FORMAT_VERSION = 1


@dataclass(frozen=True)
class SavedPdf:
    """One original of a step: whose it is, where it lies, and its SHA-256."""

    student_id: str
    backup: Path
    content_hash: str
    edited: Path


@dataclass(frozen=True)
class RestorePoint:
    """The state before one step. ``exam`` is the raw exam payload; the digests say what was corrected (`evaluation_snapshot`)."""

    folder: Path
    created_at: datetime
    description: str
    exam: dict[str, Any]
    evaluation_before: EvaluationDigests
    evaluation_after: EvaluationDigests
    pdfs: tuple[SavedPdf, ...]

    @property
    def key(self) -> str:
        """Unique name of the step within the exam folder."""
        return self.folder.name

    def label(self) -> str:
        """``"25.12.2026, 14:03 Uhr"`` in local time."""
        return self.created_at.astimezone().strftime("%d.%m.%Y, %H:%M Uhr")


def point_file(action_dir: Path) -> Path:
    """Where the exam state of the step ``action_dir`` is stored."""
    return action_dir / POINT_FILENAME


def write_restore_point(
    action_dir: Path, *, description: str, exam: dict[str, Any], evaluation: tuple[EvaluationDigests, EvaluationDigests], records: Sequence[ReplacementRecord]
) -> None:
    """Store the state before a step.

    Args:
        action_dir: The step's backup folder.
        description: What the step does (as in the undo text).
        exam: Exam payload from before the step.
        evaluation: Digests ``(before, after)`` the step.
        records: The swapped files; their targets are named as in ``exam``.
    """
    owner = {student["pdf_filename"]: student["student_id"] for student in exam["students"]}
    payload = {
        "version": FORMAT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "description": description,
        "exam": exam,
        "evaluation_before": evaluation[0],
        "evaluation_after": evaluation[1],
        "pdfs": [
            {
                "student_id": owner[record.target.name],
                "backup": record.original_backup.relative_to(action_dir).as_posix(),
                "edited": record.edited_backup.relative_to(action_dir).as_posix(),
                "sha256": record.original_hash,
            }
            for record in records
        ],
    }
    atomic_write_json(point_file(action_dir), payload)


def list_restore_points(folder: Path, exam_id: str) -> list[RestorePoint]:
    """The restore points of ``exam_id`` in the exam folder, oldest first; steps that were taken back are left out."""
    root = folder / BACKUP_DIR_NAME
    if not query.exists(root):
        return []
    points = [point for entry in list_entries(root) if entry.is_dir and (point := _read_point(entry.path)) is not None]
    active = [point for point in points if str(point.exam.get("exam_id", "")) == exam_id and not any(query.exists(pdf.edited) for pdf in point.pdfs)]
    return sorted(active, key=lambda point: point.created_at)


def _read_point(action_dir: Path) -> RestorePoint | None:
    """The restore point in ``action_dir``; ``None`` if there is none or it cannot be read."""
    raw = read_json_or_default(point_file(action_dir), None, tolerate={"missing", "unreadable", "invalid"})
    try:
        if raw is None or raw["version"] != FORMAT_VERSION:
            return None
        return RestorePoint(
            folder=action_dir,
            created_at=datetime.fromisoformat(raw["created_at"]),
            description=str(raw["description"]),
            exam=dict(raw["exam"]),
            evaluation_before=dict(raw["evaluation_before"]),
            evaluation_after=dict(raw["evaluation_after"]),
            pdfs=tuple(
                SavedPdf(str(item["student_id"]), action_dir / item["backup"], str(item["sha256"]), action_dir / item["edited"]) for item in raw["pdfs"]
            ),
        )
    except (KeyError, TypeError, ValueError):
        return None


class MissingBackupError(Exception):
    """Originals are gone or damaged; ``names`` are the persons concerned."""

    def __init__(self, names: list[str]) -> None:
        super().__init__(", ".join(names))
        self.names = names


def pdfs_before(points: Sequence[RestorePoint], folder: Path, students: Sequence[StudentExam]) -> dict[str, Path]:
    """``{student_id: file with the PDF as it was before points[0]}`` for everyone of ``students`` it changed since.

    A backup counts only with its recorded hash. If it is not there but the
    working PDF has that hash, the original was already put back by hand, and
    the working PDF is the source.

    Args:
        points: The wanted restore point and all later ones, oldest first.
        folder: The exam folder.
        students: Today's persons with today's file names.

    Raises:
        MissingBackupError: Neither place has the original of someone.
    """
    wanted: dict[str, SavedPdf] = {}
    for point in points:
        for pdf in point.pdfs:
            wanted.setdefault(pdf.student_id, pdf)
    found: dict[str, Path] = {}
    missing: list[str] = []
    for student in students:
        pdf = wanted.get(student.student_id)
        if pdf is None or not _known_then(points[0].exam, student.student_id):
            continue
        source = next((path for path in (pdf.backup, folder / student.pdf_filename) if _has_hash(path, pdf.content_hash)), None)
        if source is None:
            missing.append(student.display_name)
        else:
            found[student.student_id] = source
    if missing:
        raise MissingBackupError(missing)
    return found


@dataclass(frozen=True)
class SavedVersion:
    """One earlier PDF of one person, whose pages can be brought back one by one.

    Attributes:
        point: The step that replaced this version.
        untouched: The version from before the first of these steps.
        pages: Its pages, without an appended Auswertungsseite.
        missing_pages: Places entered as missing at that moment.
    """

    point: RestorePoint
    untouched: bool
    pages: tuple[PageSource, ...]
    missing_pages: tuple[int, ...]


def saved_versions(points: Sequence[RestorePoint], student_id: str) -> list[SavedVersion]:
    """Every readable earlier version of the person's PDF, oldest first; the same file twice counts once.

    Damaged or missing backups are left out: unlike `pdfs_before`, nothing here
    depends on having all of them.

    Args:
        points: All restore points of the exam, oldest first.
        student_id: The person.
    """
    saved = [(point, pdf) for point in points for pdf in point.pdfs if pdf.student_id == student_id]
    versions: list[SavedVersion] = []
    seen: set[str] = set()
    for index, (point, pdf) in enumerate(saved):
        if pdf.content_hash in seen or not _has_hash(pdf.backup, pdf.content_hash):
            continue
        seen.add(pdf.content_hash)
        count = scan_page_count(pdf.backup)
        if not count:
            continue
        then = next((student for student in point.exam["students"] if student.get("student_id") == student_id), {})
        versions.append(
            SavedVersion(point, index == 0, tuple(PageSource(pdf.backup, page) for page in range(1, count + 1)), tuple(then.get("missing_pages") or ()))
        )
    return versions


def _known_then(exam: Mapping[str, Any], student_id: str) -> bool:
    """Whether the person belonged to the exam at that moment (a later one keeps today's pages)."""
    return any(student.get("student_id") == student_id for student in exam.get("students", []))


def _has_hash(path: Path, content_hash: str) -> bool:
    """True if ``path`` exists and has exactly this content."""
    return query.exists(path) and file_hash(path) == content_hash
