"""Erwartungen speichern: `.kbw`, Klausur und Punkte als ein Schritt, nie über eine fremde Änderung."""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal as D
from pathlib import Path

import pytest
from bw_gui.files import FileLockedError

from korrektor.adapters.gui import blattwerk_texts as texts
from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.blattwerk_catalog import BlattwerkLink, catalog_from_manifest
from korrektor.core.domain.blattwerk_edit_contract import EditItem, RawExpectation, TargetEdit
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.core.domain.model_students import PersonTaskCompletion
from korrektor.core.domain.models import RegionAssignment, RegionBox, TaskDefinition
from korrektor.infrastructure.blattwerk import blattwerk_bridge
from korrektor.infrastructure.blattwerk.blattwerk_bridge import TOO_OLD_TEXT, BlattwerkBridge, BlattwerkUnavailable, find_blattwerk
from tests.blattwerk_fixtures import KBW, manifest
from tests.fake_blattwerk_edit import FakeBlattwerk, kbw_bytes
from tests.test_exam_details_edit_immediate import _setup

_KORREKTOR_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class _Case:
    """Eine Klausur mit `.kbw`, in der Anna 1B mit „Klares Urteil“ + „Weg eins“ (3 P) fertig hat."""

    controller: object
    app: object
    exam: object
    kbw: Path
    fake: FakeBlattwerk | None
    questions: list[str]
    messages: list[str]
    student: str = ""
    answer: bool = True

    def files(self) -> tuple[bytes, bytes, bytes]:
        folder = Path(self.exam.folder_path)
        return self.kbw.read_bytes(), (folder / "korrektor_klausur.json").read_bytes(), (folder / "korrektor_scores.csv").read_bytes()

    def saved(self):
        return self.controller._deps.exam_repository.load_exam(Path(self.exam.folder_path) / "korrektor_klausur.json")

    def scores(self) -> dict:
        return self.controller._deps.score_repository.load_scores(exam=self.saved())

    def save(self, items, *, answer=True):
        """Bearbeitung öffnen und 1B mit ``items(entries)`` speichern; ``answer`` gilt für die Rückfrage."""
        self.answer = answer
        exam, version = self.controller.start_expectation_edit(exam=self.exam)
        wanted = items([EditItem(i, raw) for i, raw in enumerate(version.view.targets[("1B", False)])])
        return self.controller.save_expectations_immediate(exam=exam, version=version, edits=[TargetEdit("1B", False, tuple(wanted))], name="1B")


def _case(tmp_path: Path, monkeypatch, content: bytes, fake: FakeBlattwerk | None) -> _Case:
    """Die Klausur aufbauen; ohne ``fake`` antwortet das echte Blattwerk neben dem Korrektor."""
    controller, app, exam = _setup(tmp_path)
    if fake is None:
        controller._deps = replace(controller._deps, blattwerk=BlattwerkBridge(_KORREKTOR_ROOT))
    kbw = tmp_path / "probe.kbw"
    kbw.write_bytes(content)
    raw = controller._deps.blattwerk.read_manifest(kbw)
    linked = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails("Mathe", blattwerk_source=str(kbw)), folder_name="Mathe alt", blattwerk=BlattwerkLink(str(kbw), "t", raw))
    linked.tasks = [TaskDefinition("1B", "1B", 3.0)]
    linked.regions = [RegionAssignment("r1", "", 1, RegionBox(0, 0, 50, 50), ["1B"], ["A"])]
    student = linked.students[0].student_id
    linked.expectation_ticks = {student: {"1B": [0, 1]}}
    linked.person_task_completions = [PersonTaskCompletion(student, "1B")]
    controller._write_scores_csv(exam=linked, entries=[(student, "1B", 3.0, 3.0)])
    controller._save_exam_guarded(linked)
    case = _Case(controller, app, None, kbw, fake, [], [])
    case.exam = controller._deps.exam_repository.load_exam(Path(linked.folder_path) / "korrektor_klausur.json")
    case.student = student
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda title, text, **kw: case.questions.append(text) or case.answer)
    for kind in ("showerror", "showinfo"):
        monkeypatch.setattr(dialog_services.messagebox, kind, lambda title, text, **kw: case.messages.append(text))
    return case


@pytest.fixture
def case(tmp_path, monkeypatch) -> _Case:
    return _case(tmp_path, monkeypatch, kbw_bytes(), FakeBlattwerk(monkeypatch))


def _reword(items):
    return [replace(items[0], raw=replace(items[0].raw, text="Neuer Wortlaut")), *items[1:]]


def _delete_first(items):
    """„Klares Urteil“ (abgehakt, 1 P) durch eine neue, noch nicht abgehakte Erwartung ersetzen; die Summe bleibt."""
    return [*items[1:], EditItem(None, RawExpectation("Ersatz", D(1)))]


def test_a_new_wording_is_saved_without_a_question_and_undone_in_one_step(case):
    before = case.files()
    result = case.save(_reword)
    after = case.files()
    assert result.exam is not None and case.questions == [] and case.messages == []
    assert result.exam.blattwerk.catalog.task("1B").expectations[0].plain == "Neuer Wortlaut"
    assert result.exam.expectation_ticks == case.exam.expectation_ticks and case.scores() == {case.student: {"1B": 3.0}}
    assert before[0] != after[0] and "Neuer Wortlaut".encode() in after[0]
    assert case.app.statuses[-1] == "Erwartungshorizont 1B gespeichert" and case.controller.undo_label() == "Erwartungshorizont bearbeitet: 1B"
    assert case.controller.undo() and case.kbw.read_bytes() == before[0] and case.saved().blattwerk.manifest == manifest()
    assert case.controller.redo() and case.kbw.read_bytes() == after[0]
    assert case.saved().blattwerk.catalog.task("1B").expectations[0].plain == "Neuer Wortlaut"


def test_deleting_a_ticked_expectation_asks_first_and_moves_the_scores_along(case):
    before = case.files()
    result = case.save(_delete_first)
    assert "„Klares Urteil“ bei 1 Person" in case.questions[0] and "Anna, 1B: 3 → 2 P" in case.questions[0]
    assert result.exam.expectation_ticks == {case.student: {"1B": [0]}} and not result.exam.person_task_completions[0].is_finished
    assert case.scores() == {case.student: {"1B": 2.0}} and "1 Bewertung(en)" in case.app.statuses[-1]
    assert case.controller.undo()
    assert (case.kbw.read_bytes(), case.files()[2]) == (before[0], before[2])
    restored = case.saved()
    assert restored.expectation_ticks == case.exam.expectation_ticks and restored.person_task_completions[0].is_finished


def test_declining_the_question_writes_nothing(case):
    before = case.files()
    result = case.save(_delete_first, answer=False)
    assert (result.exam, result.problem) == (None, None) and case.files() == before


def test_a_refusal_comes_back_with_its_row_and_writes_nothing(case):
    before = case.files()
    case.fake.refusal = {"code": "EE004", "message": "geht nicht", "target": {"code": "1B", "notes": False}, "position": 1}
    result = case.save(_reword)
    assert (result.problem, result.target, result.position) == ("geht nicht", ("1B", False), 1) and case.files() == before


def test_a_file_changed_meanwhile_is_never_overwritten(case):
    exam, version = case.controller.start_expectation_edit(exam=case.exam)
    foreign = kbw_bytes() + b"\n"
    case.kbw.write_bytes(foreign)
    items = tuple(EditItem(i, raw) for i, raw in enumerate(version.view.targets[("1B", False)]))
    result = case.controller.save_expectations_immediate(exam=exam, version=version, edits=[TargetEdit("1B", False, items)], name="1B")
    assert result.problem == texts.EDIT_CHANGED_TEXT and case.kbw.read_bytes() == foreign and case.fake.requests == []


def test_undo_refuses_after_a_foreign_change_and_can_be_tried_again(case):
    before = case.files()
    case.save(_reword)
    edited = case.kbw.read_bytes()
    case.kbw.write_bytes(edited + b"\n")
    changed = case.files()
    assert not case.controller.undo()
    assert "inzwischen geändert" in case.messages[-1] and case.files() == changed
    case.kbw.write_bytes(edited)
    assert case.controller.undo() and case.kbw.read_bytes() == before[0]


@pytest.mark.parametrize("failing", ["exam", "scores"])
def test_a_failed_save_puts_every_file_back(case, monkeypatch, failing):
    before = case.files()

    def fail(*_args, **_kwargs):
        raise FileLockedError("Die Datei ist gesperrt.", path=case.kbw)

    if failing == "exam":
        monkeypatch.setattr(type(case.controller._deps.exam_repository), "save_exam", fail)
    else:
        monkeypatch.setattr(type(case.controller._deps.save_score_usecase), "execute", fail)
    label = case.controller.undo_label()
    result = case.save(_delete_first)
    assert "gesperrt" in result.problem and case.controller.undo_label() == label
    now = case.files()
    assert (now[0], now[2]) == (before[0], before[2])
    assert case.saved().blattwerk.manifest == manifest() and case.saved().expectation_ticks == case.exam.expectation_ticks


def test_an_undo_that_fails_half_way_leaves_the_kbw_as_it_was(case, monkeypatch):
    case.save(_reword)
    edited = case.kbw.read_bytes()

    def fail(*_args, **_kwargs):
        raise FileLockedError("Die Datei ist gesperrt.", path=case.kbw)

    with monkeypatch.context() as patch:
        patch.setattr(type(case.controller._deps.exam_repository), "write_exam_payload", fail)
        assert not case.controller.undo()
    assert case.kbw.read_bytes() == edited and case.controller.undo()


def test_a_changed_file_is_read_again_first_or_not_edited_at_all(case):
    raw = manifest()
    raw["tasks"][0]["expectations"][1]["plain"] = "In Blattwerk geändert"
    case.kbw.write_bytes(kbw_bytes(raw))
    case.answer = False
    assert case.controller.start_expectation_edit(exam=case.exam) is None and case.questions == [texts.EDIT_STALE_TEXT]
    case.answer = True
    exam, version = case.controller.start_expectation_edit(exam=case.exam)
    assert exam.blattwerk.manifest == raw == version.view.manifest and case.saved().blattwerk.manifest == raw


def test_the_backup_follows_blattwerks_setting_and_never_stops_saving(case):
    original = case.kbw.read_text(encoding="utf-8")
    case.save(_reword)
    assert case.fake.backups == []
    case.controller.undo()
    case.fake.backup_on = True
    case.save(_reword)
    assert case.fake.backups == [original]
    case.controller.undo()
    case.fake.backup_fails = True
    assert case.save(_reword).exam is not None and "Sicherungskopie fehlgeschlagen: kein Platz" in case.app.statuses[-1]


def test_missing_link_file_and_answer_are_named(case, monkeypatch):
    case.kbw.unlink()
    assert case.controller.start_expectation_edit(exam=case.exam) is None and "fehlt" in case.messages[-1]
    unlinked = replace(case.exam, blattwerk=None)
    assert case.controller.start_expectation_edit(exam=unlinked) is None and case.messages[-1] == texts.NO_LINK_TEXT


def test_an_older_blattwerk_is_named_as_such(tmp_path):
    cli = tmp_path / "blattwerk" / "blattwerk" / "cli"
    cli.mkdir(parents=True)
    (cli / "exam_manifest_cli.py").write_text("", encoding="utf-8")
    with pytest.raises(BlattwerkUnavailable, match="aktualisieren"):
        BlattwerkBridge(tmp_path / "korrektor").read_expectations("x.kbw")
    assert "aktualisieren" in TOO_OLD_TEXT


_REAL = find_blattwerk(_KORREKTOR_ROOT)


@pytest.mark.skipif(_REAL is None or blattwerk_bridge.blattwerk_python(_REAL) is None, reason="Blattwerk nicht als Nachbar-Repo vorhanden")
def test_contract_with_the_real_blattwerk(tmp_path, monkeypatch):
    """Vertragstest: Öffnen, Ändern, Ablehnen und Zurücknehmen mit dem echten Blattwerk an der synthetischen Klausur.

    `conftest._isolated_appdata` gilt auch für den Unterprozess: Blattwerk sieht nie die echten Einstellungen.
    """
    source = KBW.replace("\n", "\r\n").encode("utf-8")
    case = _case(tmp_path, monkeypatch, source, None)

    def edit(items):
        return [replace(items[0], raw=replace(items[0].raw, text="Urteil *neu*")), *items[1:], EditItem(None, RawExpectation("Rechnung falsch", D(-1)))]

    result = case.save(edit)
    expected = source.replace(b"Klares Urteil (1P En)", b"Urteil *neu* (1P En)").replace("(−0,5P Fo)\r\n".encode(), "(−0,5P Fo)\r\nRechnung falsch (−1P)\r\n".encode())
    assert result.problem is None and case.kbw.read_bytes() == expected
    assert [item.plain for item in result.exam.blattwerk.catalog.task("1B").expectations][::5] == ["Urteil neu", "Rechnung falsch"]
    catalog_from_manifest(result.exam.blattwerk.manifest)
    case.exam = result.exam
    refused = case.save(lambda items: items[1:])
    assert refused.exam is None and "2" in refused.problem and "3" in refused.problem and case.kbw.read_bytes() == expected
    assert case.controller.undo() and case.kbw.read_bytes() == source
