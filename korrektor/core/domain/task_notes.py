"""What the teacher notes about a whole (sub)task: how the class did, what to do better next time (pure).

One note per task code, not per person. It is private; only with ``for_class`` it also goes onto the
feedback page, where everybody reads the same text.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from stammbuch.names import mask_names


@dataclass(frozen=True, slots=True)
class TaskNote:
    """The note on one task."""

    text: str = ""
    for_class: bool = False


def notes_to_dict(notes: Mapping[str, TaskNote]) -> dict[str, dict[str, Any]]:
    """JSON form by task code; a note without words is left out."""
    return {
        code.strip().upper(): {"text": note.text.strip(), "for_class": note.for_class}
        for code, note in notes.items()
        if code.strip() and note.text.strip()
    }


def notes_from_dict(raw: Any) -> dict[str, TaskNote]:
    """Parse the JSON form; what cannot be a note is left out.

    A code that is no task of the exam any more stays: tasks are not renamed, and if the task
    comes back, its note is there again (the same rule as for the points and old comments).
    """
    if not isinstance(raw, dict):
        return {}
    notes = {
        str(code).strip().upper(): TaskNote(str(item.get("text", "")).strip(), item.get("for_class") is True)
        for code, item in raw.items()
        if isinstance(item, dict)
    }
    return {code: note for code, note in notes.items() if code and note.text}


def texts_for_class(notes: Mapping[str, TaskNote]) -> dict[str, str]:
    """The texts everybody may read, by task code."""
    return {code: note.text for code, note in notes.items() if note.for_class and note.text}


def names_for_class(note: TaskNote, names: Iterable[str]) -> tuple[str, ...]:
    """Words of a text for the class that are names of the exam's persons; empty while the note is private.

    A name can also be an ordinary word, so this is for a warning, not for refusing the text.
    """
    return tuple(dict.fromkeys(mask_names(note.text, names)[1])) if note.for_class else ()
