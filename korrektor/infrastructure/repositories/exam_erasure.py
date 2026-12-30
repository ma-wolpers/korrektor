"""Delete the personal data of an exam folder, optionally keeping the exam without persons.

Steps, so that an interruption neither loses nor leaves anything:

1. `stage` writes what remains into ``.korrektor_loeschung/`` and reads it back
   (`exam_remainder`). The user looks at it. Nothing in the folder has changed.
2. `confirm` (or `erase`, if nothing remains) writes the marker ``lauf.json``
   there. From here on deletion is decided.
3. `_finish` puts the remainder in place, deletes the old files and backups,
   adjusts the Klausurliste and removes the marker. Every step can be repeated.

`resume` runs at the start: with a marker step 3 is finished, without one the
half remainder is thrown away and the exam stays due.

Files Korrektor did not create itself stay and are named to the user
(result of `confirm` and `erase`): the scan of the whole class may be among them, but so may
anything else.

The template copies (``.korrektor_vorlage/``, the printed exam and solution from the
catalog source, `print_layout`) hold no person. They are Korrektor's own: `erase`
deletes them with everything else, a remainder (`confirm`) keeps them, because the
exam without persons still shows the solution from there. Neither names them as unknown.

GRENZE: Copies elsewhere (exports, synchronisation, other computers) are out of
reach; the dialog names them. The folder keeps its name.
"""

from __future__ import annotations

from collections.abc import Collection, Generator
from dataclasses import asdict, dataclass
from pathlib import Path

from bw_gui.files import (
    FileServiceError,
    OnExisting,
    atomic_write_json,
    copy_file,
    delete_file,
    delete_tree,
    find_files,
    list_entries,
    query,
    read_json,
)

from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.print_layout import TEMPLATE_DIR_NAME
from korrektor.infrastructure.pdf.pdf_replacement import BACKUP_DIR_NAME
from korrektor.infrastructure.repositories.csv_score_export_repository import score_export_filename
from korrektor.infrastructure.repositories.csv_score_repository import SCORES_FILENAME, CsvScoreRepository
from korrektor.infrastructure.repositories.exam_remainder import Progress, StagedExam, write_remainder
from korrektor.infrastructure.repositories.json_exam_repository import EXAM_DATA_FILENAME, JsonExamRepository
from korrektor.infrastructure.repositories.legacy_exam_migration import MIGRATED_SUFFIX
from korrektor.infrastructure.repositories.pdf_mark_state_repository import STATE_FILENAME, PdfMarkStateRepository

STAGE_DIRNAME = ".korrektor_loeschung"
MARKER_FILENAME = "lauf.json"


@dataclass(frozen=True, slots=True)
class _Marker:
    """A decided deletion; it disappears with the last step.

    Attributes:
        exam_id: The exam whose data goes.
        new_exam_id: Id of the exam that remains, empty if nothing remains.
        files: Names of the files to delete.
    """

    exam_id: str
    new_exam_id: str
    files: tuple[str, ...]


class ExamErasure:
    """Stages, deletes and resumes (see module docstring)."""

    def __init__(self, exams: JsonExamRepository, scores: CsvScoreRepository, mark_states: PdfMarkStateRepository) -> None:
        """Take the repositories that know the files of an exam folder."""
        self._exams, self._scores, self._mark_states = exams, scores, mark_states

    def stage(self, exam_file: Path) -> Generator[Progress, None, StagedExam]:
        """Write and check what would remain of the exam; an earlier unconfirmed attempt is replaced.

        A generator (see `write_remainder`); closing it early leaves nothing behind.

        Raises:
            ValueError: The exam is damaged, or the remainder does not match it (text for the user).
            FileServiceError: A file could not be read or written. The original data is untouched in either case.
        """
        stage = exam_file.parent / STAGE_DIRNAME
        delete_tree(stage, missing_ok=True)
        try:
            return (yield from write_remainder(self._exams.load_exam(exam_file), stage, self._exams, self._scores, self._mark_states))
        except BaseException:  # GeneratorExit as well: the user cancelled
            delete_tree(stage, missing_ok=True)
            raise

    def discard(self, staged: StagedExam) -> None:
        """Throw the remainder away; the exam stays as it was."""
        delete_tree(staged.stage, missing_ok=True)

    def confirm(self, staged: StagedExam) -> list[str]:
        """Put the staged remainder in place of the original data and delete that for good.

        Returns:
            Names of files in the folder that Korrektor does not know and left alone.
        """
        new = {entry.path.name for entry in list_entries(staged.stage)}
        files = tuple(name for name in _own_files(staged.source) if name not in new)
        return self._start(staged.source, _Marker(staged.source.exam_id, staged.result.exam.exam_id, files), new)

    def erase(self, exam_file: Path) -> list[str]:
        """Delete exam, points, PDFs and backups for good; nothing remains.

        Returns:
            Names of files in the folder that Korrektor does not know and left alone.
        """
        exam = self._exams.load_exam(exam_file)
        delete_tree(exam.folder / STAGE_DIRNAME, missing_ok=True)
        return self._start(exam, _Marker(exam.exam_id, "", _own_files(exam)), ())

    def resume(self) -> list[str]:
        """Finish decided deletions and clear undecided remainders in all known exam folders.

        Returns:
            Ids of the exams whose deletion was finished now.

        Raises:
            FileServiceError: A folder could not be worked on; the others were all the same.
        """
        finished: list[str] = []
        problem = None
        for exam_file in self._exams.list_exam_files():
            try:
                finished += self._resume_in(exam_file.parent)
            except FileServiceError as error:
                problem = error
        if problem is not None:
            raise problem
        return finished

    def _resume_in(self, folder: Path) -> list[str]:
        """Finish or clear what an interrupted run left in ``folder``; the id of the exam if its deletion was finished."""
        stage = folder / STAGE_DIRNAME
        if not query.exists(stage / MARKER_FILENAME):
            delete_tree(stage, missing_ok=True)
            return []
        raw = read_json(stage / MARKER_FILENAME)
        self._finish(folder, _Marker(raw["exam_id"], raw["new_exam_id"], tuple(raw["files"])))
        return [raw["exam_id"]]

    def _start(self, exam: ExamProject, marker: _Marker, new: Collection[str]) -> list[str]:
        """Write the marker, carry it out and return the files that are neither ``new`` nor deleted."""
        atomic_write_json(exam.folder / STAGE_DIRNAME / MARKER_FILENAME, asdict(marker))
        self._finish(exam.folder, marker)
        known = {*new, TEMPLATE_DIR_NAME}
        return sorted(entry.path.name for entry in list_entries(exam.folder) if entry.path.name not in known)

    def _finish(self, folder: Path, marker: _Marker) -> None:
        """Carry out ``marker``; what is already done does not matter."""
        stage, registry = folder / STAGE_DIRNAME, self._exams.registry
        if marker.new_exam_id:
            for entry in list_entries(stage):
                if entry.path.name != MARKER_FILENAME:
                    copy_file(entry.path, folder / entry.path.name, on_existing=OnExisting.REPLACE)
        for name in marker.files:
            delete_file(folder / name, missing_ok=True)
        delete_tree(folder / BACKUP_DIR_NAME, missing_ok=True)
        if not marker.new_exam_id:
            delete_tree(folder / TEMPLATE_DIR_NAME, missing_ok=True)
        old_copies = [*find_files(folder, f"{EXAM_DATA_FILENAME}{MIGRATED_SUFFIX}*"), *find_files(self._exams.index_root, f"{marker.exam_id}.json*")]
        for path in old_copies:
            delete_file(path, missing_ok=True)
        if marker.new_exam_id:
            registry.register(marker.new_exam_id, folder)
            registry.unregister(marker.exam_id)
        # The marker names persons (file names): it must go while the Klausurliste still leads here.
        delete_tree(stage)
        if not marker.new_exam_id:
            registry.unregister(marker.exam_id)


def _own_files(exam: ExamProject) -> tuple[str, ...]:
    """Names of the files in the folder that Korrektor keeps or proposes for this exam and that may name persons.

    Taken from what is really there: a proposed name may be no valid file name at all.
    """
    own = {student.pdf_filename for student in exam.students} | {SCORES_FILENAME, STATE_FILENAME, score_export_filename(exam), EXAM_DATA_FILENAME}
    folded = {name.casefold() for name in own}
    return tuple(entry.path.name for entry in list_entries(exam.folder) if not entry.is_dir and entry.path.name.casefold() in folded)
