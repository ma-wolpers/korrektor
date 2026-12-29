"""What every fake main window of the controller tests needs once a step has a place (`StepPlace`)."""

from __future__ import annotations

from korrektor.core.domain.step_place import StepPlace


class AppWithoutOpenExam:
    """Base of the fakes: no exam is open, so the controller reads the names from the saved exam."""

    def open_exam(self) -> None:
        """No exam is open in these tests."""

    def show_step_place(self, place: StepPlace) -> None:
        """There is no view that could move."""
