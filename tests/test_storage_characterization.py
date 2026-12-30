"""Characterization of Korrektor's store files (bw-gui plan 4.2, Korrektor block, part 1).

Written against the code before the switch to ``bw_gui.files`` and kept as regression
tests: every store file keeps its exact bytes (JSON: UTF-8 without BOM, LF, ``indent=2``,
``ensure_ascii=False``, no final newline; score CSV: ``csv`` dialect ``excel`` with
CRLF), no temporary file is left behind, and the exam folder rename keeps its rules
(case-only rename allowed, an existing other folder is never replaced). Synthetic data
only (``tmp_path``; ``APPDATA`` is isolated by ``conftest``).
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from bw_gui.files import FileAlreadyExistsError

from korrektor.adapters.gui.ui_intent_controller_history import UiIntentControllerHistoryMixin
from korrektor.core.domain.models import ExamProject, StudentExam, utc_now_iso
from korrektor.infrastructure.repositories.csv_score_export_repository import CsvScoreExportRepository
from korrektor.infrastructure.repositories.csv_score_repository import SCORES_FILENAME, CsvScoreRepository
from korrektor.infrastructure.repositories.exam_registry import REGISTRY_FILENAME
from korrektor.infrastructure.repositories.json_app_settings_repository import JsonAppSettingsRepository
from korrektor.infrastructure.repositories.json_exam_repository import EXAM_DATA_FILENAME, JsonExamRepository
from korrektor.infrastructure.repositories.pdf_mark_state_repository import STATE_FILENAME, PdfMarkStateRepository


def _json_bytes(payload: object) -> bytes:
    """The one JSON byte format of every Korrektor store file."""
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


def _assert_store_json(path: Path) -> object:
    """``path`` holds JSON in the store format; returns the parsed payload."""
    raw = path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    assert raw == _json_bytes(payload)
    assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf") and not raw.endswith(b"\n")
    return payload


def _exam(folder: Path, *, name: str = "Mathe Übung") -> ExamProject:
    now = utc_now_iso()
    return ExamProject(
        exam_id="exam-1",
        exam_name=name,
        folder_path=str(folder),
        created_at=now,
        updated_at=now,
        standard_page_count=1,
        students=[StudentExam(student_id="s1", display_name="Jürgen Beispiel", pdf_filename="s1.pdf", pdf_page_count=1)],
    )


def _settings_repo(tmp_path: Path) -> JsonAppSettingsRepository:
    base = tmp_path / "repo"
    base.mkdir(exist_ok=True)
    return JsonAppSettingsRepository(app_name="Korrektor", base_dir=base, default_exam_index_dir=base / ".index")


class TestGoldenBytes:
    def test_settings_file(self, tmp_path):
        repo = _settings_repo(tmp_path)
        index = tmp_path / "Klausurlisten Ä"
        repo.save(replace(repo.load(), exam_index_dir=index,
                          appearance={"text_font_family": "Consolas", "text_font_size": 11}))
        settings_file = Path(repo._settings_file)

        assert settings_file.read_bytes() == _json_bytes(
            {
                "exam_index_dir": str(index.resolve()),
                "default_annotation_color": "#d62828",
                "default_annotation_pdf_font_size": 14.0,
                "default_annotation_text_font": "",
                "scan_rotation_step_deg": 2.0,
                "scan_shift_step_cm": 0.5,
                "appearance": {"text_font_family": "Consolas", "text_font_size": 11},
                "export_open_after": None,
                "export_locked_target_policy": None,
                "correction_panel_layout": None,
                "correction_panel_collapsed": None,
                "correction_panel_tab": None,
                "correction_bar_side": None,
                "correction_bar_pinned": None,
                "correction_bar_last_used": {},
                "correction_enter_goes_on": True,
                "retention": {},
                "point_step": None,
            }
        )
        assert sorted(p.name for p in settings_file.parent.iterdir()) == ["settings.json"]

    def test_exam_file_and_registry(self, tmp_path):
        folder = tmp_path / "exam"
        folder.mkdir()
        repo = JsonExamRepository(index_root=tmp_path / "index")
        exam_file = repo.save_exam(_exam(folder))

        payload = _assert_store_json(exam_file)
        assert payload["exam_name"] == "Mathe Übung"
        assert "Übung".encode("utf-8") in exam_file.read_bytes()
        assert repo.registry.file.read_bytes() == _json_bytes(
            {"exams": [{"exam_id": "exam-1", "folder": str(folder.resolve())}]}
        )
        assert sorted(p.name for p in folder.iterdir()) == [EXAM_DATA_FILENAME]
        assert sorted(p.name for p in (tmp_path / "index").iterdir()) == [REGISTRY_FILENAME]

    def test_score_csv(self, tmp_path):
        folder = tmp_path / "exam"
        folder.mkdir()
        repo = CsvScoreRepository()
        exam = _exam(folder)
        repo.save_score(exam=exam, student_id="s1", task_code="A1", points=2.5, max_points=3.0)
        repo.save_score(exam=exam, student_id="s1", task_code="B1", points=1.0, max_points=2.0)

        assert (folder / SCORES_FILENAME).read_bytes() == (
            "student_id,student_name,A1_max,A1_points,B1_max,B1_points\r\n"
            "s1,Jürgen Beispiel,3.00,2.50,2.00,1.00\r\n"
        ).encode("utf-8")
        assert sorted(p.name for p in folder.iterdir()) == [SCORES_FILENAME]

    def test_score_export_csv(self, tmp_path):
        folder = tmp_path / "exam"
        folder.mkdir()
        exam = _exam(folder)
        CsvScoreRepository().save_score(exam=exam, student_id="s1", task_code="A1", points=2.5, max_points=3.0)
        out = tmp_path / "out" / "export.csv"
        exam.tasks = []
        CsvScoreExportRepository().export_scores(exam=exam, output_csv=out)

        assert out.read_bytes() == "student_id,student_name\r\n,MAX\r\ns1,Jürgen Beispiel\r\n".encode("utf-8")
        assert sorted(p.name for p in out.parent.iterdir()) == ["export.csv"]

    def test_pdf_mark_state(self, tmp_path):
        folder = tmp_path / "exam"
        folder.mkdir()
        (folder / "s1.pdf").write_bytes(b"%PDF-1.4 synthetic")
        PdfMarkStateRepository().record(folder, {"s1.pdf": ("fp", ["m1"])})

        payload = _assert_store_json(folder / STATE_FILENAME)
        assert payload["pdfs"]["s1.pdf"]["fingerprint"] == "fp"
        assert sorted(p.name for p in folder.iterdir()) == sorted(["s1.pdf", STATE_FILENAME])


class TestExamDataSnapshot:
    def test_delete_and_restore_are_byte_identical(self, tmp_path):
        folder = tmp_path / "exam"
        folder.mkdir()
        repo = JsonExamRepository(index_root=tmp_path / "index")
        exam_file = repo.save_exam(_exam(folder))
        (folder / SCORES_FILENAME).write_bytes(b"student_id\r\ns1\r\n")
        before = {p.name: p.read_bytes() for p in folder.iterdir()}

        snapshot = repo.delete_exam_data(exam_file)
        assert sorted(p.name for p in folder.iterdir()) == []
        repo.restore_exam_data(snapshot)

        assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
        assert repo.exam_file_for_id("exam-1") == exam_file


class TestMoveExamFolder:
    def test_rename_moves_everything_and_follows_the_registry(self, tmp_path):
        folder = tmp_path / "alt"
        folder.mkdir()
        repo = JsonExamRepository(index_root=tmp_path / "index")
        repo.save_exam(_exam(folder))
        (folder / "s1.pdf").write_bytes(b"%PDF")

        new_file = repo.move_exam_folder(folder, tmp_path / "neu")

        assert new_file == (tmp_path / "neu" / EXAM_DATA_FILENAME).resolve()
        assert sorted(p.name for p in new_file.parent.iterdir()) == [EXAM_DATA_FILENAME, "s1.pdf"]
        assert not folder.exists()
        assert repo.exam_file_for_id("exam-1") == new_file

    def test_case_only_rename_is_allowed(self, tmp_path):
        folder = tmp_path / "mathe"
        folder.mkdir()
        repo = JsonExamRepository(index_root=tmp_path / "index")
        repo.save_exam(_exam(folder))

        repo.move_exam_folder(folder, tmp_path / "Mathe")

        assert [p.name for p in tmp_path.iterdir() if p.name.lower() == "mathe"] == ["Mathe"]

    def test_existing_other_folder_is_never_replaced(self, tmp_path):
        folder = tmp_path / "alt"
        folder.mkdir()
        other = tmp_path / "belegt"
        other.mkdir()
        (other / "fremd.txt").write_text("fremd", encoding="utf-8")
        repo = JsonExamRepository(index_root=tmp_path / "index")
        repo.save_exam(_exam(folder))

        with pytest.raises(FileAlreadyExistsError, match="belegt"):
            repo.move_exam_folder(folder, other)

        assert (folder / EXAM_DATA_FILENAME).exists()
        assert sorted(p.name for p in other.iterdir()) == ["fremd.txt"]


class TestSwitchRules:
    """Rules added with the switch to ``bw_gui.files`` (2026-12-20)."""

    def test_score_undo_snapshot_restores_the_file_byte_for_byte(self, tmp_path):
        score_file = tmp_path / SCORES_FILENAME
        original = "student_id,student_name,A1_max,A1_points\r\ns1,Jürgen,3.00,2.50\r\n".encode("utf-8")
        score_file.write_bytes(original)
        snapshot = UiIntentControllerHistoryMixin._read_bytes_or_none(score_file)
        score_file.write_bytes(b"changed")

        UiIntentControllerHistoryMixin._restore_bytes(score_file, snapshot)

        assert score_file.read_bytes() == original
        assert sorted(p.name for p in tmp_path.iterdir()) == [SCORES_FILENAME]

    def test_score_undo_of_a_new_file_removes_it(self, tmp_path):
        score_file = tmp_path / SCORES_FILENAME
        snapshot = UiIntentControllerHistoryMixin._read_bytes_or_none(score_file)
        score_file.write_bytes(b"new")

        UiIntentControllerHistoryMixin._restore_bytes(score_file, snapshot)

        assert snapshot is None and not score_file.exists()

    def test_broken_exam_json_reaches_the_core_as_value_error(self, tmp_path):
        folder = tmp_path / "exam"
        folder.mkdir()
        exam_file = folder / EXAM_DATA_FILENAME
        exam_file.write_text("{kaputt", encoding="utf-8")

        with pytest.raises(ValueError, match=f"exam/{EXAM_DATA_FILENAME}"):
            JsonExamRepository(index_root=tmp_path / "index").load_exam(exam_file)
