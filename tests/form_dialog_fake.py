"""Test double for bw-gui's ``FormDialogService.askform`` (records calls, answers from a queue)."""

from __future__ import annotations


class FakeForm:
    """Replaces ``askform``; each queued answer is a list of per-section overrides, or ``None`` (cancel).

    An override dict maps a field's key *suffix* (the part after the last
    ``"."``, e.g. ``"name"`` for ``"1.name"``) to the typed text; fields not
    mentioned keep their prefill, like a user who only presses OK.

    Attributes:
        answers: Queue of answers, consumed one per call.
        calls: ``(title, sections)`` of every call, in order.
    """

    def __init__(self) -> None:
        self.answers: list[list[dict[str, str]] | None] = []
        self.calls: list[tuple[str, list]] = []

    def __call__(self, title, sections, **kwargs):
        """Answer one ``askform`` call from the queue."""
        sections = list(sections)
        self.calls.append((title, sections))
        answer = self.answers.pop(0)
        if answer is None:
            return None
        values = {}
        for index, section in enumerate(sections):
            overrides = answer[index] if index < len(answer) else {}
            for field in section.fields:
                values[field.key] = overrides.get(field.key.rsplit(".", 1)[-1], field.initial)
        return values
