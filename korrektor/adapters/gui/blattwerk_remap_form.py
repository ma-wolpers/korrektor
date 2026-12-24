"""Mapping dialog of the Blattwerk addon: which new expectation is a ticked old one (or none)?

One `formdialog.askform` for all questions of a re-read catalog
(`blattwerk_sync.CatalogChanges.questions`): a section per code, a row per
ticked old expectation, a read-only list "new / replaced" + the code's free
new expectations (display number from `expectation_horizon.numbered`),
preselected with the suggestion. A new expectation chosen twice within one
code is refused inline. The answers go to `blattwerk_sync.with_answers`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from korrektor.adapters.gui import blattwerk_texts as texts
from korrektor.adapters.gui.dialog_services import formdialog
from korrektor.core.domain.blattwerk_catalog import BlattwerkCatalog
from korrektor.core.domain.expectation_horizon import numbered
from korrektor.core.domain.expectation_remap import RemapQuestion
from bw_gui.dialogs import ChoiceOption, FormField, FormSection

_DROP = "drop"


def _key(question: RemapQuestion) -> str:
    return f"{question.code}|{question.old.index}"


def remap_sections(questions: Sequence[RemapQuestion], catalog: BlattwerkCatalog) -> list[FormSection]:
    """The form: one section per code (in question order), one choice field per question.

    ``catalog`` is the new catalog; it gives the display numbers of the candidates.
    """
    sections: dict[str, list[FormField]] = {}
    for question in questions:
        entry = catalog.task(question.code)
        number_of = {item.index: number for number, item in numbered(entry.expectations).items()} if entry is not None else {}
        options = [ChoiceOption(_DROP, texts.REMAP_DROP)] + [
            ChoiceOption(str(item.index), texts.expectation_choice_label(number_of.get(item.index, "–"), item))
            for item in question.candidates
        ]
        initial = str(question.suggestion) if question.suggestion is not None else _DROP
        sections.setdefault(question.code, []).append(
            FormField(_key(question), texts.remap_label(question.old.plain, question.ticked_by), initial, choices=options)
        )
    return [FormSection(f"Aufgabe {code}", fields) for code, fields in sections.items()]


def twice_problem(values: Mapping[str, str]) -> tuple[str, str] | None:
    """``(field key, message)`` for the first new expectation chosen twice within one code, else ``None``."""
    seen: set[tuple[str, str]] = set()
    for key, value in values.items():
        if value == _DROP:
            continue
        target = (key.split("|", 1)[0], value)
        if target in seen:
            return key, texts.REMAP_TWICE
        seen.add(target)
    return None


def ask_remap(title: str, questions: Sequence[RemapQuestion], catalog: BlattwerkCatalog) -> dict[tuple[str, int], int | None] | None:
    """Ask all ``questions`` in one form; ``{(code, old index): new index or None}``, or ``None`` if cancelled."""
    values = formdialog.askform(title, remap_sections(questions, catalog), intro=texts.REMAP_INTRO, validate=twice_problem)
    if values is None:
        return None
    return {
        (question.code, question.old.index): None if values[_key(question)] == _DROP else int(values[_key(question)])
        for question in questions
    }
