"""When the personal data of an exam is due for deletion (the rule itself: `stammbuch.retention`)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

from stammbuch.course_key import CourseKey
from stammbuch.retention import Deferral, RetentionPolicy, RetentionStatus
from stammbuch.school_term import SchoolYear

from korrektor.core.domain.models import ExamProject

FINAL_EXAM_HOLD_YEARS = 2
"""Final examinations are kept two more years (RdErl. 29.5.2020, 3.1.4)."""


@dataclass(frozen=True, slots=True)
class ExamOrigin:
    """What decides the deletion period of an exam.

    Attributes:
        course: Its course; names the school year.
        created_at: ISO time of creation; counts only without a course.
        is_final_exam: Whether it is a final examination.
        is_anonymized: Whether it no longer names anybody; then there is no period.
    """

    course: CourseKey | None
    created_at: str
    is_final_exam: bool
    is_anonymized: bool

    @classmethod
    def of(cls, exam: ExamProject) -> ExamOrigin:
        """Take the origin from a loaded exam."""
        return cls(exam.course, exam.created_at, exam.is_final_exam, exam.is_anonymized)


@dataclass(frozen=True, slots=True)
class ExamRetention:
    """The deletion period of one exam.

    Attributes:
        key: Key for a postponement.
        exam_id: The exam.
        label: Name for the dialog.
        status: Where the period stands today.
        is_estimated: Whether the school year was taken from the creation date.
    """

    key: str
    exam_id: str
    label: str
    status: RetentionStatus
    is_estimated: bool


def retention_key(exam_id: str) -> str:
    """Key under which a postponement of the exam is stored."""
    return f"klausur:{exam_id}"


def exam_retentions(
    exams: Iterable[tuple[str, str, ExamOrigin]], policy: RetentionPolicy, today: date, deferrals: Mapping[str, Deferral]
) -> list[ExamRetention]:
    """The deletion periods of all exams that still name persons, running ones included.

    Args:
        exams: ``(exam_id, name, origin)`` of every exam.
        policy: The periods set by the user.
        today: The day to judge.
        deferrals: Postponements by key.
    """
    items = []
    for exam_id, name, origin in exams:
        if origin.is_anonymized:
            continue
        key = retention_key(exam_id)
        year = origin.course.term.school_year if origin.course else SchoolYear.containing(_created_on(origin.created_at), policy.year_end)
        hold = FINAL_EXAM_HOLD_YEARS if origin.is_final_exam else 0
        status = policy.status(year, today, deferral=deferrals.get(key), hold_years=hold)
        label = f"{name} ({origin.course})" if origin.course else name
        items.append(ExamRetention(key, exam_id, label, status, origin.course is None))
    return items


def _created_on(created_at: str) -> date:
    """Day of creation.

    Raises:
        ValueError: The exam file names no valid day; the text is meant for the user.
    """
    try:
        return datetime.fromisoformat(created_at.replace("Z", "+00:00")).date()
    except ValueError:
        raise ValueError(f"Eine Klausur nennt kein gültiges Anlagedatum: {created_at!r}") from None
