"""The percentage of the Auto-Justierung: phases get their share by cost, and the display never runs backwards."""

from korrektor.infrastructure.imaging.adjust_effort import COPY, Effort
from korrektor.infrastructure.imaging.analysis_progress import WorkMeter


def _shown(meter: WorkMeter, share: float) -> float:
    progress = meter.at(share)
    return progress.done / progress.total


def test_a_phase_gets_its_share_of_what_is_left():
    meter = WorkMeter()
    meter.begin("Seiten lesen", cost=1, later=3)
    assert _shown(meter, 0.5) == 0.125 and _shown(meter, 1.0) == 0.25
    meter.begin("Dopplungen prüfen", cost=8, later=1)  # more to do than expected: the rest is divided anew
    assert _shown(meter, 0.0) == 0.25 and str(meter.at(0.5)) == "Dopplungen prüfen … 58 %"
    meter.begin("Ausrichten", cost=0, later=0)
    assert _shown(meter, 0.0) == 0.583  # an empty phase moves nothing
    meter.begin("Ränder prüfen", cost=1, later=0)
    assert _shown(meter, 1.0) == 1.0


def test_it_never_runs_backwards_and_hands_on_the_result():
    meter = WorkMeter()

    def steps():
        yield 0.6
        yield 0.2  # a guess that was too high before
        return "fertig"

    meter.begin("Grundseiten suchen", cost=1, later=1)
    run, shown = meter.follow(steps()), []
    try:
        while True:
            shown.append(next(run).done)
    except StopIteration as stop:
        assert stop.value == "fertig"
    assert shown == [300, 300]
    meter.begin("Ausrichten", cost=1, later=0)
    assert _shown(meter, 0.0) == 0.5  # the phase before is complete, whatever it yielded last


def test_after_a_complete_nachscan_the_second_copies_are_most_of_the_work():
    """User report 2027-01-01: two minutes at 67 %, because comparing the copies was not counted at all."""
    effort = Effort(pages=80, new=40, slots=4, with_template=True, only_new=True)
    assert effort.copies == 40 * COPY and effort.copies > effort.place + effort.finish + effort.match
