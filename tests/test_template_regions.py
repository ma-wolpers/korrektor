"""Superseiten regions from the printed exam's layout (pure planning, synthetic catalog 1A, 1B, 2)."""

from __future__ import annotations

from catalog_fixtures import catalog_data

from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.model_regions import RegionAssignment, RegionBox
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.print_layout import STATUS_OK, LayoutRegion, PrintLayout
from korrektor.core.domain.template_regions import PlannedRegion, template_regions

_LAYOUT = PrintLayout(
    STATUS_OK,
    pages=((595.0, 842.0),) * 3,
    regions=(
        LayoutRegion("1a", 1, RegionBox(40.0, 100.0, 555.0, 400.0)),
        LayoutRegion("1B", 1, RegionBox(40.0, 400.0, 555.0, 800.0)),
        LayoutRegion("1B", 2, RegionBox(40.0, 60.0, 555.0, 300.0)),  # across the page break
        LayoutRegion("9", 2, RegionBox(40.0, 300.0, 555.0, 500.0)),  # not in the catalog
        LayoutRegion("2", 3, RegionBox(40.0, 60.0, 555.0, 700.0)),
    ),
    template="vorlage.pdf",
)


def _exam(*regions: RegionAssignment) -> ExamProject:
    return ExamProject(
        exam_id="e", exam_name="Probe", folder_path="x", created_at="t", updated_at="t", standard_page_count=3,
        regions=list(regions), catalog_link=CatalogLink("probe.kbw", "t", catalog_data(), _LAYOUT),
    )


def _region(region_id: str, page: int, *codes: str, student_pdf: str = "") -> RegionAssignment:
    return RegionAssignment(region_id, student_pdf, page, RegionBox(0.0, 0.0, 10.0, 10.0), list(codes))


def test_every_known_layout_region_becomes_a_superseiten_region_on_its_exam_page():
    plan = template_regions(_exam(), _LAYOUT, {1: 1, 2: 2, 3: 3}, replace_all=False)
    assert [(region.page_number, region.code) for region in plan.regions] == [(1, "1A"), (1, "1B"), (2, "1B"), (3, "2")]
    assert plan.regions[0] == PlannedRegion(1, RegionBox(40.0, 100.0, 555.0, 400.0), "1A")
    assert plan.unknown_codes == ("9",) and plan.unplaced_pages == () and plan.needs_a_look


def test_a_template_page_without_exam_page_is_reported_not_guessed():
    plan = template_regions(_exam(), _LAYOUT, {1: 1, 3: 2}, replace_all=False)
    assert [(region.page_number, region.code) for region in plan.regions] == [(1, "1A"), (1, "1B"), (2, "2")]
    assert plan.unplaced_pages == (2,)


def test_adding_the_missing_keeps_what_is_there_and_replacing_keeps_the_region_ids():
    exam = _exam(_region("own-1a", 1, "1A"), _region("both", 3, "2", "1A"), _region("single", 1, "1A", student_pdf="a.pdf"))
    missing = template_regions(exam, _LAYOUT, {1: 1, 2: 2, 3: 3}, replace_all=False)
    assert [(region.code, region.region_id) for region in missing.regions] == [("1B", None), ("1B", None), ("2", None)]
    assert missing.kept == 1 and missing.obsolete == ()

    replaced = template_regions(exam, _LAYOUT, {1: 1, 2: 2, 3: 3}, replace_all=True)
    assert replaced.regions[0] == PlannedRegion(1, RegionBox(40.0, 100.0, 555.0, 400.0), "1A", "own-1a")
    assert replaced.obsolete == ("both",)  # Einzelseiten regions ("single") are never touched
