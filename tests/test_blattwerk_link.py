"""Hinterlegen, Entfernen und Neu einlesen einer Blattwerk-Klausur: Abgleich, Formularprüfung, ein Undo-Schritt."""

from __future__ import annotations

from pathlib import Path

import pytest

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui import ui_intent_controller_blattwerk as controller_blattwerk
from korrektor.adapters.gui.blattwerk_link_reader import MISSING_TEXT, WRONG_TYPE_TEXT, BlattwerkLinkReader
from korrektor.core.domain.blattwerk_catalog import BlattwerkLink, catalog_from_manifest
from korrektor.core.domain.blattwerk_sync import apply_catalog, catalog_changes, tick_scores, unlink, with_answers
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.core.domain.model_students import PersonTaskCompletion
from korrektor.core.domain.models import ExamProject, RegionAssignment, RegionBox, TaskDefinition
from korrektor.infrastructure.blattwerk.blattwerk_bridge import BlattwerkBridge
from tests.blattwerk_fixtures import manifest
from tests.test_exam_details_edit_immediate import _setup

_BRIDGE = BlattwerkBridge(Path("kein-programmordner"))  # reads are faked: never searched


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
    assert changes.missing == ("7",) and changes.needs_decision
    assert changes.dropped == () and not changes.questions and changes.moved == ()  # the new expectation is unticked

    kept = apply_catalog(exam, BlattwerkLink("k.kbw", "t2", _changed_manifest()), changes, take_points=False)
    assert [t.max_points for t in kept.tasks] == [2.0, 3.0, 1.0] and kept.expectation_ticks == {"s1": {"1A": [0], "1B": [0, 1]}}
    taken = apply_catalog(exam, BlattwerkLink("k.kbw", "t2", _changed_manifest()), changes, take_points=True)
    assert [t.max_points for t in taken.tasks] == [2.0, 4.0, 1.0] and taken.blattwerk.read_at == "t2"
    assert exam.tasks[1].max_points == 3.0  # the original stays untouched
    assert (unlink(exam).blattwerk, unlink(exam).expectation_ticks) == (None, {})


def test_first_link_without_tasks_changes_nothing_but_ticks_without_catalog_are_outdated():
    catalog = catalog_from_manifest(manifest())
    assert catalog_changes(_exam([]), catalog, {}).is_empty
    assert catalog_changes(_exam([], ticks={"s1": {"2": [1]}}), catalog, {}).dropped == ("2",)


def _reworded_manifest() -> dict:
    """1B reordered (path a first) and "Klares Urteil" reworded; every other text stays."""
    raw = manifest()
    old = raw["tasks"][1]["expectations"]
    reworded = dict(old[0], plain="Klares, begründetes Urteil", runs=[])
    raw["tasks"][1]["expectations"] = [dict(item, index=i) for i, item in enumerate([old[1], reworded, old[2], old[3], old[4]])]
    return raw


def _ticked_exam() -> ExamProject:
    exam = _exam(
        [TaskDefinition("1B", "1B", 3.0)],
        ticks={"s1": {"1B": [0, 1, 4, 4]}, "s2": {"1B": [0]}},
        link=BlattwerkLink("k.kbw", "t", manifest()),
    )
    exam.person_task_completions = [PersonTaskCompletion("s1", "1B"), PersonTaskCompletion("s2", "1B")]
    return exam


def test_identical_expectations_follow_a_new_order_and_a_reworded_one_is_asked_with_a_suggestion():
    exam = _ticked_exam()
    changes = catalog_changes(exam, catalog_from_manifest(_reworded_manifest()), {})
    assert changes.pairs == {"1B": {1: 0, 2: 2, 3: 3, 4: 4}} and changes.dropped == ()
    [question] = changes.questions
    assert (question.code, question.old.plain, question.ticked_by, question.suggestion) == ("1B", "Klares Urteil", 2, 1)
    assert [item.plain for item in question.candidates] == ["Klares, begründetes Urteil"]

    link = BlattwerkLink("k.kbw", "t2", _reworded_manifest())
    reworded = with_answers(changes, {("1B", 0): 1})
    kept = apply_catalog(exam, link, reworded, take_points=False)
    assert reworded.moved == ("1B",) and reworded.lost == ()
    assert kept.expectation_ticks == {"s1": {"1B": [0, 1, 4, 4]}, "s2": {"1B": [1]}}
    assert all(item.is_finished for item in kept.person_task_completions)
    assert tick_scores(kept, {"s1": {"1B": 2.0}, "s2": {"1B": 1.0}}) == []  # same points as before


def test_new_or_replaced_drops_its_ticks_reopens_the_task_and_the_points_follow():
    exam = _ticked_exam()
    changes = with_answers(catalog_changes(exam, catalog_from_manifest(_reworded_manifest()), {}), {("1B", 0): None})
    dropped = apply_catalog(exam, BlattwerkLink("k.kbw", "t2", _reworded_manifest()), changes, take_points=False)
    assert [question.old.plain for question in changes.lost] == ["Klares Urteil"]
    assert dropped.expectation_ticks == {"s1": {"1B": [0, 4, 4]}, "s2": {"1B": []}}  # emptied: a deliberate 0
    assert [(item.student_id, item.is_finished) for item in dropped.person_task_completions] == [("s1", False), ("s2", False)]
    assert tick_scores(dropped, {"s1": {"1B": 2.0}, "s2": {"1B": 1.0}}) == [("s1", "1B", 1.0, 3.0), ("s2", "1B", 0.0, 3.0)]


@pytest.fixture
def fake_reads(monkeypatch) -> list[str]:
    """Blattwerk replaced: every read returns the synthetic manifest and is recorded."""
    reads: list[str] = []
    monkeypatch.setattr(BlattwerkBridge, "read_manifest", lambda _bridge, source: reads.append(source) or manifest())
    return reads


def test_reader_checks_inline_and_reads_each_file_once(tmp_path: Path, fake_reads):
    kbw = tmp_path / "probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    other = tmp_path / "probe.abw"
    other.write_text("x", encoding="utf-8")
    reader = BlattwerkLinkReader(_BRIDGE)
    assert reader.problem("") is None and reader.link_for("") is None
    assert reader.problem(str(other)) == WRONG_TYPE_TEXT
    assert reader.problem(str(tmp_path / "fehlt.kbw")) == MISSING_TEXT
    assert reader.problem(f" {kbw} ") is None and reader.problem(str(kbw)) is None
    assert fake_reads == [str(kbw)]
    assert reader.link_for(str(kbw)).catalog.task("1A").points == 2
    kept = BlattwerkLink("C:/weg/alt.kbw", "t", manifest())
    assert BlattwerkLinkReader(_BRIDGE, keep=kept).problem("C:/weg/alt.kbw") is None  # unchanged path: never read again


def test_reader_reports_blattwerk_errors_below_the_field(tmp_path: Path, monkeypatch):
    kbw = tmp_path / "probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    broken = dict(manifest(), errors=[{"code": "PK001", "message": "Punkte passen nicht"}])
    monkeypatch.setattr(BlattwerkBridge, "read_manifest", lambda _bridge, source: broken)
    assert "PK001: Punkte passen nicht" in BlattwerkLinkReader(_BRIDGE).problem(str(kbw))


def test_linking_in_the_exam_details_is_one_undo_step(tmp_path: Path, fake_reads):
    controller, _app, exam = _setup(tmp_path)
    link = BlattwerkLink(str(tmp_path / "probe.kbw"), "t", manifest())
    updated = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails("Mathe", blattwerk_source=link.source), folder_name="Mathe alt", blattwerk=link
    )
    assert updated.blattwerk.source == link.source and updated.blattwerk.catalog.task("2") is not None
    controller.undo()
    assert controller._deps.exam_repository.load_exam(Path(exam.folder_path) / "korrektor_klausur.json").blattwerk is None


def _linked(tmp_path: Path, controller, exam, *, score: float | None = None) -> ExamProject:
    """``exam`` linked to the synthetic `.kbw`, task 1B with Anna's ticks "Klares Urteil" + "Weg eins" (3 P), finished."""
    kbw = tmp_path / "probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    linked = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails("Mathe", blattwerk_source=str(kbw)), folder_name="Mathe alt",
        blattwerk=BlattwerkLink(str(kbw), "t", manifest()),
    )
    linked.tasks = [TaskDefinition("1B", "1B", 3.0)]
    linked.regions = [RegionAssignment("r1", "", 1, RegionBox(0, 0, 50, 50), ["1B"], ["A"])]
    linked.expectation_ticks = {"anna": {"1B": [0, 1]}}
    linked.person_task_completions = [PersonTaskCompletion("anna", "1B")]
    if score is not None:
        controller._write_scores_csv(exam=linked, entries=[("anna", "1B", score, 3.0)])
    return linked


def _saved(controller, exam) -> ExamProject:
    return controller._deps.exam_repository.load_exam(Path(exam.folder_path) / "korrektor_klausur.json")


def test_reload_keeps_ticks_of_unchanged_expectations_without_asking(tmp_path: Path, monkeypatch):
    controller, _app, exam = _setup(tmp_path)
    linked = _linked(tmp_path, controller, exam)
    monkeypatch.setattr(BlattwerkBridge, "read_manifest", lambda _bridge, source: _changed_manifest())  # one unticked expectation more
    texts = []
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda title, text, options, **kw: texts.append(text) or options[1].key)
    monkeypatch.setattr(dialog_services.formdialog, "askform", lambda *a, **kw: pytest.fail("nothing to assign"))
    reloaded = controller.reload_blattwerk_immediate(exam=linked)
    assert "Häkchen" not in texts[0]  # only the points question
    assert reloaded.blattwerk.catalog.task("1B").points == 4 and reloaded.expectation_ticks == {"anna": {"1B": [0, 1]}}
    assert reloaded.tasks[0].max_points == 3.0 and reloaded.person_task_completions[0].is_finished


def test_reload_asks_for_a_reworded_expectation_and_cancel_saves_nothing(tmp_path: Path, monkeypatch):
    controller, _app, exam = _setup(tmp_path)
    linked = _linked(tmp_path, controller, exam)
    monkeypatch.setattr(BlattwerkBridge, "read_manifest", lambda _bridge, source: _reworded_manifest())
    asked = []
    monkeypatch.setattr(dialog_services.formdialog, "askform", lambda title, sections, **kw: asked.append((sections, kw)) or None)
    assert controller.reload_blattwerk_immediate(exam=linked) is None
    assert _saved(controller, linked).blattwerk.manifest == manifest()
    sections, kw = asked[0]
    [field] = sections[0].fields
    assert sections[0].title == "Aufgabe 1B" and field.key == "1B|0" and "Klares Urteil" in field.label
    assert field.initial == "1" and [option.key for option in field.choices] == ["drop", "1"]
    assert field.choices[1].label == "1. Klares, begründetes Urteil"  # display number of the new horizon
    assert kw["validate"]({"1B|0": "1", "1B|3": "1"}) == ("1B|3", controller_blattwerk.texts.REMAP_TWICE)


def test_reworded_keeps_ticks_and_points(tmp_path: Path, monkeypatch):
    controller, app, exam = _setup(tmp_path)
    linked = _linked(tmp_path, controller, exam, score=3.0)
    monkeypatch.setattr(BlattwerkBridge, "read_manifest", lambda _bridge, source: _reworded_manifest())
    monkeypatch.setattr(dialog_services.formdialog, "askform", lambda title, sections, **kw: {"1B|0": "1"})
    texts = []
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda title, text, options, **kw: texts.append(text) or options[0].key)
    reloaded = controller.reload_blattwerk_immediate(exam=linked)
    assert "nur umformuliert oder umsortiert: 1B" in texts[0]
    assert reloaded.expectation_ticks == {"anna": {"1B": [0, 1]}} and reloaded.person_task_completions[0].is_finished
    assert controller._deps.score_repository.load_scores(exam=reloaded) == {"anna": {"1B": 3.0}}
    assert app.statuses[-1] == "Aus Blattwerk neu eingelesen: probe.kbw"


def test_replaced_drops_ticks_recomputes_points_reopens_and_undoes_as_one_step(tmp_path: Path, monkeypatch):
    controller, app, exam = _setup(tmp_path)
    linked = _linked(tmp_path, controller, exam, score=3.0)
    monkeypatch.setattr(BlattwerkBridge, "read_manifest", lambda _bridge, source: _reworded_manifest())
    monkeypatch.setattr(dialog_services.formdialog, "askform", lambda title, sections, **kw: {"1B|0": "drop"})
    texts = []
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda title, text, options, **kw: texts.append(text) or options[0].key)
    reloaded = controller.reload_blattwerk_immediate(exam=linked)
    assert "Häkchen entfallen" in texts[0] and "„Klares Urteil“ bei 1 Person" in texts[0]
    assert reloaded.expectation_ticks == {"anna": {"1B": [0]}} and not reloaded.person_task_completions[0].is_finished
    assert controller._deps.score_repository.load_scores(exam=reloaded) == {"anna": {"1B": 2.0}}
    assert app.statuses[-1].endswith("1 Bewertung(en) aus den Häkchen neu berechnet")
    assert controller.reload_blattwerk_immediate(exam=reloaded) is None and app.statuses[-1] == "Die Blattwerk-Klausur ist unverändert."
    controller.undo()
    restored = _saved(controller, linked)
    assert restored.blattwerk.manifest == manifest()
    assert controller._deps.score_repository.load_scores(exam=restored) == {"anna": {"1B": 3.0}}


def test_new_kbw_with_folder_rename_moves_the_recomputed_scores_along(tmp_path: Path, monkeypatch):
    controller, _app, exam = _setup(tmp_path)
    linked = _linked(tmp_path, controller, exam, score=3.0)
    controller._save_exam_guarded(linked)  # ticks and task on disk, as after correcting
    other = tmp_path / "neu.kbw"
    other.write_text("x", encoding="utf-8")
    monkeypatch.setattr(dialog_services.formdialog, "askform", lambda title, sections, **kw: {"1B|0": "drop"})
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda title, text, options, **kw: options[0].key)
    moved = controller.edit_exam_details_immediate(
        exam=_saved(controller, linked), details=ExamDetails("Mathe", blattwerk_source=str(other)), folder_name="Mathe neu",
        blattwerk=BlattwerkLink(str(other), "t", _reworded_manifest()),
    )
    assert Path(moved.folder_path).name == "Mathe neu"
    assert controller._deps.score_repository.load_scores(exam=moved) == {"anna": {"1B": 2.0}}
    controller.undo()
    old_folder = tmp_path / "Mathe alt"
    assert (old_folder / "korrektor_scores.csv").is_file() and not (tmp_path / "Mathe neu").exists()
    restored = controller._deps.exam_repository.load_exam(old_folder / "korrektor_klausur.json")
    assert controller._deps.score_repository.load_scores(exam=restored) == {"anna": {"1B": 3.0}}
    controller.redo()
    again = controller._deps.exam_repository.load_exam(tmp_path / "Mathe neu" / "korrektor_klausur.json")
    assert controller._deps.score_repository.load_scores(exam=again) == {"anna": {"1B": 2.0}}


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
