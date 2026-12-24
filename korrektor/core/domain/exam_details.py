"""The user-entered descriptive data of an exam: name, Klasse, Fach, Blattwerk-Klausur (one value for create, import and edit)."""

from __future__ import annotations

from dataclasses import dataclass

from korrektor.core.domain.models import ExamProject


@dataclass(frozen=True, slots=True)
class ExamDetails:
    """Name, Klasse and Fach of an exam, as typed (outer whitespace stripped by `stripped`).

    ``name`` is required (an exam needs a title in the overview); Klasse and
    Fach are optional placeholders for the Sammelexport naming scheme
    (``{Klasse}``/``{Fach}``) and may stay empty. The exam folder is *not*
    part of it - it is the exam's identity on disk, renamed separately.
    ``blattwerk_source``: path of the linked Blattwerk exam (`.kbw`), empty
    without one; the catalog read from it is `ExamProject.blattwerk`.
    """

    name: str
    school_class: str = ""
    subject: str = ""
    blattwerk_source: str = ""

    @classmethod
    def of(cls, exam: ExamProject) -> ExamDetails:
        """The current details of ``exam``."""
        source = exam.blattwerk.source if exam.blattwerk is not None else ""
        return cls(exam.exam_name, exam.school_class, exam.subject, source)

    def stripped(self) -> ExamDetails:
        """Copy with outer whitespace removed from every field (the form keeps what was typed)."""
        return ExamDetails(self.name.strip(), self.school_class.strip(), self.subject.strip(), self.blattwerk_source.strip())

    def has_name(self) -> bool:
        """True when the (stripped) name is not empty."""
        return bool(self.name.strip())
