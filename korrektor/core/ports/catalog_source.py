"""Port for the source of a grading catalog: read it, edit its expectations, back up its file.

Today the only source is a Blattwerk exam (`.kbw`), reached through Schulpilot's bridge
``schulpilot/bridges/blattwerk_korrektor`` (user decisions 2026-12-24 and 2026-12-29:
linking and editing a Blattwerk exam only inside Schulpilot). The Korrektor started on
its own has no source (``None`` in the wiring): the field "Blattwerk-Klausur", "Aus
Blattwerk neu einlesen" and "Bearbeiten…" of the expectations are hidden, catalogs
already stored in an exam keep working.

Contract (binding for every implementation; the bridge has the contract tests):

* **Synchronous and quick.** Every method answers before it returns; nothing runs in
  the background and no window is opened. The Korrektor calls them from its event
  handlers.
* **One error type.** Every failure of the source (not found, unreadable, too old, an
  unexpected exception inside it) is raised as `CatalogSourceError` with a German
  message the window shows as is. Only `edit_expectations` raises `EditRefused` as well,
  for a refusal with a reason. Blocking errors *of the exam* are no failure: they are
  ``errors`` in the catalog data, judged by `grading_catalog.catalog_from_dict`.
* **Data in the Korrektor's own format.** Catalogs are ``korrektor.grading-catalog``
  dicts (`grading_catalog`), edits the values of `catalog_edit`. Translating from the
  source's own format is the implementation's job, never the Korrektor's.
* **The exam file stays as it is.** Reading and editing never write it: editing
  returns the new text and the Korrektor writes it itself, so saving, undo and redo stay
  one step on its side (`infrastructure/blattwerk/kbw_file`). `backup` is the only
  write, and only into the source's own backup place.
* **No process-wide state.** An implementation never changes bw-gui's app context (one
  per process, it belongs to the module shown, bw-gui ``MODULE_HOST_CONTRACT.md``
  invariant 4).

``path`` is always the exam file as stored in the link (`CatalogLink.source`).

GRENZE(katalog-quelle): the port has no display name and no file types, because the
Korrektor's texts name the only kind of source ("Blattwerk-Klausur (.kbw)"); a second
kind would add both here.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from korrektor.core.domain.catalog_edit import EditedKbw, EditView, TargetEdit


class CatalogSourceError(RuntimeError):
    """The source could not answer; German message (see the module contract)."""


class CatalogSource(Protocol):
    """Where the grading catalog of an exam comes from (see the module contract)."""

    def read_catalog(self, path: str) -> dict[str, Any]:
        """The catalog of the exam file at ``path`` as raw ``korrektor.grading-catalog`` data.

        Raises:
            CatalogSourceError: The source could not read it.
        """
        ...

    def read_expectations(self, path: str) -> EditView:
        """The editing view of the exam file at ``path`` as it is now.

        Raises:
            CatalogSourceError: The source could not read it, or cannot edit at all.
        """
        ...

    def edit_expectations(self, path: str, view: EditView, edits: Sequence[TargetEdit]) -> EditedKbw:
        """The new text of the exam file for ``edits`` of the version ``view`` was read from; the file stays unchanged.

        Raises:
            EditRefused: The source named a reason (an invalid entry, the file changed since ``view``).
            CatalogSourceError: The source could not answer.
        """
        ...

    def backup(self, path: str) -> str | None:
        """Let the source back up the exam file if its setting asks for it; the copy's path, ``None`` = setting off.

        Called right before the Korrektor replaces the file.

        Raises:
            CatalogSourceError: The copy failed.
        """
        ...
