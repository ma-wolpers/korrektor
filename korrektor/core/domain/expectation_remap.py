"""Re-reading a Blattwerk exam: which old expectation is which new one, so ticks survive (pure, no GUI).

Ticks are stored as `Expectation.index` (manifest position, `expectation_scoring`).
A re-read `.kbw` may reorder, reword, add or remove expectations, so an old index
can mean another expectation afterwards. Per code this module builds the mapping
old index -> new index:

1. **Wortgleich** (`auto_pairs`): the same text (`text_key`: `plain`, whitespace
   normalized; bold/italic do not count) is the same expectation, wherever it now
   stands. Equal texts within one code pair up in order.
2. **Questions** (`questions_for`): a *ticked* old expectation without a word-identical
   partner is asked about - reworded (pick the new wording, ticks stay) or new /
   replaced (ticks dropped). Unticked ones are not asked: their answer changes nothing.
   The suggestion (`suggest`) is the most similar free new expectation if it is
   clearly similar (`SIMILARITY_THRESHOLD`), each new one suggested at most once.
3. `remap_ticks` moves one person's ticks along the mapping.

GRENZE: "wortgleich" means the same `plain` text. A changed points bracket with the
same text keeps the ticks; the points then follow the new value (recomputed by the
caller). Only expectations with points take part - only those can be ticked.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from korrektor.core.domain.blattwerk_catalog import Expectation
from korrektor.core.domain.expectation_scoring import is_counted, max_count, with_count

SIMILARITY_THRESHOLD = 0.6
"""`SequenceMatcher` ratio from which a new expectation is suggested as the reworded old one."""


@dataclass(frozen=True, slots=True)
class RemapQuestion:
    """One ticked old expectation of ``code`` without a word-identical new partner.

    ``candidates``: the new expectations (with points) no old one is paired with
    automatically, in manifest order. ``suggestion``: index of the proposed
    candidate or ``None`` (= "new / replaced"). ``ticked_by``: how many people
    have it ticked.
    """

    code: str
    old: Expectation
    candidates: tuple[Expectation, ...]
    suggestion: int | None
    ticked_by: int


def text_key(item: Expectation) -> str:
    """The text that decides "wortgleich": `plain` with runs of whitespace collapsed (formatting ignored)."""
    return " ".join(item.plain.split())


def _tickable(items: Iterable[Expectation]) -> list[Expectation]:
    return [item for item in items if item.points is not None]


def auto_pairs(old: Sequence[Expectation], new: Sequence[Expectation]) -> dict[int, int]:
    """Old index -> new index for every tickable old expectation whose text is still there (see module docs)."""
    free: dict[str, list[int]] = {}
    for item in _tickable(new):
        free.setdefault(text_key(item), []).append(item.index)
    pairs: dict[int, int] = {}
    for item in _tickable(old):
        queue = free.get(text_key(item))
        if queue:
            pairs[item.index] = queue.pop(0)
    return pairs


def suggest(old_items: Sequence[Expectation], candidates: Sequence[Expectation]) -> dict[int, int]:
    """Old index -> proposed new index: best-scoring pairs first, every index used once, ratio >= threshold.

    Case is ignored; ties go to the earlier old and then the earlier new
    expectation, so the proposal is deterministic.
    """
    scored = sorted(
        (
            -SequenceMatcher(None, text_key(old).casefold(), text_key(new).casefold()).ratio(),
            old.index,
            new.index,
        )
        for old in old_items
        for new in candidates
    )
    result: dict[int, int] = {}
    for negative_ratio, old_index, new_index in scored:
        if -negative_ratio < SIMILARITY_THRESHOLD:
            break
        if old_index not in result and new_index not in result.values():
            result[old_index] = new_index
    return result


def questions_for(
    code: str, old: Sequence[Expectation], new: Sequence[Expectation], pairs: Mapping[int, int], ticked_by: Mapping[int, int]
) -> list[RemapQuestion]:
    """The questions of one code: ticked old expectations not in ``pairs`` (see module docs).

    Args:
        code: The catalog code (``"1B"``).
        old, new: Its expectations in the old and the new catalog.
        pairs: The automatic pairs (`auto_pairs`).
        ticked_by: Old index -> number of people who ticked it.
    """
    open_old = [item for item in _tickable(old) if item.index not in pairs and ticked_by.get(item.index, 0)]
    if not open_old:
        return []
    taken = set(pairs.values())
    candidates = tuple(item for item in _tickable(new) if item.index not in taken)
    proposal = suggest(open_old, candidates)
    return [RemapQuestion(code, item, candidates, proposal.get(item.index), ticked_by[item.index]) for item in open_old]


def remap_ticks(ticks: Iterable[int], mapping: Mapping[int, int], new: Sequence[Expectation], max_points: float) -> list[int]:
    """One person's ticks of one code moved along ``mapping``; unmapped ones are dropped.

    A counted deduction keeps how often it was counted, at most its new
    `max_count`; every other expectation is ticked at most once. Built with
    `with_count`, the one way ticks are changed.
    """
    by_index = {item.index: item for item in new}
    result: list[int] = []
    for old_index, count in Counter(ticks).items():
        new_index = mapping.get(old_index)
        if new_index is None or new_index not in by_index:
            continue
        item = by_index[new_index]
        limit = max_count(item, max_points) if is_counted(item) else 1
        result = with_count(result, new_index, min(count, limit))
    return result
