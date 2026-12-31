"""Auto-Justierung without a template: find the Grundseiten among the submissions themselves.

No submission has to be complete. Every page is a possible *seed*: if a page
of another person clearly shows the same print (`tuning.MATCH_SAME_PAGE_SCORE`),
both are the same page of the exam, and what their scans have in common - the
print without the handwriting - becomes the Grundseite. So a page only half of
the class still has is found as reliably as one everybody has.

Written extra sheets never become a Grundseite: nobody else has the same
writing. What two sheets of squared paper share is the empty grid, which is
refused as well. GRENZE: a page only one person has cannot be told from an
extra sheet and stays "keine Grundseite"; a template PDF solves that.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Mapping, Sequence

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_content import is_blank, is_empty_grid
from korrektor.infrastructure.imaging.page_raster import fit_to_shape
from korrektor.infrastructure.imaging.scan_pages import (
    Reference,
    ScannedPage,
    common_part,
    empty_grid,
    match_page,
    oriented_raster,
    quarter_candidates,
    resemblance,
    shift_to,
)


def discover_references(pages: Mapping[str, Sequence[ScannedPage]]) -> Generator[float, None, list[Reference]]:
    """Find the Grundseiten of ``pages`` (per person); yields after about one page of work the share done (0..1).

    The share counts settled pages; while a seed is compared, it moves on towards one page of every scan.

    The pages are tried as seeds one after the other, those of the person with
    the most pages first, old scans before new ones. A found Grundseite settles the page of each scan
    that shows it best, so the later seeds have fewer pages to compare. Only
    one per scan: if an exam has two nearly equal pages (the same header over
    writing lines), the second one stays and founds its own Grundseite. After a Nachscan
    a person has two scans (`ScannedPage.scan`) and possibly the same page in both; without
    that distinction the second copies would found Grundseiten of their own. With a single
    person there is nobody to compare with: all pages of a scan become Grundseiten.
    """
    scans: dict[tuple[str, bool], list[ScannedPage]] = {}
    for page in (page for scanned in pages.values() for page in scanned if not page.blank):
        scans.setdefault(page.scan, []).append(page)
    unsettled = [page for scan in sorted(scans.values(), key=lambda scan: (scan[0].new, -len(scan))) for page in scan]
    if not unsettled:
        return []
    count = len(unsettled)
    alone = len({pdf for pdf, _new in scans}) == 1
    landscape = sum(page.landscape for page in unsettled) * 2 > count
    shape = oriented_raster(unsettled[0], quarter_candidates(unsettled[0], landscape)[0]).shape
    references: list[Reference] = []
    while unsettled:
        seed = unsettled.pop(0)
        settled_pages, awaited = count - len(unsettled), min(len(scans), len(unsettled))

        def share(part: float) -> float:
            """Share done when ``part`` (0..1) of the work for this seed is."""
            return (settled_pages + part * awaited) / count

        yield share(0.0)
        if empty_grid(seed):
            continue
        seed.quarter = quarter_candidates(seed, landscape)[0]
        own = Reference(fit_to_shape(oriented_raster(seed, seed.quarter), shape), landscape)
        found = own if alone else (yield from _shared_print(seed, own, unsettled, share))
        if found is None:
            continue
        references.append(found)
        settled: dict[tuple[str, bool], ScannedPage] = {}
        for index, page in enumerate(unsettled, start=1):
            if page.scan != seed.scan:
                match_page(page, references)
                page.drop_views(keep_chosen=False)
                rival = settled.get(page.scan)
                needed = tuning.MATCH_SAME_PAGE_SCORE if rival is None else rival.latest_score()
                if page.latest_score() >= needed:
                    settled[page.scan] = page
            yield share(0.5 + 0.5 * index / len(unsettled))
        unsettled = [page for page in unsettled if settled.get(page.scan) is not page]
    return references


def _shared_print(
    seed: ScannedPage, own: Reference, others: Sequence[ScannedPage], share: Callable[[float], float]
) -> Generator[float, None, Reference | None]:
    """The print ``seed`` (as ``own``) shares with the same page of other persons, or ``None`` if nobody else has it.

    A second scan of the seed's own person proves nothing: it has the same handwriting.

    The most similar scans (at most `tuning.COMMON_PART_PAGES`) are laid on
    top of each other. If only a white or empty squared sheet is left, the pages had
    nothing but their paper in common.
    """
    same: list[tuple[float, ScannedPage]] = []
    for index, page in enumerate(others, start=1):
        if page.pdf != seed.pdf:
            score, page.quarter = resemblance(page, own)
            page.drop_views(keep_chosen=False)
            if score >= tuning.MATCH_SAME_PAGE_SCORE:
                same.append((score, page))
        yield share(0.5 * index / len(others))
    if not same:
        return None
    best = sorted(same, key=lambda item: -item[0])[: tuning.COMMON_PART_PAGES - 1]
    sample, offsets = [seed], [(0.0, 0.0)]
    for _, page in best:
        sample.append(page)
        offsets.append(shift_to(own.raster, page))
        yield share(0.5)
    print_only = common_part(sample, offsets, own.raster.shape)
    for page in sample:
        page.drop_views(keep_chosen=False)
    return None if is_blank(print_only) or is_empty_grid(print_only) else Reference(print_only, own.landscape)
