"""Which marks are selected in the correction view (window memory only, no Tk)."""

from __future__ import annotations

from collections.abc import Container, Iterable


class MarkSelection:
    """The ids of the selected marks, in the order they were selected."""

    def __init__(self) -> None:
        """Nothing selected."""
        self._ids: tuple[str, ...] = ()

    @property
    def ids(self) -> tuple[str, ...]:
        """All selected marks."""
        return self._ids

    @property
    def single(self) -> str | None:
        """The selected mark if it is exactly one, else ``None``."""
        return self._ids[0] if len(self._ids) == 1 else None

    def select(self, *mark_ids: str) -> None:
        """Select these marks and no others."""
        self._ids = tuple(dict.fromkeys(mark_ids))

    def add(self, mark_ids: Iterable[str]) -> None:
        """Select these marks as well."""
        self.select(*self._ids, *mark_ids)

    def toggle(self, mark_id: str) -> None:
        """Select this mark as well, or take it out if it is selected already."""
        if mark_id in self._ids:
            self._ids = tuple(other for other in self._ids if other != mark_id)
        else:
            self.add([mark_id])

    def clear(self) -> None:
        """Select nothing."""
        self._ids = ()

    def retain(self, existing: Container[str]) -> None:
        """Drop marks that are not in ``existing`` (deleted, or on another page or person)."""
        self._ids = tuple(mark_id for mark_id in self._ids if mark_id in existing)
