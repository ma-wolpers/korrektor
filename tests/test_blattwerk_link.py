"""Hinterlegen, Entfernen und Neu einlesen einer Blattwerk-Klausur: Abgleich, Formularprüfung, ein Undo-Schritt."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.adapters.gui import blattwerk_link_reader, dialog_services
from app.adapters.gui import ui_intent_controller_blattwerk as controller_blattwerk
from app.adapters.gui.blattwerk_link_reader import MISSING_TEXT, WRONG_TYPE_TEXT, BlattwerkLinkReader
from app.core.domain.blattwerk_catalog import BlattwerkLink, catalog_from_manifest
from app.core.domain.blattwerk_sync import apply_catalog, catalog_changes, unlink
from app.core.domain.exam_details import ExamDetails
from app.core.domain.models import ExamProject, TaskDefinition
from tests.blattwerk_fixtures import manifest
from tests.test_exam_details_edit_immediate import _setup


def _exam(tasks, ticks=None, link=None) -> ExamProject:
    return ExamProject("e", "Probe", "C:/x", "t", "t", 1, tasks=list(tasks), expectation_ticks=ticks or {}, blattwerk=link)


def _changed_manifest() -> dict:
    """1B now worth 4 points with an extra expectation."""
    raw = manifest()
    task = raw["tasks"][1]
    task["points"], task["expectations_max"] = "4", "4"
    task["expectations"].append(dict(task["expectations"][0], index=5, plain="Neu", runs=[]))
    return raw


def test_changes_list_points_scores_over_max_missing_tasks_and_outdated_ticks():
    old = BlattwerkLink("k.kbw", "t", manifest())
    exam = _exam(
        [TaskDefinition("1A", "1A", 2.0), TaskDefinition("1B", "1B", 3.0), TaskDefinition("7", "7", 1.0)],
        ticks={"s1": {"1A": [0], "1B": [0, 1]}},
        link=old,
    )
    new = catalog_from_manifest(_changed_manifest())
    changes = catalog_changes(exam, new, {"s1": {"1B": 3.0}, "s2": {"1B": 4.5}})
    assert [(c.code, c.old_points, c.new_points) for c in changes.changed] == [("1B", 3.0, 4.0)]
    assert changes.over_max == (("s2", "1B", 4.5, 4.0),)
    assert changes.missing == ("7",) and changes.retick == ("1B",) and changes.needs_decision

    kept = apply_catalog(exam, BlattwerkLink("k.kbw", "t2", _changed_manifest()), changes, take_points=False)
    assert [t.max_points for t in kept.tasks] == [2.0, 3.0, 1.0] and kept.expectation_ticks == {"s1": {"1A": [0]}}
    taken = apply_catalog(exam, BlattwerkLink("k.kbw", "t2", _changed_manifest()), changes, take_points=True)
    assert [t.max_points for t in taken.tasks] == [2.0, 4.0, 1.0] and taken.blattwerk.read_at == "t2"
    assert exam.tasks[1].max_points == 3.0  # the original stays untouched
    assert (unlink(exam).blattwerk, unlink(exam).expectation_ticks) == (None, {})


def test_first_link_without_tasks_changes_nothing_but_ticks_without_catalog_are_outdated():
    catalog = catalog_from_manifest(manifest())
    assert catalog_changes(_exam([]), catalog, {}).is_empty
    assert catalog_changes(_exam([], ticks={"s1": {"2": [1]}}), catalog, {}).retick == ("2",)


@pytest.fixture
def fake_reads(monkeypatch) -> list[str]:
    """Blattwerk replaced: every read returns the synthetic manifest and is recorded."""
    reads: list[str] = []
    monkeypatch.setattr(blattwerk_link_reader, "read_manifest", lambda source: reads.append(source) or manifest())
    return reads


def test_reader_checks_inline_and_reads_each_file_once(tmp_path: Path, fake_reads):
    kbw = tmp_path / "probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    other = tmp_path / "probe.abw"
    other.write_text("x", encoding="utf-8")
    reader = BlattwerkLinkReader()
    assert reader.problem("") is None and reader.link_for("") is None
    assert reader.problem(str(other)) == WRONG_TYPE_TEXT
    assert reader.problem(str(tmp_path / "fehlt.kbw")) == MISSING_TEXT
    assert reader.problem(f" {kbw} ") is None and reader.problem(str(kbw)) is None
    assert fake_reads == [str(kbw)]
    assert reader.link_for(str(kbw)).catalog.task("1A").points == 2
    kept = BlattwerkLink("C:/weg/alt.kbw", "t", manifest())
    assert BlattwerkLinkReader(keep=kept).problem("C:/weg/alt.kbw") is None  # unchanged path: never read again


def test_reader_reports_blattwerk_errors_below_the_field(tmp_path: Path, monkeypatch):
    kbw = tmp_path / "probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    broken = dict(manifest(), errors=[{"code": "PK001", "message": "Punkte passen nicht"}])
    monkeypatch.setattr(blattwerk_link_reader, "read_manifest", lambda source: broken)
    assert "PK001: Punkte passen nicht" in BlattwerkLinkReader().problem(str(kbw))


def test_linking_in_the_exam_details_is_one_undo_step(tmp_path: Path, fake_reads):
    controller, _app, exam = _setup(tmp_path)
    link = BlattwerkLink(str(tmp_path / "probe.kbw"), "t", manifest())
    updated = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails("Mathe", blattwerk_source=link.source), folder_name="Mathe alt", blattwerk=link
    )
    assert updated.blattwerk.source == link.source and updated.blattwerk.catalog.task("2") is not None
    controller.undo()
    assert controller._deps.exam_repository.load_exam(Path(exam.folder_path) / "korrektor_klausur.json").blattwerk is None


def test_reload_shows_changes_and_saves_the_decision(tmp_path: Path, monkeypatch):
    controller, app, exam = _setup(tmp_path)
    kbw = tmp_path / "probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    linked = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails("Mathe", blattwerk_source=str(kbw)), folder_name="Mathe alt",
        blattwerk=BlattwerkLink(str(kbw), "t", manifest()),
    )
    linked.expectation_ticks = {exam.students[0].student_id: {"1B": [1]}}
    monkeypatch.setattr(blattwerk_link_reader, "read_manifest", lambda source: _changed_manifest())
    asked = []
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda title, text, options, **kw: asked.append((text, options)) or None)
    assert controller.reload_blattwerk_immediate(exam=linked) is None  # cancelled: nothing saved
    assert controller._deps.exam_repository.load_exam(Path(linked.folder_path) / "korrektor_klausur.json").blattwerk.manifest == manifest()
    text, options = asked[0]
    assert "Häkchen dort entfallen" in text and "1B" in text and [option.key for option in options] == ["apply"]

    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda title, text, options, **kw: options[0].key)
    reloaded = controller.reload_blattwerk_immediate(exam=linked)
    assert reloaded.blattwerk.catalog.task("1B").points == 4 and reloaded.expectation_ticks == {}
    assert app.statuses[-1].startswith("Aus Blattwerk neu eingelesen")
    assert controller.reload_blattwerk_immediate(exam=reloaded) is None and app.statuses[-1] == "Die Blattwerk-Klausur ist unverändert."
    controller.undo()
    restored = controller._deps.exam_repository.load_exam(Path(linked.folder_path) / "korrektor_klausur.json")
    assert restored.blattwerk.manifest == manifest()


def test_reload_without_link_or_file_explains_why(tmp_path: Path, monkeypatch):
    controller, _app, exam = _setup(tmp_path)
    shown = []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda title, text, **kw: shown.append(text))
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **kw: shown.append(text))
    assert controller.reload_blattwerk_immediate(exam=exam) is None
    exam.blattwerk = BlattwerkLink(str(tmp_path / "weg.kbw"), "t", manifest())
    assert controller.reload_blattwerk_immediate(exam=exam) is None
    assert "keine Blattwerk-Klausur" in shown[0] and "weg.kbw" in shown[1]
    assert controller_blattwerk.texts.NO_LINK_TEXT == shown[0]
