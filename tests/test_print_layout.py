"""`print_layout`: the measured layout of a printed exam, parsed strictly and stored beside the catalog (synthetic data)."""

from __future__ import annotations

import pytest

from korrektor.core.domain.model_regions import RegionBox
from korrektor.core.domain.print_layout import (
    STATUS_MISSING,
    STATUS_OK,
    TEMPLATE_DIR_NAME,
    VARIANT_SOLUTION,
    VARIANT_TASK,
    LayoutError,
    LayoutRegion,
    layout_from_dict,
    stored_layout,
    template_name,
)


def _raw(**changes):
    raw = {
        "status": "ok",
        "message": "",
        "pages": [{"width": 595.3, "height": 841.9}, {"width": 595.3, "height": 841.9}],
        "regions": [{"code": "1A", "page": 1, "box": [56.7, 120.0, 538.6, 400.5]}, {"code": "2", "page": 2, "box": [56.7, 70.0, 538.6, 300.0]}],
        "answer_fields": [{"kind": "mc", "code": "2", "page": 2, "box": [60, 80, 70, 90]}],
    }
    raw.update(changes)
    return raw


def test_an_ok_layout_keeps_pages_regions_answer_fields_and_the_template_name():
    layout = layout_from_dict(_raw(), template=".korrektor_vorlage/abc/vorlage.pdf")
    assert layout.is_usable and layout.pages == ((595.3, 841.9), (595.3, 841.9))
    assert layout.regions[0] == LayoutRegion("1A", 1, RegionBox(56.7, 120.0, 538.6, 400.5))
    assert layout.answer_fields[0]["kind"] == "mc"
    again = stored_layout(layout.to_dict())
    assert again == layout  # stored and read back: the same layout


def test_without_status_ok_no_geometry_survives():
    layout = layout_from_dict(_raw(status="outdated", message="Bitte neu exportieren."), template="x.pdf")
    assert (layout.status, layout.message, layout.regions, layout.pages, layout.template) == ("outdated", "Bitte neu exportieren.", (), (), None)
    assert not layout.is_usable
    assert not layout_from_dict(_raw(), template=None).is_usable  # ok, but nothing to align onto


@pytest.mark.parametrize(
    "raw",
    [
        None,
        _raw(status="fresh"),
        _raw(regions=[{"code": "1", "page": 3, "box": [0, 0, 10, 10]}]),  # page does not exist
        _raw(regions=[{"code": "1", "page": 1, "box": [10, 10, 10, 20]}]),  # no area
        _raw(pages=[{"width": "breit"}]),
    ],
)
def test_unusable_data_is_a_layout_error(raw):
    with pytest.raises(LayoutError):
        layout_from_dict(raw, template=None)


def test_a_damaged_stored_layout_is_dropped_not_fatal(caplog):
    assert stored_layout(None) is None
    assert stored_layout({"status": "fresh"}) is None
    assert "unbrauchbar" in caplog.text
    assert stored_layout({"status": STATUS_MISSING, "message": "Kein PDF."}).message == "Kein PDF."


def test_the_copy_is_named_by_its_content_and_its_version():
    digest = "0123456789abcdef" + "f" * 48
    assert template_name(digest, VARIANT_TASK) == f"{TEMPLATE_DIR_NAME}/0123456789abcdef/vorlage.pdf"
    assert template_name(digest, VARIANT_SOLUTION).endswith("/0123456789abcdef/loesung.pdf")
    assert STATUS_OK == "ok"


def test_regions_of_a_code_come_in_print_order_and_an_unknown_code_has_none():
    from korrektor.core.domain.print_layout import PrintLayout

    first, other, second = (
        LayoutRegion("1B", 1, RegionBox(0, 700, 10, 842)),
        LayoutRegion("1A", 1, RegionBox(0, 0, 10, 10)),
        LayoutRegion("1B", 2, RegionBox(0, 0, 10, 100)),
    )
    layout = PrintLayout(STATUS_OK, pages=((595.0, 842.0),) * 2, regions=(first, other, second))
    assert layout.regions_of("1B") == (first, second)
    assert layout.regions_of("2") == ()
