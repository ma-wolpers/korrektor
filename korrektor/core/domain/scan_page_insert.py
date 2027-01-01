"""Auto-Justierung "Nur neue Seiten": put the pages of a Nachscan between the pages that are already there (pure).

The old pages are corrected or at least arranged, so the old Grundseiten and the known gaps keep
their order (`plan_page_order` in `scan_page_order.py` would sort everything anew); extra sheets
stand behind them, as everywhere (`grundseiten_first`). A new page goes
where its Grundseite belongs: into the gap that stands for it, otherwise behind the
nearest earlier Grundseite. A Grundseite the person still lacks becomes a gap,
also for persons without any new page: only then is a place the same page of the exam for everyone,
and shared Bereiche move along (`page_remap`).

An old page whose print was not recognised would go behind the Grundseiten and lose its marks in
the shared Bereiche there. `assume_bound_pages` keeps such a page where it is.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from korrektor.core.domain.scan_page_order import (
    NOTE_UNSURE,
    MissingPage,
    PageFinding,
    PageKey,
    SlotAssignment,
    StudentPagePlan,
    grundseiten_first,
    is_exam_place,
    sort_out_loose_pages,
)


def slot_for_gap(order: Sequence[PageKey], slot_of: Mapping[PageKey, int], slot_order: Sequence[int], index: int) -> int | None:
    """The Grundseite missing at ``order[index]``: the last one between its neighbours there that the person does not have."""
    free = _missing_around(order, slot_of, slot_order, index)
    return free[-1] if free else None


def _missing_around(order: Sequence[PageKey], slot_of: Mapping[PageKey, int], slot_order: Sequence[int], index: int) -> list[int]:
    """Grundseiten the person does not have that belong between the neighbours of ``order[index]``, in their order."""
    earlier = [slot_order.index(slot_of[page]) for page in order[:index] if page in slot_of]
    later = [slot_order.index(slot_of[page]) for page in order[index + 1 :] if page in slot_of]
    between = slot_order[(earlier[-1] + 1 if earlier else 0) : (later[0] if later else None)]
    return [slot for slot in between if slot not in slot_of.values()]


def assume_bound_pages(assignment: SlotAssignment, order: Sequence[PageKey], bound: Collection[int], slot_order: Sequence[int]) -> None:
    """Give old pages without Grundseite that carry marks in shared Bereiche the one missing at their place (in place).

    Such a page was corrected as the exam page of its place, so it is that page, however
    little of its print was found. It gets a Grundseite only if exactly one is missing between its
    neighbours, or the one that belongs to just this place; otherwise nothing is guessed.

    Args:
        assignment: Of the person's old scan.
        order: The saved order of the old pages and gaps.
        bound: Pages with marks in shared Bereiche (`page_origin.bound_places`).
        slot_order: The order of all Grundseiten.
    """
    slot_of: dict[PageKey, int] = dict(assignment.slot_of)
    for index in reversed(range(len(order))):
        page = order[index]
        if page in slot_of:
            continue
        free = _missing_around(order, slot_of, slot_order, index)
        if isinstance(page, MissingPage):
            if free:
                slot_of[page] = free[-1]
        elif page in bound:
            here = free if len(free) == 1 else [slot for slot in free if slot_order.index(slot) == index]
            if here:
                slot_of[page] = assignment.slot_of[page] = here[0]
                assignment.assumed.add(page)
                assignment.notes.pop(page, None)
                assignment.rival_of.pop(page, None)


def insert_new_pages(
    order: Sequence[PageKey], new_pages: Collection[int], findings: Sequence[PageFinding], assignment: SlotAssignment, slot_order: Sequence[int]
) -> StudentPagePlan:
    """New order of one person: old Grundseiten and gaps as they are, the new pages put in between (module docstring).

    Args:
        order: The person's pages and gaps as they are saved.
        new_pages: Original page numbers of the new pages; all others are old.
        findings: Of all pages. White old pages stay, white new ones are deleted.
        assignment: `assign_scans` of this person.
        slot_order: The order of all Grundseiten.

    Returns:
        The plan; pages without Grundseite stand behind the Grundseiten, the old ones first, white new ones and second copies last (deleted).
        Only new pages carry hints, because the old ones were checked before - and an old page whose Grundseite is only assumed.
    """
    result = [page for page in order if page not in new_pages]
    slot_of: dict[PageKey, int] = {page: slot for page, slot in assignment.slot_of.items() if page not in new_pages}
    for index in reversed(range(len(result))):
        if isinstance(result[index], MissingPage) and (slot := slot_for_gap(result, slot_of, slot_order, index)) is not None:
            slot_of[result[index]] = slot
    result = grundseiten_first(result, slot_of)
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
    notes |= dict.fromkeys(assignment.assumed, NOTE_UNSURE)
    return StudentPagePlan(order=[*result, *rest, *gone], deleted=set(gone), slot_of=slot_of, notes=notes, copy_of=assignment.copy_of)


def reassign_page(
    order: Sequence[PageKey], slot_of: Mapping[PageKey, int], slot_order: Sequence[int], page: PageKey, slot: int | None, *, gap: MissingPage
) -> tuple[list[PageKey], dict[PageKey, int], PageKey | None]:
    """Give ``page`` of one person the Grundseite ``slot`` (``None`` = none) and put it where it then belongs.

    The other exam pages keep their places: ``gap`` takes the place ``page`` leaves, and ``page`` the
    place of the page or gap that was ``slot`` until now. Whatever is no Grundseite any more
    goes directly behind the exam pages (`grundseiten_first`).

    Returns:
        ``(order, slot_of, displaced)``: the page or gap that was ``slot`` before; a gap is no longer in the order.
    """
    result, slots = list(order), dict(slot_of)
    before = slots.pop(page, None)
    if before is None:
        result.remove(page)
    else:
        result[result.index(page)] = gap
        slots[gap] = before
    displaced = next((other for other, own in slots.items() if own == slot), None) if slot is not None else None
    leaving = [page] if slot is None else []
    if displaced is not None:
        result[result.index(displaced)] = page
        del slots[displaced]
        leaving = [] if isinstance(displaced, MissingPage) else [displaced]
    elif slot is not None:
        result.insert(_place_of(slot, result, slots, slot_order), page)
    if slot is not None:
        slots[page] = slot
    front = sum(is_exam_place(other, slots) for other in result)
    return [*result[:front], *leaving, *result[front:]], slots, displaced


def _place_of(slot: int, order: Sequence[PageKey], slot_of: Mapping[PageKey, int], slot_order: Sequence[int]) -> int:
    """Index in ``order`` where ``slot`` belongs: behind the nearest earlier Grundseite, without one before the nearest later one."""
    rank = {own: index for index, own in enumerate(slot_order)}
    ranked = [(rank[slot_of[page]], index) for index, page in enumerate(order) if page in slot_of]
    earlier = [item for item in ranked if item[0] < rank[slot]]
    if earlier:
        return max(earlier)[1] + 1
    return min(ranked)[1] if ranked else 0
