from __future__ import annotations

from uuid import uuid4

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.core.domain.annotation_move import clamp_into_box
from korrektor.core.domain.annotation_sync import build_annotation_clones, sync_group_members
from korrektor.core.domain.mark_transform import clamp_mark_size
from korrektor.core.domain.models import ExamProject, PdfAnnotation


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
        self,
        *,
        exam: ExamProject,
        description: str,
        before_payload: dict[str, object],
        rollback,
    ) -> ExamProject | None:
        """Persist an already-applied in-memory annotation mutation, or roll it back on failure.

        Shared tail for every method in this mixin: the caller performs its
        specific mutation on `exam` in memory first (append/remove an
        annotation, or set an attribute on one or more sync-group members),
        then calls this. On success, exactly one `_record_exam_payload_action`
        covers the whole mutation as a single undo/redo step, however many
        `PdfAnnotation`s it touched. On failure (`save_exam`/`load_exam`
        raises), `rollback()` undoes the in-memory mutation, no
        `HistoryAction` is pushed, and a clear error is shown - mirrors the
        rollback contract `rename_students_immediate`
        (`ui_intent_controller_naming.py`) already established for its
        (riskier, filesystem-touching) mutation, applied here so a failed
        save never leaves a half-applied, unpersisted change on screen.
        """
        try:
            exam_file = self._deps.exam_repository.save_exam(exam)
            updated = self._deps.exam_repository.load_exam(exam_file)
        except Exception as exc:
            rollback()
            messagebox.showerror("Speichern fehlgeschlagen", f"Markierung konnte nicht gespeichert werden: {exc}")
            return None

        self._record_exam_payload_action(
            description=description,
            exam_id=updated.exam_id,
            before_payload=before_payload,
            after_payload=updated.to_dict(),
        )
        self.refresh_exam_overview()
        return updated

    def place_annotation_immediate(self, *, exam: ExamProject, annotation: PdfAnnotation) -> ExamProject | None:
        """Add one freshly placed or pasted annotation and persist it immediately.

        `annotation` is already fully built by the caller (the GUI knows
        the concrete construction rules - current marker tool/colour/font
        for a fresh placement, or the clipboard contents for a paste); this
        method only owns the persistence/undo side, like every other
        `<verb>_immediate` controller method.
        """
        before_payload = exam.to_dict()
        exam.pdf_annotations.append(annotation)

        def _rollback() -> None:
            exam.pdf_annotations[:] = [
                item for item in exam.pdf_annotations if item.annotation_id != annotation.annotation_id
            ]

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description="Markierung gesetzt",
            before_payload=before_payload,
            rollback=_rollback,
        )

    def delete_annotation_immediate(self, *, exam: ExamProject, annotation_id: str) -> ExamProject | None:
        """Delete one annotation - or its whole sync group at once if it has one - and persist immediately.

        Deleting a synced annotation removes every member of its
        `sync_group_id` together (same semantics as the pre-existing
        `MainWindow._delete_annotation_or_group`, this is now the single
        source of truth for that behaviour): a synced marker has no
        meaningful standalone remainder once one copy is gone.
        """
        annotation = self._find_annotation(exam, annotation_id)
        if annotation is None:
            return None
        if annotation.sync_group_id:
            return self._remove_annotations_immediate(
                exam=exam, remove=lambda item: item.sync_group_id == annotation.sync_group_id, description="Sync-Gruppe gelöscht"
            )
        return self._remove_annotations_immediate(
            exam=exam, remove=lambda item: item.annotation_id == annotation_id, description="Markierung gelöscht"
        )

    def delete_annotations_immediate(self, *, exam: ExamProject, annotation_ids) -> ExamProject | None:
        """Delete exactly the annotations ``annotation_ids`` in one undo step; ``None`` if none of them exists.

        Unlike `delete_annotation_immediate` a sync group is *not* expanded: this
        cleans up stray copies (e.g. marks outside their region after "Alle PDFs
        überschreiben"), while the group's other members stay where they belong.
        """
        ids = set(annotation_ids)
        count = sum(1 for item in exam.pdf_annotations if item.annotation_id in ids)
        if count == 0:
            return None
        return self._remove_annotations_immediate(
            exam=exam,
            remove=lambda item: item.annotation_id in ids,
            description="1 Markierung gelöscht" if count == 1 else f"{count} Markierungen gelöscht",
        )

    def _remove_annotations_immediate(self, *, exam: ExamProject, remove, description: str) -> ExamProject | None:
        """Drop every annotation with ``remove(item)`` and persist it as one undo step (shared delete path)."""
        before_payload = exam.to_dict()
        previous_annotations = list(exam.pdf_annotations)
        exam.pdf_annotations = [item for item in exam.pdf_annotations if not remove(item)]

        def _rollback() -> None:
            exam.pdf_annotations = previous_annotations

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=description,
            before_payload=before_payload,
            rollback=_rollback,
        )

    def resize_annotation_immediate(self, *, exam: ExamProject, annotation_id: str, delta: float) -> ExamProject | None:
        """Change the font size of an annotation - and every sync-group member - by `delta` points."""
        annotation = self._find_annotation(exam, annotation_id)
        if annotation is None:
            return None

        before_payload = exam.to_dict()
        members = self._group_or_self(exam, annotation, include_detached=True)
        next_size = clamp_mark_size(annotation.font_size + delta)
        previous_sizes = [(item, item.font_size) for item in members]
        for item in members:
            item.font_size = next_size

        def _rollback() -> None:
            for item, old_size in previous_sizes:
                item.font_size = old_size

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=f"Markierungsgröße: {next_size:.0f}pt",
            before_payload=before_payload,
            rollback=_rollback,
        )

    def set_annotation_orientation_immediate(
        self, *, exam: ExamProject, annotation_id: str, rotation_deg: float, mirrored: bool
    ) -> ExamProject | None:
        """Set rotation and mirror flag of an annotation - and every sync-group member - in one undo step.

        The one write path for both rotating and mirroring: the GUI computes the
        target with `korrektor.core.domain.mark_transform` (``rotated``,
        ``flipped_horizontally``, ``flipped_vertically``) and this method only
        persists it - the usual "GUI decides the concrete value, controller only
        persists it" split. The whole group (detached members included, like every
        style attribute) gets the same orientation; one snapshot pair surrounds the
        loop, so a single undo restores every member.
        """
        annotation = self._find_annotation(exam, annotation_id)
        if annotation is None:
            return None

        before_payload = exam.to_dict()
        members = self._group_or_self(exam, annotation, include_detached=True)
        previous = [(item, item.rotation_deg, item.mirrored) for item in members]
        for item in members:
            item.rotation_deg = rotation_deg
            item.mirrored = mirrored

        def _rollback() -> None:
            for item, old_rotation, old_mirrored in previous:
                item.rotation_deg = old_rotation
                item.mirrored = old_mirrored

        mirror_text = ", gespiegelt" if mirrored else ""
        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=f"Markierung ausgerichtet: {rotation_deg:.0f}°{mirror_text}",
            before_payload=before_payload,
            rollback=_rollback,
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
        previous = [(item, item.x, item.y) for item in members]
        for item in members:
            item.content = text
            item.x, item.y = clamp_into_box(item.x + shift[0], item.y + shift[1], box)

        def _rollback() -> None:
            for item, old_x, old_y in previous:
                item.content, item.x, item.y = old_text, old_x, old_y

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description="Text geändert",
            before_payload=before_payload,
            rollback=_rollback,
        )

    def recolor_annotation_immediate(self, *, exam: ExamProject, annotation_id: str, color_hex: str) -> ExamProject | None:
        """Change the colour of an annotation - and every sync-group member - to `color_hex`."""
        annotation = self._find_annotation(exam, annotation_id)
        if annotation is None:
            return None

        before_payload = exam.to_dict()
        members = self._group_or_self(exam, annotation, include_detached=True)
        previous_colors = [(item, item.color_hex) for item in members]
        for item in members:
            item.color_hex = color_hex

        def _rollback() -> None:
            for item, old_color in previous_colors:
                item.color_hex = old_color

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description="Markierungsfarbe aktualisiert",
            before_payload=before_payload,
            rollback=_rollback,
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
        previous_annotations = list(exam.pdf_annotations)
        previous_sync_group_id = annotation.sync_group_id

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

        def _rollback() -> None:
            exam.pdf_annotations = previous_annotations
            annotation.sync_group_id = previous_sync_group_id
            annotation.position_detached = False

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=f"Durchgedrückt: {len(clones)} Kopien erzeugt",
            before_payload=before_payload,
            rollback=_rollback,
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
        previous_annotations = list(exam.pdf_annotations)
        previous_sync_group_id = annotation.sync_group_id
        previous_position_detached = annotation.position_detached

        sync_group_id = annotation.sync_group_id
        exam.pdf_annotations = [
            item
            for item in exam.pdf_annotations
            if item.sync_group_id != sync_group_id or item.annotation_id == annotation.annotation_id
        ]
        annotation.sync_group_id = ""
        annotation.position_detached = False
        removed = len(previous_annotations) - len(exam.pdf_annotations)

        def _rollback() -> None:
            exam.pdf_annotations = previous_annotations
            annotation.sync_group_id = previous_sync_group_id
            annotation.position_detached = previous_position_detached

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=f"Durchdrücken deaktiviert ({removed} Kopien entfernt)",
            before_payload=before_payload,
            rollback=_rollback,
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
        previous_sync_group_id = annotation.sync_group_id
        previous_position_detached = annotation.position_detached
        annotation.sync_group_id = ""
        annotation.position_detached = False

        def _rollback() -> None:
            annotation.sync_group_id = previous_sync_group_id
            annotation.position_detached = previous_position_detached

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description="Symbol vom Sync entkoppelt",
            before_payload=before_payload,
            rollback=_rollback,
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
        re-homed group, ``position_detached`` after an Alt-drag). If saving
        fails, the complete mark list of ``before_payload`` is restored
        therefore - nothing else changes during a gesture.
        """
        before_annotations = ExamProject.from_dict(before_payload).pdf_annotations

        def _rollback() -> None:
            exam.pdf_annotations = before_annotations

        return self._save_annotation_mutation_immediate(
            exam=exam,
            description=description,
            before_payload=before_payload,
            rollback=_rollback,
        )
