"""Read the pages of many persons for "Aufgaben erkennen" without holding up the window.

Drawing a PDF page needs the UI thread (PyMuPDF is not thread-safe) but takes
little time. Reading it takes one to three seconds, nearly all of it matrix
products in numpy, which let other threads run meanwhile. So the generator, run
by `adapters/gui/sliced_run`, draws the pages and hands them to two threads.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Generator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

import numpy as np

from korrektor.core.domain.mark_suggestions import ReadPage
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.mark_reader import read_page, readable

Place = tuple[str, int]
"""PDF file name and page number in the exam."""

_THREADS = 2
_WAIT_SECONDS = 0.02
"""Longest wait for a result per step: the window can do nothing meanwhile."""


def _read(raster: np.ndarray, number: int) -> ReadPage:
    """Work of one thread."""
    return readable(read_page(raster), number)


def read_places(places: Sequence[Place], draw: Callable[[Place], np.ndarray]) -> Generator[Progress, None, dict[Place, ReadPage]]:
    """Read ``places`` and return what is written there; yields progress in short steps.

    Args:
        places: The pages to read.
        draw: Raster of a page (`page_raster.rasterize_darkest` at `MARK_SCALE`), called on the thread that runs
            the generator. If it raises, the page is left out of the result: one damaged scan must not cost
            the others their suggestions. The caller sees which are missing.
    """
    waiting, running, result = deque(places), {}, {}
    pool = ThreadPoolExecutor(_THREADS, thread_name_prefix="aufgaben-erkennen")
    try:
        done = 0
        while waiting or running:
            if waiting and len(running) <= _THREADS:  # one more than there are threads, so that none has to wait
                place = waiting.popleft()
                try:
                    raster = draw(place)
                except Exception:
                    done += 1
                else:
                    running[pool.submit(_read, raster, place[1])] = place
            else:
                finished: set[Future[ReadPage]] = wait(running, timeout=_WAIT_SECONDS, return_when=FIRST_COMPLETED).done
                for future in finished:
                    result[running.pop(future)] = future.result()
                    done += 1
            yield Progress(done, len(places), "Aufgaben erkennen")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return result
