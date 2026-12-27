"""Learning task marks from saved regions: which place is taken, what is stored, what it changes. Invented pages only."""

from __future__ import annotations

import numpy as np
import pytest
from bw_gui.files import FileServiceError

from korrektor.core.domain.mark_samples import MarkSample, marks_to_learn, page_key
from korrektor.core.domain.mark_sequence import MarkEvidence
from korrektor.core.domain.mark_suggestions import ReadPage, SettledFrame
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.mark_classifier import load_classifier
from korrektor.infrastructure.imaging.mark_learning import learned_classifier, samples_from
from korrektor.infrastructure.imaging.mark_reader import read_page, readable_places
from korrektor.infrastructure.repositories import mark_sample_repository
from korrektor.infrastructure.repositories.mark_sample_repository import JsonMarkSampleRepository
from test_mark_reader import _page

SIZE = 10.0


def _place(x: float, y: float, **odds: float) -> MarkEvidence:
    """A place that may be a mark; ``_2C=3.0`` means "2c)" with log odds 3."""
    forms = {(int(name[1:-1] or 0) if name[-1].isalpha() else int(name[1:]), name[-1] if name[-1].isalpha() else ""): value for name, value in odds.items()}
    return MarkEvidence(1, x, y, SIZE, forms)


def _learned(places: list[MarkEvidence], *frames: SettledFrame):
    return marks_to_learn(ReadPage(1, 600.0, 800.0, [], SIZE, places), frames)


def _frame(*codes: str, box=(40.0, 100.0, 500.0, 200.0)) -> SettledFrame:
    return SettledFrame(1, box, codes)


def test_only_what_is_written_is_learned():
    assert _learned([_place(50, 110, _C=2.0)], _frame("2C")) == [(0, (0, "C"))]
    assert _learned([_place(50, 110, _C=2.0, _2C=3.0)], _frame("2C")) == [(0, (2, "C"))]
    assert _learned([_place(50, 110, _1=2.0)], _frame("1A", "1B", "1C")) == [(0, (1, ""))]


def test_a_mark_above_or_left_of_an_old_narrow_frame_is_found():
    narrow = _frame("2C", box=(120.0, 100.0, 500.0, 200.0))

    assert _learned([_place(50, 90, _C=2.0)], narrow) == [(0, (0, "C"))]
    assert _learned([_place(50, 112, _C=2.0)], narrow) == [(0, (0, "C"))]


def test_without_a_fitting_mark_nothing_is_guessed():
    assert _learned([_place(50, 110, _D=5.0)], _frame("2C")) == []  # another task
    assert _learned([_place(50, 110, _C=-1.0)], _frame("2C")) == []  # hardly looks like it
    assert _learned([_place(50, 300, _C=5.0)], _frame("2C")) == []  # too far below
    assert _learned([_place(50, 110, _C=5.0)], _frame("2.1A")) == []  # no code the reader knows


def test_a_mark_belongs_to_the_frame_it_stands_in():
    upper, lower = _frame("2C", box=(40.0, 100.0, 500.0, 200.0)), _frame("3C", box=(40.0, 205.0, 500.0, 300.0))

    assert _learned([_place(50, 195, _C=4.0)], upper, lower) == []


def _sample(page: str, letter: str = "A", model: str = "m") -> MarkSample:
    return MarkSample(page, (0, letter), b"bild", b"merkmale", model)


@pytest.fixture
def repository(tmp_path, monkeypatch) -> JsonMarkSampleRepository:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    return JsonMarkSampleRepository(app_name="KorrektorTest", base_dir=tmp_path)


def test_a_page_read_again_replaces_only_its_own_samples(repository):
    assert repository.load() == []
    repository.replace_pages({"p1", "p2"}, [_sample("p1"), _sample("p2", "B")])
    repository.replace_pages({"p1"}, [_sample("p1", "C")])
    assert repository.load() == [_sample("p2", "B"), _sample("p1", "C")]

    repository.replace_pages({"p1"}, [])  # its region was undone
    assert repository.load() == [_sample("p2", "B")]
    repository.clear()
    assert repository.load() == []


def test_the_store_keeps_the_newest_and_no_names(repository, monkeypatch):
    monkeypatch.setattr(mark_sample_repository, "MOST_SAMPLES", 2)
    key = page_key("mathe-klausur-10b", "Muster, Mia.pdf", 3)
    repository.save([_sample("alt"), _sample("neu"), _sample(key)])

    assert [sample.page for sample in repository.load()] == ["neu", key]
    content = repository._file.read_text("utf-8")
    assert "Mia" not in content and "mathe" not in content


def test_a_broken_store_is_empty_but_a_locked_one_is_not(repository, monkeypatch):
    repository.save([_sample("p1")])
    repository._file.write_text("{kaputt", "utf-8")
    assert repository.load() == []

    def locked(*_args, **_kwargs):
        raise FileServiceError("gesperrt")

    repository.save([_sample("p1")])
    with monkeypatch.context() as patch:
        patch.setattr(mark_sample_repository, "read_json_or_default", locked)
        with pytest.raises(FileServiceError):
            repository.replace_pages({"p2"}, [_sample("p2")])
    assert repository.load() == [_sample("p1")]


def _finish(run):
    """Return value and yielded steps of a generator."""
    steps = []
    while True:
        try:
            steps.append(next(run))
        except StopIteration as stop:
            return stop.value, steps


def test_from_a_read_page_to_a_model_that_knows_better():
    read = readable_places(read_page(_page([(110, 120, "1a) Der Graph steigt"), (110, 330, "b) Der Graph ist flach")])), 1)
    scale = tuning.MARK_DPI / 72
    frames = [SettledFrame(1, (90 / scale, top / scale, 900 / scale, (top + 100) / scale), (code,)) for top, code in ((90, "1A"), (300, "1B"))]
    samples = samples_from(read, frames, "p1")
    assert [sample.written for sample in samples] == [(1, "A"), (0, "B")]

    # The same picture called "D" many times over: the model gives way, but only for letters.
    wrong = [MarkSample("p", (0, "D"), samples[1].strip, samples[1].features, samples[1].model)] * 200
    (model, stored_again), steps = _finish(learned_classifier(wrong))
    strip = next(place.strip for item, place in zip(read.page.evidence, read.places) if place.strip.tobytes() and (0, "B") in item.odds)
    (before,), (after,) = load_classifier().read([strip]), model.read([strip])
    assert after.letter[3] > before.letter[3] and np.allclose(before.kind, after.kind)
    assert stored_again is None and steps == []


def test_a_new_model_reads_the_stored_pictures_again():
    read = readable_places(read_page(_page([(110, 120, "1a) Der Graph steigt")])), 1)
    scale = tuning.MARK_DPI / 72
    (sample,) = samples_from(read, [SettledFrame(1, (90 / scale, 90 / scale, 900 / scale, 200 / scale), ("1A",))], "p1")
    old = MarkSample(sample.page, sample.written, sample.strip, b"\0" * len(sample.features), "altes Modell")

    (_model, stored_again), steps = _finish(learned_classifier([old, sample]))

    assert len(steps) == 1 and stored_again[1] == sample and stored_again[0].model == sample.model
    fresh, known = (np.frombuffer(item.features, dtype=np.float16) for item in (stored_again[0], sample))
    assert np.allclose(fresh, known, atol=0.02)


def test_nothing_learned_leaves_the_shipped_model():
    (model, stored_again), _steps = _finish(learned_classifier([]))
    assert model is load_classifier() and stored_again is None
