from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any
from uuid import uuid4

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.core.domain.annotation_move import clamp_into_box
from korrektor.core.domain.annotation_sync import build_annotation_clones, sync_group_members
from korrektor.core.domain.mark_labels import counted_marks
from korrektor.core.domain.mark_transform import Orientation, clamp_mark_size
from korrektor.core.domain.models import ExamProject, PdfAnnotation
from korrektor.core.domain.step_place import StepPlace

MarkStyleChange = dict[str, Any]
"""New values by field name of `PdfAnnotation`."""


class UiIntentControllerAnnotationsMixin:
    """Immediate, sofort-persistierte Mutationen einzelner Korrektur-Annotationen.

    Vor diesem Mixin mutierten Platzieren/Verschieben/Groesse/Rotation/Farbe/
    Loeschen einer Annotation direkt `MainWindow._current_exam.pdf_annotations`
    im GUI-Mixin, ohne jede Persistenz oder History (Meilenstein 0.3 der
    Korrektor-Wunschliste) - nur die zwei Bulk-Mechanismen (Supersymbol,
    Durchdruecken) waren bereits korrekt sofort-persistiert. Jede Methode
    hier folgt dem etablierten `apply_super_symbol_immediate`-Muster:
    Snapshot vor der Mutation -> Mutation -> `save_exam`/`load_exam` -> ein
    `_record_exam_payload_action`-Aufruf, damit `Strg+Z`/`Strg+Y` exakt diese
    eine fachliche Aktion trifft - auch wenn sie (Sync-Gruppe) mehrere
    `PdfAnnotation`-Objekte gleichzeitig aendert.
    """

    @staticmethod
    def _find_annotation(exam: ExamProject, annotation_id: str) -> PdfAnnotation | None:
        return next((item for item in exam.pdf_annotations if item.annotation_id == annotation_id), None)

    @staticmethod
    def _group_or_self(exam: ExamProject, annotation: PdfAnnotation, *, include_detached: bool) -> list[PdfAnnotation]:
        """Resolve the annotations one style-mutation (Farbe/Groesse/Rotation) must touch together.

        A synced annotation touches every member of its `sync_group_id`
        (style attributes are never position_detached-exempt, see
        `sync_group_members`'s docstring); an unsynced one only touches
        itself. Falls back to `[annotation]` if the group ever resolves
        empty (defensive - should not happen for a `sync_group_id`-bearing
        annotation, since it is itself a member of its own group).
        """
        if not annotation.sync_group_id:
            return [annotation]
        members = sync_group_members(exam.pdf_annotations, annotation.sync_group_id, include_detached=include_detached)
        return members or [annotation]

    def _save_annotation_mutation_immediate(
        self, *, exam: ExamProject, description: str, before_payload: dict[str, object]
    ) -> ExamProject | None:
        """Persist an already applied change of the marks as one undo step, or take it back.

        Shared tail of every method here: the caller takes ``before_payload``, changes
        ``exam.pdf_annotations`` in memory and calls this. However many marks it touched,
        it is one step for Strg+Z. If saving fails, the marks of ``before_payload`` come
        back, nothing is recorded and the user gets a message, so an unsaved change never
        stays on screen. A caller must not change anything but the marks therefore.
        The place of the step comes from comparing both snapshots, no caller names it.
        """
        try:
            exam_file = self._deps.exam_repository.save_exam(exam)
            updated = self._deps.exam_repository.load_exam(exam_file)
        except Exception as exc:
            exam.pdf_annotations = ExamProject.from_dict(before_payload).pdf_annotations
            messagebox.showerror("Speichern fehlgeschlagen", f"Markierung konnte nicht gespeichert werden: {exc}")
            return None

        after_payload = updated.to_dict()
        self._record_exam_payload_action(
            description=description,
            exam_id=updated.exam_id,
            before_payload=before_payload,
            after_payload=after_payload,
            place=StepPlace.of_marks(updated, before_payload, after_payload),
        )
        self.refresh_exam_overview()
        return updated

    def _change_marks_immediate(
        self, *, exam: ExamProject, annotation_ids: Iterable[str], change: Callable[[PdfAnnotation], MarkStyleChange], description: str
    ) -> ExamProject | None:
        """Change the look of these marks, each together with its whole sync group, in one undo step.

        Args:
            exam: The open exam.
            annotation_ids: The marks; unknown ids are ignored.
            change: The new values of a mark's fields. The group takes over what the
                chosen mark gets, detached members included (only a position can be detached).
            description: Name of the undo step.

        Returns:
            The saved exam; ``None`` if there is none of the marks or saving failed.
        """
        ids = set(annotation_ids)
        chosen = [item for item in exam.pdf_annotations if item.annotation_id in ids]
        if not chosen:
            return None
        before_payload = exam.to_dict()
        for annotation in chosen:
            values = change(annotation)
            for member in self._group_or_self(exam, annotation, include_detached=True):
                for name, value in values.items():
                    setattr(member, name, value)
        return self._save_annotation_mutation_immediate(exam=exam, description=description, before_payload=before_payload)

    def place_annotations_immediate(
        self, *, exam: ExamProject, annotations: Sequence[PdfAnnotation], description: str = "Markierung gesetzt"
    ) -> ExamProject | None:
        """Add finished marks (placed, pasted, duplicated) and persist them as one undo step.

        The caller builds them, because only the GUI knows tool, colour and clipboard;
        this method owns persistence and undo.
        """
        before_payload = exam.to_dict()
        exam.pdf_annotations.extend(annotations)
        return self._save_annotation_mutation_immediate(exam=exam, description=description, before_payload=before_payload)

    def delete_annotations_immediate(
        self, *, exam: ExamProject, annotation_ids: Iterable[str], with_groups: bool
    ) -> ExamProject | None:
        """Delete marks in one undo step; ``None`` if none of them exists.

        Args:
            exam: The open exam.
            annotation_ids: The marks; unknown ids are ignored.
            with_groups: True deletes every member of their sync groups too: what the
                user deletes is gone for everybody. False deletes exactly these marks,
                for cleaning up stray copies (e.g. outside their region after "Alle PDFs
                überschreiben") while the others stay where they belong.
        """
        ids = set(annotation_ids)
        chosen = [item for item in exam.pdf_annotations if item.annotation_id in ids]
        if not chosen:
            return None
        groups = {item.sync_group_id for item in chosen if item.sync_group_id} if with_groups else set()
        description = "Sync-Gruppe gelöscht" if groups and len(chosen) == 1 else f"{counted_marks(len(chosen))} gelöscht"
        return self._remove_annotations_immediate(
            exam=exam, remove=lambda item: item.annotation_id in ids or item.sync_group_id in groups, description=description
        )

    def _remove_annotations_immediate(
        self, *, exam: ExamProject, remove: Callable[[PdfAnnotation], bool], description: str
    ) -> ExamProject | None:
        """Drop every annotation with ``remove(item)`` and persist it as one undo step (shared delete path)."""
        before_payload = exam.to_dict()
        exam.pdf_annotations = [item for item in exam.pdf_annotations if not remove(item)]
        return self._save_annotation_mutation_immediate(exam=exam, description=description, before_payload=before_payload)

    def resize_annotations_immediate(self, *, exam: ExamProject, annotation_ids: Sequence[str], delta: float) -> ExamProject | None:
        """Change the font size of these marks - and of their sync groups - by ``delta`` points, each within the limits."""
        return self._change_marks_immediate(
            exam=exam, annotation_ids=annotation_ids, change=lambda mark: {"font_size": clamp_mark_size(mark.font_size + delta)},
            description=f"Größe geändert: {counted_marks(len(annotation_ids))}",
        )

    def reorient_annotations_immediate(
        self, *, exam: ExamProject, annotation_ids: Sequence[str], change: Callable[[Orientation], Orientation]
    ) -> ExamProject | None:
        """Turn or mirror these marks - and their sync groups -, each around its own centre, in one undo step.

        The one write path for rotating and mirroring; ``change`` comes from
        `mark_transform` (``rotated``, ``flipped_horizontally``, ``flipped_vertically``).
        """

        def turned(mark: PdfAnnotation) -> MarkStyleChange:
            """The two fields that hold the new orientation."""
            target = change(Orientation.of(mark.rotation_deg, mark.mirrored))
            return {"rotation_deg": target.rotation_deg, "mirrored": target.mirrored}

        return self._change_marks_immediate(
            exam=exam, annotation_ids=annotation_ids, change=turned, description=f"Ausgerichtet: {counted_marks(len(annotation_ids))}"
        )

    def recolor_annotations_immediate(self, *, exam: ExamProject, annotation_ids: Sequence[str], color_hex: str) -> ExamProject | None:
        """Give these marks - and their sync groups - the colour ``color_hex``."""
        return self._change_marks_immediate(
            exam=exam, annotation_ids=annotation_ids, change=lambda _mark: {"color_hex": color_hex},
            description=f"Farbe geändert: {counted_marks(len(annotation_ids))}",
        )

    def paper_texts_immediate(self, *, exam: ExamProject, annotation_ids: Sequence[str], text_paper: bool) -> ExamProject | None:
        """Lay these texts - and their sync groups - on a light background, or take it away."""
        return self._change_marks_immediate(
            exam=exam, annotation_ids=annotation_ids, change=lambda _mark: {"text_paper": text_paper},
            description=f"Heller Hintergrund {'an' if text_paper else 'aus'}: {counted_marks(len(annotation_ids))}",
        )

    def set_annotation_text_immediate(
        self, *, exam: ExamProject, annotation_id: str, text: str, shift: tuple[float, float], box: tuple[float, float, float, float]
    ) -> ExamProject | None:
        """Change the wording of a text - and of every sync-group member that said the same - in one undo step.

        Args:
            exam: The open exam.
            annotation_id: The text that was edited.
            text: The new wording (not empty; an emptied text is deleted by the caller).
            shift: How far the anchor moves so that the letters stay in place (PDF
                points); the copies move by the same way from where they are.
            box: The region's crop; no anchor leaves it (`clamp_into_box`).
        """
        annotation = self._find_annotation(exam, annotation_id)
        if annotation is None:
            return None

        before_payload = exam.to_dict()
        old_text = annotation.content
        members = [item for item in self._group_or_self(exam, annotation, include_detached=True) if item.content == old_text]
        for item in members:
            item.content = text
            item.x, item.y = clamp_into_box(item.x + shift[0], item.y + shift[1], box)

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description="Text geändert",
            before_payload=before_payload,
        )

    def enable_annotation_sync_immediate(
        self, *, exam: ExamProject, annotation_id: str, other_student_pdfs: list[str]
    ) -> ExamProject | None:
        """"Durchdruecken": clone an annotation onto the given other students and persist immediately.

        `other_student_pdfs` is the GUI's already-resolved target set (every
        other correction student, per `MainWindow._correction_student_indices`)
        - this method only resolves those filenames against `exam.students`
        and performs the clone/persist, mirroring the "GUI decides the
        concrete selection, controller only persists it" split used by
        `apply_super_symbol_immediate`'s `matched_student_ids`. Uses the
        same `build_annotation_clones` mechanism as the Supersymbol bulk
        apply. One `HistoryAction` covers the base annotation's new
        `sync_group_id` plus every created clone together.
        """
        annotation = self._find_annotation(exam, annotation_id)
        if annotation is None:
            return None
        region = next((item for item in exam.regions if item.region_id == annotation.region_id), None)
        if region is not None and region.student_pdf:
            messagebox.showinfo(
                "Durchdrücken nicht möglich",
                "Dieses Symbol liegt in einem Einzelseiten-Bereich, den nur diese Person hat – Durchdrücken geht nur in Superseiten-Bereichen.",
            )
            return None

        before_payload = exam.to_dict()

        sync_group_id = f"sg-{uuid4().hex[:12]}"
        # Only persons who have the page: a Seitenmarke (Schritt 2) may sit on a page some lack;
        # Superseiten-Bereiche lie on shared pages anyway (`superseiten_page_violations`).
        # Clones first: without any, the mark must stay untouched (no group of one).
        other_students = [
            student for student in exam.students
            if student.pdf_filename in other_student_pdfs and student.has_page(annotation.page_number)
        ]
        clones = build_annotation_clones(annotation, other_students, sync_group_id)
        if not clones:
            return None
        annotation.sync_group_id = sync_group_id
        annotation.position_detached = False
        exam.pdf_annotations.extend(clones)

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=f"Durchgedrückt: {len(clones)} Kopien erzeugt",
            before_payload=before_payload,
        )

    def disable_annotation_sync_immediate(self, *, exam: ExamProject, annotation_id: str) -> ExamProject | None:
        """"Durchdruecken" deaktivieren: delete every other member of the sync group, un-sync the selected one.

        Unlike `detach_annotation_from_sync_immediate` (Meilenstein 1.3,
        which removes only the selected annotation from an otherwise
        still-active group), this turns the sync group off entirely -
        matches the pre-existing "Durchdruecken"-Toggle semantics.
        """
        annotation = self._find_annotation(exam, annotation_id)
        if annotation is None or not annotation.sync_group_id:
            return None

        before_payload = exam.to_dict()
        count_before = len(exam.pdf_annotations)

        sync_group_id = annotation.sync_group_id
        exam.pdf_annotations = [
            item
            for item in exam.pdf_annotations
            if item.sync_group_id != sync_group_id or item.annotation_id == annotation.annotation_id
        ]
        annotation.sync_group_id = ""
        annotation.position_detached = False
        removed = count_before - len(exam.pdf_annotations)

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=f"Durchdrücken deaktiviert ({removed} Kopien entfernt)",
            before_payload=before_payload,
        )

    def detach_annotation_from_sync_immediate(self, *, exam: ExamProject, annotation_id: str) -> ExamProject | None:
        """Remove only the selected annotation from its sync group; every other member stays synced.

        Distinct from `disable_annotation_sync_immediate` ("Durchdruecken
        deaktivieren"), which dissolves the *whole* group and deletes every
        other member: this (Meilenstein 1.3 "nur dieses Symbol entkoppeln")
        only clears the selected annotation's own `sync_group_id` (and any
        position-only detachment flag, now moot) - the remaining members
        keep sharing their `sync_group_id` and keep propagating
        colour/size/rotation/position among themselves exactly as before.
        """
        annotation = self._find_annotation(exam, annotation_id)
        if annotation is None or not annotation.sync_group_id:
            return None

        before_payload = exam.to_dict()
        annotation.sync_group_id = ""
        annotation.position_detached = False

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description="Symbol vom Sync entkoppelt",
            before_payload=before_payload,
        )

    def commit_annotation_gesture_immediate(
        self, *, exam: ExamProject, before_payload: dict[str, object], description: str
    ) -> ExamProject | None:
        """Persist what a finished mouse gesture changed, as one undo step.

        The GUI already changed the marks live while dragging
        (`MainWindowCorrectionGesturesMixin`). Called at most once per
        gesture and only if something changed, never per mouse move.

        Args:
            exam: The open exam with the marks as they are now.
            before_payload: The exam when the gesture *began*. It cannot be
                taken here: ``exam`` already holds the new state, and undo
                would do nothing.
            description: Name of the undo step.

        A gesture changes more than ``x``/``y`` (region, page and task of a
        re-homed group, ``position_detached`` after an Alt-drag, copies made by
        Ctrl-drag), but never anything besides the marks.
        """
        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=description,
            before_payload=before_payload,
        )
