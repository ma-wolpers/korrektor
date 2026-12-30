from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bw_gui.files import (
    FileAlreadyExistsError,
    FileParseError,
    atomic_write_bytes,
    atomic_write_json,
    delete_file,
    ensure_dir,
    move,
    query,
    read_bytes,
    read_json,
)

from korrektor.core.domain.models import ExamProject, utc_now_iso
from korrektor.core.domain.validation import ExamConflictError, validate_regions
from korrektor.core.ports.repositories import ExamRepository
from korrektor.infrastructure.repositories.csv_score_repository import SCORES_FILENAME
from korrektor.infrastructure.repositories.exam_registry import ExamRegistry
from korrektor.infrastructure.repositories.file_utils import same_directory
from korrektor.infrastructure.repositories.legacy_exam_migration import LegacyMigrationReport, migrate_legacy_index
from korrektor.core.domain.live_mark_migration import detach_live_marks
from korrektor.core.domain.schema_migration import migrate_schema
from korrektor.infrastructure.repositories.legacy_migration import migrate_legacy_area_code_references
from korrektor.infrastructure.repositories.template_copies import store_template_copies

EXAM_DATA_FILENAME = "korrektor_klausur.json"


@dataclass(frozen=True)
class ExamDataSnapshot:
    """Everything "Klausurdaten im Ordner löschen" removes, for an exact undo.

    ``exam_bytes``/``scores_bytes`` are the raw file contents (``scores_bytes``
    is ``None`` if there was no score file); ``registered`` says whether the
    exam was in the Klausurliste.
    """

    exam_file: Path
    exam_id: str
    exam_bytes: bytes
    scores_bytes: bytes | None
    registered: bool


class ExamFolderMissingError(ValueError):
    """A registered exam's folder or its ``korrektor_klausur.json`` is gone (reported, never crashes the overview)."""


class JsonExamRepository(ExamRepository):
    """Exam storage: the exam folder is the single source of all exam data.

    Each exam lives in ``<Klausurordner>/korrektor_klausur.json`` next to its
    PDFs and ``korrektor_scores.csv``, so copying/syncing the folder carries
    everything. The index directory (``index_root``) only holds the discovery
    list `ExamRegistry` (``known_exams.json``) and, until migrated, legacy
    ``<exam_id>.json`` files of the old central storage.

    ``folder_path`` contract: on load it is always derived from where the
    file actually is; the stored value is never read as truth. On save it is
    rewritten to the current folder, so a stale absolute path survives at
    most until the next save and never becomes authoritative.

    Crash-atomicity is not guaranteed for multi-step operations (save +
    registry update): a hard crash between them leaves an unregistered but
    intact folder file, which "Neue Klausur" can adopt again.
    """

    def __init__(self, index_root: Path) -> None:
        """Use ``index_root`` for the discovery registry (created if missing)."""
        self.set_index_root(index_root)

    @property
    def index_root(self) -> Path:
        """Directory holding ``known_exams.json`` (and legacy files until migrated)."""
        return self._index_root

    @property
    def registry(self) -> ExamRegistry:
        """The discovery registry of the current index directory."""
        return self._registry

    def set_index_root(self, index_root: Path) -> None:
        """Switch to another index directory (the registry file there is used from now on)."""
        normalized = ensure_dir(query.real_path(index_root))
        self._index_root = normalized
        self._registry = ExamRegistry(normalized)

    @staticmethod
    def exam_file_for_folder(folder: Path) -> Path:
        """Return the exam data file of ``folder`` (whether or not it exists)."""
        return query.real_path(folder) / EXAM_DATA_FILENAME

    @staticmethod
    def exam_file_exists(exam_file: Path) -> bool:
        """See `ExamRepository.exam_file_exists` (the file layer answers, the core never asks the disk)."""
        return query.exists(exam_file)

    def exam_file_for(self, exam: ExamProject) -> Path:
        """Return the data file of ``exam`` (its folder is the one it was loaded from / created in)."""
        return self.exam_file_for_folder(Path(exam.folder_path))

    def exam_file_for_id(self, exam_id: str) -> Path | None:
        """Return the data file of a registered exam, or ``None`` if ``exam_id`` is unknown."""
        folder = self._registry.folder_for(exam_id)
        return None if folder is None else self.exam_file_for_folder(folder)

    def list_exam_files(self) -> list[Path]:
        """Return the data files of all registered exams (missing ones fail on `load_exam`, by design)."""
        return sorted((self.exam_file_for_folder(folder) for folder in self._registry.entries().values()), key=str)

    def read_exam_header(self, exam_file: Path) -> dict[str, str] | None:
        """Return ``exam_id``/``exam_name``/``updated_at`` of a data file without full validation, or ``None``."""
        try:
            raw = read_json(exam_file)
        except Exception:
            return None
        return {key: str(raw.get(key, "")).strip() for key in ("exam_id", "exam_name", "updated_at")}

    def load_exam(self, exam_file: Path) -> ExamProject:
        """Load, migrate and validate one exam data file; ``folder_path`` is set from its location.

        `exam_from_payload` on its content. A missing file
        raises `ExamFolderMissingError` (a `ValueError`), so the overview lists
        it as "Ordner nicht gefunden" instead of crashing. Broken JSON
        (``FileParseError`` of ``bw_gui.files``) is re-raised as ``ValueError``
        too: the core only knows ``ValueError`` (port contract), as before the
        switch, when ``json`` raised ``JSONDecodeError``.
        """
        if not query.exists(exam_file):
            raise ExamFolderMissingError(f"Ordner oder Klausurdatei nicht gefunden: {exam_file.parent}")
        try:
            raw = read_json(exam_file)
        except FileParseError as exc:
            raise ValueError(f"{_label(exam_file)}: {exc}") from exc
        return self.exam_from_payload(raw, exam_file)

    def exam_from_payload(self, raw: dict[str, Any], exam_file: Path) -> ExamProject:
        """The exam in raw data of any supported schema, as if it were read from ``exam_file`` (nothing is read or written).

        Also for exam data stored elsewhere, e.g. beside the PDF backups
        (`infrastructure/pdf/restore_points.py`), so they are migrated and
        checked exactly like the exam file.

        Pipeline: raw JSON -> legacy area_code-to-region_id migration (on the
        raw dict) -> schema v1 -> v2 (`migrate_schema`, idempotent; the
        file is rewritten as v2 on the next save) -> inserted values become
        Seitenmarken (`detach_live_marks`, idempotent) -> ``folder_path`` replaced
        by the file's folder ->
        `ExamProject.from_dict` (raises `ValueError` for an unsupported schema)
        -> `validate_regions` (raises `ExamStructureError`).
        """
        raw = detach_live_marks(migrate_schema(migrate_legacy_area_code_references(raw)))
        raw["folder_path"] = str(query.real_path(exam_file.parent))
        try:
            exam = ExamProject.from_dict(raw)
        except ValueError as exc:
            raise ValueError(f"{_label(exam_file)}: {exc}") from exc
        validate_regions(exam)
        return exam

    def save_exam(self, exam: ExamProject) -> Path:
        """Persist ``exam`` into its folder atomically and make sure it is registered.

        Atomic contract: the file is written to a temporary file and then
        replaces the target (`atomic_write_json`); on any error the previous
        ``korrektor_klausur.json`` stays byte-identical. Conflict contract:
        if the file on disk has a different ``updated_at`` than this in-memory
        copy was loaded with, someone else saved meanwhile (e.g. another PC
        via a synced folder) and `ExamConflictError` is raised before
        anything is written. Template contract: pending template copies of a new
        catalog link are made first (`template_copies.store_template_copies`); if one
        fails, `TemplateCopyError` is raised and nothing is written either.
        """
        target = self.exam_file_for(exam)
        on_disk_updated_at = self._read_on_disk_updated_at(target)
        if on_disk_updated_at is not None and on_disk_updated_at != exam.updated_at:
            raise ExamConflictError(
                f"Klausur '{exam.exam_name}' wurde seit dem Laden an anderer Stelle verändert "
                "(z. B. auf einem anderen Rechner über denselben Klausurordner) - Speichern "
                "abgebrochen, um diese Änderung nicht zu verlieren. Bitte die Klausur schließen "
                "und neu öffnen, um den aktuellen Stand zu laden, und die eigene Änderung danach "
                "erneut vornehmen."
            )
        exam.catalog_link = store_template_copies(target.parent, exam.catalog_link)
        previous_updated_at = exam.updated_at
        exam.updated_at = utc_now_iso()
        exam.folder_path = str(target.parent)
        try:
            atomic_write_json(target, exam.to_dict())
        except Exception:
            exam.updated_at = previous_updated_at
            raise
        self._registry.register(exam.exam_id, target.parent)
        return target

    def write_exam_payload(self, exam_file: Path, payload: dict[str, Any]) -> None:
        """Write a full exam snapshot (undo/redo) to ``exam_file`` atomically and (re-)register it.

        ``folder_path`` in the written file is set to ``exam_file``'s folder
        (contract: never a stale absolute path).
        """
        data = dict(payload)
        data["folder_path"] = str(query.real_path(exam_file.parent))
        atomic_write_json(exam_file, data)
        exam_id = str(data.get("exam_id", "")).strip()
        if exam_id:
            self._registry.register(exam_id, exam_file.parent)

    def move_exam_folder(self, folder: Path, target: Path) -> Path:
        """Rename the exam folder ``folder`` to ``target`` and point its Klausurliste entry there.

        The folder is the exam's identity on disk, so everything in it (PDFs,
        scores, Scan-Werkstatt backups) moves along; ``folder_path`` follows on
        the next load/save by contract. A case-only rename (same folder on
        Windows) is allowed. Callers must release open PDF handles first.

        Raises:
            FileAlreadyExistsError: ``target`` already exists as another folder.
            FileServiceError: the system refused the rename (e.g. a file inside
                is open in another program); nothing changed.

        Returns:
            The exam data file at the new place.
        """
        source = query.real_path(folder)
        if query.exists(target) and not same_directory(source, target):
            raise FileAlreadyExistsError(f"Es gibt dort schon einen Ordner „{target.name}“.", path=target)
        header = self.read_exam_header(self.exam_file_for_folder(source))
        move(source, target)
        exam_id = (header or {}).get("exam_id")
        if exam_id:
            self._registry.register(exam_id, target)
        return self.exam_file_for_folder(target)

    def delete_exam(self, exam_file: Path) -> None:
        """Delete the exam data file and unregister it (PDFs and scores are untouched)."""
        if exam_file.name != EXAM_DATA_FILENAME:
            raise ValueError(f"Keine Klausurdatei: {exam_file}")
        header = self.read_exam_header(exam_file)
        delete_file(exam_file, missing_ok=True)
        exam_id = (header or {}).get("exam_id") or self._registry.exam_id_for_folder(exam_file.parent)
        if exam_id:
            self._registry.unregister(exam_id)

    def unregister_exam(self, exam_file: Path) -> str | None:
        """"Nur aus der Übersicht entfernen": drop the Klausurliste entry; no file is touched.

        Returns the removed ``exam_id`` (``None`` if the folder was not registered).
        """
        exam_id = self._registry.exam_id_for_folder(exam_file.parent)
        if exam_id is not None:
            self._registry.unregister(exam_id)
        return exam_id

    def delete_exam_data(self, exam_file: Path) -> ExamDataSnapshot:
        """"Klausurdaten im Ordner löschen": exam file, score file and Klausurliste entry go together.

        PDFs and Scan-Werkstatt backups (``.korrektor_originale/``) are
        deliberately kept; afterwards the folder can be created as a new exam.
        The snapshot is read *before* anything is deleted; if a later step
        fails, the already deleted files are written back and the error is
        re-raised (no half-deleted exam). Crash-atomicity is not guaranteed.
        """
        if exam_file.name != EXAM_DATA_FILENAME:
            raise ValueError(f"Keine Klausurdatei: {exam_file}")
        scores_file = exam_file.parent / SCORES_FILENAME
        header = self.read_exam_header(exam_file) or {}
        exam_id = header.get("exam_id") or self._registry.exam_id_for_folder(exam_file.parent) or ""
        snapshot = ExamDataSnapshot(
            exam_file=exam_file,
            exam_id=exam_id,
            exam_bytes=read_bytes(exam_file),
            scores_bytes=read_bytes(scores_file) if query.exists(scores_file) else None,
            registered=bool(exam_id) and self._registry.folder_for(exam_id) is not None,
        )
        try:
            delete_file(exam_file)
            if snapshot.scores_bytes is not None:
                delete_file(scores_file)
            if snapshot.registered:
                self._registry.unregister(exam_id)
        except Exception:
            self.restore_exam_data(snapshot)
            raise
        return snapshot

    def restore_exam_data(self, snapshot: ExamDataSnapshot) -> None:
        """Undo of `delete_exam_data`: exam file, score file (byte-identical) and Klausurliste entry."""
        atomic_write_bytes(snapshot.exam_file, snapshot.exam_bytes)
        if snapshot.scores_bytes is not None:
            atomic_write_bytes(snapshot.exam_file.parent / SCORES_FILENAME, snapshot.scores_bytes)
        if snapshot.registered:
            self._registry.register(snapshot.exam_id, snapshot.exam_file.parent)

    def delete_files_with_snapshot(self, paths: list[Path]) -> dict[Path, bytes]:
        """Delete ``paths`` (e.g. submission PDFs) and return their exact bytes for undo.

        All files are read first; if a deletion fails, the already deleted
        ones are written back and the error is re-raised. Missing files are
        skipped (not in the result).
        """
        snapshot = {path: read_bytes(path) for path in paths if query.exists(path)}
        deleted: dict[Path, bytes] = {}
        try:
            for path, content in snapshot.items():
                delete_file(path)
                deleted[path] = content
        except Exception:
            self.restore_files(deleted)
            raise
        return snapshot

    @staticmethod
    def restore_files(snapshot: dict[Path, bytes]) -> None:
        """Write files of `delete_files_with_snapshot` back byte for byte (undo / rollback)."""
        for path, content in snapshot.items():
            atomic_write_bytes(path, content)

    def migrate_legacy_index(self) -> LegacyMigrationReport:
        """Move legacy ``<exam_id>.json`` files of the old central storage into their exam folders."""
        return migrate_legacy_index(self._index_root, self._registry, self.exam_file_for_folder, self.read_exam_header)

    @staticmethod
    def _read_on_disk_updated_at(target: Path) -> str | None:
        """``updated_at`` of the file on disk, or ``None`` (missing, unreadable or broken: no conflict check)."""
        if not query.exists(target):
            return None
        try:
            raw = read_json(target)
        except Exception:
            return None
        value = str(raw.get("updated_at", "")).strip()
        return value or None


def _label(exam_file: Path) -> str:
    """Human label of a data file: ``<folder>/korrektor_klausur.json`` (all data files share one name)."""
    return f"{exam_file.parent.name}/{exam_file.name}"

