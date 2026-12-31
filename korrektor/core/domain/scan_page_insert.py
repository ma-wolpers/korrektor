"""Auto-Justierung "Nur neue Seiten": put the pages of a Nachscan between the pages that are already there (pure).

The old pages are corrected or at least arranged, so they and the known gaps keep
their order (`plan_page_order` in `scan_page_order.py` would sort everything anew). A new page goes
where its Grundseite belongs: into the gap that stands for it, otherwise behind the
nearest earlier Grundseite. A Grundseite the person still lacks becomes a gap,
also for persons without any new page: only then is a place the same page of the exam for everyone,
and shared Bereiche move along (`page_remap`).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from korrektor.core.domain.scan_page_order import MissingPage, PageFinding, PageKey, SlotAssignment, StudentPagePlan, sort_out_loose_pages


def slot_for_gap(order: Sequence[PageKey], slot_of: Mapping[PageKey, int], slot_order: Sequence[int], index: int) -> int | None:
    """The Grundseite missing at ``order[index]``: the last one between its neighbours there that the person does not have."""
    earlier = [slot_order.index(slot_of[page]) for page in order[:index] if page in slot_of]
    later = [slot_order.index(slot_of[page]) for page in order[index + 1 :] if page in slot_of]
    between = slot_order[(earlier[-1] + 1 if earlier else 0) : (later[0] if later else None)]
    free = [slot for slot in between if slot not in slot_of.values()]
    return free[-1] if free else None


def insert_new_pages(
    order: Sequence[PageKey], new_pages: Collection[int], findings: Sequence[PageFinding], assignment: SlotAssignment, slot_order: Sequence[int]
) -> StudentPagePlan:
    """New order of one person: old pages and gaps as they are, the new pages put in between (module docstring).

    Args:
        order: The person's pages and gaps as they are saved.
        new_pages: Original page numbers of the new pages; all others are old.
        findings: Of all pages. White old pages stay, white new ones are deleted.
        assignment: `assign_scans` of this person.
        slot_order: The order of all Grundseiten.

    Returns:
        The plan; new pages without Grundseite stand behind everything else, white ones and second copies last (deleted).
        Only new pages carry hints: the old ones were checked before.
    """
    result = [page for page in order if page not in new_pages]
    slot_of: dict[PageKey, int] = {page: slot for page, slot in assignment.slot_of.items() if page not in new_pages}
    for index in reversed(range(len(result))):
        if isinstance(result[index], MissingPage) and (slot := slot_for_gap(result, slot_of, slot_order, index)) is not None:
            slot_of[result[index]] = slot
    page_of = {slot: page for page, slot in assignment.slot_of.items() if page in new_pages}
    key = max((page.key for page in result if isinstance(page, MissingPage)), default=0)
    for slot in slot_order:
        holder = next((page for page, own in slot_of.items() if own == slot), None)
        if slot in page_of:
            if holder is not None:
                result[result.index(holder)] = page_of[slot]
                del slot_of[holder]
            else:
                result.insert(_place_of(slot, result, slot_of, slot_order), page_of[slot])
            slot_of[page_of[slot]] = slot
        elif holder is None:
            key += 1
            result.insert(_place_of(slot, result, slot_of, slot_order), MissingPage(key))
            slot_of[MissingPage(key)] = slot
    rest, gone, notes = sort_out_loose_pages([finding for finding in findings if finding.original_page in new_pages], assignment)
    return StudentPagePlan(order=[*result, *rest, *gone], deleted=set(gone), slot_of=slot_of, notes=notes, copy_of=assignment.copy_of)


def _place_of(slot: int, order: Sequence[PageKey], slot_of: Mapping[PageKey, int], slot_order: Sequence[int]) -> int:
    """Index in ``order`` where ``slot`` belongs: behind the nearest earlier Grundseite, without one before the nearest later one."""
    rank = {own: index for index, own in enumerate(slot_order)}
    ranked = [(rank[slot_of[page]], index) for index, page in enumerate(order) if page in slot_of]
    earlier = [item for item in ranked if item[0] < rank[slot]]
    if earlier:
        return max(earlier)[1] + 1
    return min(ranked)[1] if ranked else 0
