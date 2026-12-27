"""Measure the recognition on a practice folder.

::

    python -m tools.autozuschnitt.evaluate "<Übungsordner>"            persons for adjusting
    python -m tools.autozuschnitt.evaluate "<Übungsordner>" --final    held-back persons

Thresholds may only be adjusted by the first call. The second one shows how the
program does on people it was never adjusted to.
"""

from __future__ import annotations

import argparse
import pickle
from collections import defaultdict
from collections.abc import Iterable
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image

from korrektor.core.domain.mark_suggestions import marks_of
from korrektor.core.domain.task_spec import parse_task_specs
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.mark_reader import PageReading, read_page, readable
from tools.autozuschnitt.scoring import SuggestedMark, Truth, document_of, load_truth, score_pages, summary

IMAGE_DPI = 200
_PIXELS_PER_POINT = IMAGE_DPI / 72


def load_darkest(path: Path) -> np.ndarray:
    """Exported practice page as the raster Korrektor reads (`page_raster.rasterize_darkest`)."""
    image = Image.open(path).convert("RGB")
    size = (round(image.width * tuning.MARK_DPI / IMAGE_DPI), round(image.height * tuning.MARK_DPI / IMAGE_DPI))
    return np.asarray(image.resize(size, Image.Resampling.BOX)).min(axis=2)


def _read(path: Path) -> PageReading:
    """Worker: read one page."""
    return read_page(load_darkest(path))


def read_pages(folder: Path, names: list[str], processes: int, cache: Path | None = None) -> dict[str, PageReading]:
    """Read all pages; ``cache`` keeps the result while only the order logic is worked on."""
    if cache is not None and cache.exists():
        return pickle.loads(cache.read_bytes())
    with Pool(processes) as pool:
        pages = dict(zip(names, pool.map(_read, [folder / name for name in names], chunksize=1)))
    if cache is not None:
        cache.write_bytes(pickle.dumps(pages))
    return pages


def persons(names: Iterable[str]) -> list[list[str]]:
    """The images grouped by person, each group in page order."""
    groups: dict[int, list[str]] = defaultdict(list)
    for name in sorted(names):
        groups[document_of(name)].append(name)
    return list(groups.values())


def task_codes(truth: Truth) -> list[str]:
    """The exam's tasks, read as if the teacher had typed the list."""
    return [spec.code for spec in parse_task_specs(truth.tasks, require_points=False).items]


def suggest(pages: dict[str, PageReading], truth: Truth) -> dict[str, list[SuggestedMark]]:
    """Run the order logic for every person and return the marks per image in image pixels."""
    result: dict[str, list[SuggestedMark]] = {name: [] for name in pages}
    for names in persons(pages):
        read = [readable(pages[name], number) for number, name in enumerate(names)]
        for place, mark in marks_of(read, task_codes(truth)):
            result[names[place.page]].append(SuggestedMark(place.x * _PIXELS_PER_POINT, place.y * _PIXELS_PER_POINT, mark.code))
    return result


def main() -> None:
    """Command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--final", action="store_true", help="the held-back persons instead of those for adjusting")
    parser.add_argument("--processes", type=int, default=4)
    parser.add_argument("--cache", type=Path, help="keep the read pages here (outside the repository)")
    parser.add_argument("--details", action="store_true", help="list every miss")
    options = parser.parse_args()
    truth = load_truth(options.folder)
    names = truth.names(held_back=options.final)
    pages = read_pages(options.folder, names, options.processes, options.cache)
    score = score_pages(names, truth, suggest(pages, truth))
    print(summary("Prüf-Personen" if options.final else "Einstell-Personen", score))
    if options.details:
        print("\n".join(score.details))


if __name__ == "__main__":
    main()
