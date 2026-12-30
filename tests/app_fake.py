"""What every fake main window of the controller tests needs once a step has a place (`StepPlace`)."""

from __future__ import annotations

from decimal import Decimal

from stammbuch.point_step import DEFAULT_POINT_STEP

from korrektor.core.domain.step_place import StepPlace


class AppWithoutOpenExam:
    """Base of the fakes: no exam is open, so the controller reads the names from the saved exam."""

    def point_step(self) -> Decimal:
        """The default smallest point step, as for a user who never chose one (`MainWindowPointStepMixin`)."""
        return DEFAULT_POINT_STEP

    def open_exam(self) -> None:
        """No exam is open in these tests."""

    def show_step_place(self, place: StepPlace) -> None:
        """There is no view that could move."""
