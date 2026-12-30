"""The user-entered descriptive data of an exam: name, Kurs or Klasse and Fach, Abschlussprüfung, Blattwerk-Klausur (one value for create, import and edit)."""

from __future__ import annotations

from dataclasses import dataclass, replace

from stammbuch.course_key import CourseKey

from korrektor.core.domain.models import ExamProject


@dataclass(frozen=True, slots=True)
class ExamDetails:
    """Name and origin of an exam, as typed (tidied by `stripped`).

    ``name`` is required (an exam needs a title in the overview); Klasse and
    Fach are optional placeholders for the Sammelexport naming scheme
    (``{Klasse}``/``{Fach}``) and may stay empty. The exam folder is *not*
    part of it - it is the exam's identity on disk, renamed separately.
    ``course`` names group, subject and school year at once, so `stripped`
    drops Klasse and Fach next to it: two answers to one question could contradict.
    ``catalog_path``: path of the linked Blattwerk exam (`.kbw`), empty
    without one; the catalog read from it is `ExamProject.catalog_link`.
    """

    name: str
    school_class: str = ""
    subject: str = ""
    catalog_path: str = ""
    course: CourseKey | None = None
    is_final_exam: bool = False

    @classmethod
    def of(cls, exam: ExamProject) -> ExamDetails:
        """The current details of ``exam``."""
        source = exam.catalog_link.source if exam.catalog_link is not None else ""
        return cls(exam.exam_name, exam.school_class, exam.subject, source, exam.course, exam.is_final_exam)

    def stripped(self) -> ExamDetails:
        """Copy without outer whitespace, and with a course also without Klasse and Fach (the form keeps what was typed)."""
        school_class, subject = ("", "") if self.course else (self.school_class.strip(), self.subject.strip())
        return replace(
            self, name=self.name.strip(), school_class=school_class, subject=subject, catalog_path=self.catalog_path.strip()
        )

    def applied_to(self, exam: ExamProject) -> ExamProject:
        """Copy of ``exam`` with these details; the Blattwerk link is not touched (it needs its catalog, `CatalogLinkReader`)."""
        return replace(
            exam, exam_name=self.name, school_class=self.school_class, subject=self.subject,
            course=self.course, is_final_exam=self.is_final_exam,
        )

    def has_name(self) -> bool:
        """True when the (stripped) name is not empty."""
        return bool(self.name.strip())
