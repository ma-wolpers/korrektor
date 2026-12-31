"""Auto-Justierung on incomplete scans: random halves of an exam, with and without template, extra sheets, twin pages."""

from __future__ import annotations

import random
from pathlib import Path

import fitz
import pytest

from korrektor.adapters.gui.main_window_scan_workshop_auto import scan_auto_summary
from korrektor.core.domain.scan_page_order import NOTE_UNMATCHED, MissingPage
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoResult, ScanSource, run_auto_adjust
from tests.scan_fixtures import blank_image, grid_image, image_pdf, render_gray, scan_image, scribble, template_pdf

_PAGES = 6


def _run(paths: dict[str, Path], template: Path | None = None) -> AutoResult:
    generator = run_auto_adjust([ScanSource(*item) for item in paths.items()], template=template)
    last = 0
    try:
        while True:
            progress = next(generator)
            assert last <= progress.done <= progress.total  # never runs backwards
            last = progress.done
    except StopIteration as stop:
        return stop.value


def _scan(document: fitz.Document, page: int, seed: int, *, upside_down: bool = False):
    """One scanned page with its own handwriting, tilt and shift."""
    rng = random.Random(seed)
    shift = (rng.uniform(-3, 3), rng.uniform(-3, 3))
    return scan_image(scribble(render_gray(document, page), seed=seed), tilt_deg=rng.uniform(-1.2, 1.2), shift_mm=shift, upside_down=upside_down)


def _write(folder: Path, document: fitz.Document, scans: dict[str, list[int | str]], *, turned: set[tuple[str, int]] = frozenset()) -> dict[str, Path]:
    """Write one PDF per person; entries are template pages, "gridw" (a written extra sheet) or "blank"."""
    paths = {}
    for person, (pdf, kinds) in enumerate(scans.items()):
        images = []
        for index, kind in enumerate(kinds):
            if kind == "gridw":
                images.append(grid_image(written=True, seed=900 + person))
            elif kind == "blank":
                images.append(blank_image())
            else:
                images.append(_scan(document, kind, person * 50 + index, upside_down=(pdf, kind) in turned))
        paths[pdf] = image_pdf(folder / pdf, images)
    return paths


def _places(result: AutoResult, pdf: str, scans: dict[str, list[int | str]]) -> list[int | str | None]:
    """What stands on each place after the correction: template page / kind, ``None`` = gap."""
    return [None if isinstance(page, MissingPage) else scans[pdf][page - 1] for page in result.plans[pdf].order]


@pytest.fixture(scope="module")
def half_scans(tmp_path_factory) -> tuple[Path, dict[str, Path], dict[str, list[int | str]]]:
    """Seven persons with a random half of six pages; nobody is complete, one is out of order, some have a written extra sheet."""
    folder = tmp_path_factory.mktemp("half")
    template = template_pdf(folder / "vorlage.pdf", pages=_PAGES)
    rng = random.Random(4)
    scans: dict[str, list[int | str]] = {}
    for person in range(7):
        pages: list[int | str] = sorted(rng.sample(range(1, _PAGES + 1), 3 + person % 2))
        scans[f"p{person}.pdf"] = pages + (["gridw"] if person % 3 == 0 else [])
    scans["p0.pdf"][:2] = reversed(scans["p0.pdf"][:2])
    with fitz.open(template) as document:
        paths = _write(folder, document, scans, turned={("p0.pdf", scans["p0.pdf"][0]), ("p2.pdf", scans["p2.pdf"][1])})
    return template, paths, scans


@pytest.mark.parametrize("with_template", [True, False], ids=["vorlage", "ohne-vorlage"])
def test_a_random_half_of_every_scan_lands_on_the_right_places(half_scans, with_template):
    template, paths, scans = half_scans
    result = _run(paths, template if with_template else None)
    assert result.slot_count == _PAGES and result.unsure_neighbours == []
    for pdf, kinds in scans.items():
        expected = [page if page in kinds else None for page in range(1, _PAGES + 1)] + [kind for kind in kinds if kind == "gridw"]
        assert _places(result, pdf, scans) == expected, pdf
        assert result.plans[pdf].missing_slots == [page for page in range(1, _PAGES + 1) if page not in kinds]
        assert [result.plans[pdf].notes.get(kinds.index(kind) + 1) for kind in kinds if kind == "gridw"] == [NOTE_UNMATCHED] * kinds.count("gridw")


def test_written_extra_sheets_of_everyone_are_no_grundseite_and_a_page_of_one_person_neither(tmp_path):
    scans = {"a.pdf": [1, 2, 3, "gridw"], "b.pdf": [1, "gridw"], "c.pdf": [2, "gridw"], "d.pdf": [1, 2, "blank"]}
    with fitz.open(template_pdf(tmp_path / "t.pdf", pages=3)) as document:
        paths = _write(tmp_path, document, scans)
    result = _run(paths)
    assert result.slot_count == 2
    assert _places(result, "a.pdf", scans) == [1, 2, 3, "gridw"] and result.plans["a.pdf"].notes == {3: NOTE_UNMATCHED, 4: NOTE_UNMATCHED}
    assert _places(result, "b.pdf", scans) == [1, None, "gridw"] and _places(result, "c.pdf", scans) == [None, 2, "gridw"]


def test_an_order_nobody_proves_is_named_and_a_single_submission_keeps_all_its_pages(tmp_path):
    scans = {"a.pdf": [1], "b.pdf": [1], "c.pdf": [2], "d.pdf": [2]}
    with fitz.open(template_pdf(tmp_path / "t.pdf", pages=3)) as document:
        paths = _write(tmp_path, document, scans)
        alone = _write(tmp_path, document, {"e.pdf": [1, 2, 3]})
    result = _run(paths)
    assert result.slot_count == 2 and result.unsure_neighbours == [(1, 2)]
    summary = scan_auto_summary(result, {pdf: pdf[0].upper() for pdf in scans}, 0)
    assert "Bei 4 Person(en) fehlen Seiten im Scan" in summary and "A: GS 2" in summary and "GS 1 vor GS 2" in summary
    single = _run(alone)
    assert single.slot_count == 3 and single.plans["e.pdf"].order == [1, 2, 3]


def test_two_nearly_equal_pages_stay_two_grundseiten(tmp_path):
    """Same header over the same writing lines twice: every person's second one founds a Grundseite of its own."""
    template = template_pdf(tmp_path / "t.pdf", pages=2)
    with fitz.open(template) as document:
        document.fullcopy_page(1)
        scans = {"a.pdf": [1, 2, 3], "b.pdf": [1, 2, 3], "c.pdf": [1, 2, 3]}
        paths = _write(tmp_path, document, scans)
    result = _run(paths)
    assert result.slot_count == 3 and all(plan.order == [1, 2, 3] for plan in result.plans.values())


def test_white_template_pages_are_not_expected_from_anyone(tmp_path):
    template = template_pdf(tmp_path / "t.pdf", pages=2)
    with fitz.open(template) as document:
        document.new_page(1, width=595, height=842)
        document.save(tmp_path / "duplex.pdf")
        paths = _write(tmp_path, document, {"a.pdf": [1, "blank", 3]})
    result = _run(paths, tmp_path / "duplex.pdf")
    assert result.slot_count == 2 and result.plans["a.pdf"].order == [1, 3, 2] and result.plans["a.pdf"].missing_slots == []


def test_a_grundseite_found_upside_down_is_turned_and_all_its_pages_lie_on_each_other(tmp_path):
    """The first person's page is upside down; the others decide. Turned back, their scan shifts cancel out exactly."""
    template = template_pdf(tmp_path / "t.pdf", pages=2)
    shifts = {"a.pdf": (0.0, 0.0), "b.pdf": (4.0, -3.0), "c.pdf": (-2.0, 5.0)}
    paths = {}
    with fitz.open(template) as document:
        for seed, (pdf, shift) in enumerate(shifts.items()):
            page = scribble(render_gray(document, 2), seed=seed)
            paths[pdf] = image_pdf(tmp_path / pdf, [scan_image(page, shift_mm=shift, upside_down=pdf == "a.pdf")])
    plans = _run(paths).plans
    assert abs(plans["a.pdf"].edits[1].rotation_deg) == pytest.approx(180.0, abs=0.2)
    b, c = plans["b.pdf"].edits[1], plans["c.pdf"].edits[1]
    mm = 72.0 / 25.4
    assert b.rotation_deg == pytest.approx(0.0, abs=0.2)
    assert (b.offset_x_pt - c.offset_x_pt) / mm == pytest.approx(-6.0, abs=0.5)
    assert (b.offset_y_pt - c.offset_y_pt) / mm == pytest.approx(8.0, abs=0.5)
