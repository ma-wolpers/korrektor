"""Public, Tk-free entry point of Korrektor for other programs (Schulpilot).

Schulpilot (the hub that shows several apps in one window) imports exactly two
things from Korrektor: this package (domain data, no Tk) and ``korrektor.gui_module``
(the GUI entry for bw-gui's ``ModuleHost``, ``docs/MODULE_HOST_CONTRACT.md`` there).
Everything else in ``korrektor`` is internal and may change without notice.

Rules, enforced by ``tests/test_public_api.py``:

* importing ``korrektor.api`` never loads ``tkinter``;
* nothing in Korrektor imports ``schulpilot``: the hub depends on the apps,
  never the other way round, so Korrektor keeps running on its own;
* a name is added here only when a Schulpilot bridge needs it (Stufe 2: the
  grading catalog), each with a docstring stating its contract.

Names (Schulpilot Stufe 2, bridge Blattwerk → Korrektor):

* the port the bridge implements, `CatalogSource` with `CatalogSourceError` and its
  reading `CatalogRead` (contract in ``korrektor/core/ports/catalog_source.py``), handed to
  ``korrektor.gui_module.build_window(..., catalog_source=...)``;
* the layout format of a reading (``korrektor/core/domain/print_layout.py``): the
  version keys ``VARIANT_TASK``/``VARIANT_SOLUTION``, the statuses ``STATUS_OK``,
  ``STATUS_MISSING``, ``STATUS_OUTDATED``, and `layout_from_dict` as the one parser
  (`LayoutError`);
* the catalog it delivers: ``CATALOG_SCHEMA``/``CATALOG_VERSION`` and the field list in
  ``korrektor/core/domain/grading_catalog.py``; `catalog_from_dict` is the one parser
  (the bridge's contract tests check their output with it, `CatalogError`);
* the values of editing expectations (``korrektor/core/domain/catalog_edit.py``):
  `EditView`, `KindChoice`, `RawExpectation`, `TargetEdit`, `EditItem`, `EditedKbw`,
  `EditRefused`.
"""

from __future__ import annotations

from korrektor.app_info import APP_INFO, AppInfo
from korrektor.core.domain.catalog_edit import EditedKbw, EditItem, EditRefused, EditView, KindChoice, RawExpectation, TargetEdit
from korrektor.core.domain.grading_catalog import CATALOG_SCHEMA, CATALOG_VERSION, CatalogError, catalog_from_dict
from korrektor.core.domain.print_layout import (
    STATUS_MISSING,
    STATUS_OK,
    STATUS_OUTDATED,
    VARIANT_SOLUTION,
    VARIANT_TASK,
    LayoutError,
    layout_from_dict,
)
from korrektor.core.ports.catalog_source import CatalogRead, CatalogSource, CatalogSourceError

__all__ = [
    "APP_INFO",
    "AppInfo",
    "CATALOG_SCHEMA",
    "CATALOG_VERSION",
    "CatalogError",
    "CatalogRead",
    "CatalogSource",
    "CatalogSourceError",
    "EditItem",
    "EditRefused",
    "EditView",
    "EditedKbw",
    "KindChoice",
    "LayoutError",
    "RawExpectation",
    "STATUS_MISSING",
    "STATUS_OK",
    "STATUS_OUTDATED",
    "TargetEdit",
    "VARIANT_SOLUTION",
    "VARIANT_TASK",
    "catalog_from_dict",
    "layout_from_dict",
]
