"""Long analyses in slices (`adapters/gui/sliced_run`): order of callbacks, cancel, failure. No window needed."""

from __future__ import annotations

from korrektor.adapters.gui.sliced_run import SlicedRun


class _Loop:
    """Stand-in for a widget's ``after``: `run` executes what is scheduled."""

    def __init__(self) -> None:
        self.waiting: dict[str, object] = {}

    def after(self, _delay: int, callback) -> str:
        name = f"after{len(self.waiting)}"
        self.waiting[name] = callback
        return name

    def after_cancel(self, name: str) -> None:
        self.waiting.pop(name, None)

    def run(self) -> None:
        while self.waiting:
            self.waiting.pop(next(iter(self.waiting)))()


def _run(steps, monkeypatch, *, slice_seconds: float = 0.0):
    """A run over the generator ``steps`` with a log of its callbacks; by default one step per slice."""
    ticks = iter(range(10_000))
    monkeypatch.setattr("korrektor.adapters.gui.sliced_run.time.perf_counter", lambda: next(ticks) * 0.04)
    loop, log = _Loop(), []
    run = SlicedRun(loop, steps, on_progress=lambda p: log.append(p), on_done=lambda r: log.append(("done", r)), on_failed=lambda e: log.append(("failed", str(e))))
    return run, loop, log


def test_progress_then_the_result_once(monkeypatch):
    def steps():
        yield 1
        yield 2
        return "result"

    run, loop, log = _run(steps(), monkeypatch)
    run.start()
    assert log == [1] and loop.waiting
    loop.run()
    assert log == [1, 2, ("done", "result")]


def test_cancel_closes_the_analysis_and_calls_nothing_more(monkeypatch):
    closed = []

    def steps():
        try:
            while True:
                yield 1
        finally:
            closed.append(True)

    run, loop, log = _run(steps(), monkeypatch)
    run.start()
    run.cancel()
    assert closed == [True] and not loop.waiting and log == [1]


def test_cancel_from_a_progress_callback_schedules_nothing(monkeypatch):
    def steps():
        while True:
            yield 1

    run, loop, _log = _run(steps(), monkeypatch)
    run._on_progress = lambda _progress: run.cancel()
    run.start()
    assert not loop.waiting


def test_a_failure_is_reported_instead_of_a_result(monkeypatch):
    def steps():
        yield 1
        raise ValueError("kaputt")

    run, loop, log = _run(steps(), monkeypatch)
    run.start()
    loop.run()
    assert log == [1, ("failed", "kaputt")]
