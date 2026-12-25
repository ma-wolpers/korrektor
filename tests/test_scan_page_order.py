"""Auto-Justierung page order (pure domain): slot assignment, Grundseiten order, final order and review notes."""

from korrektor.core.domain.scan_page_order import (
    NOTE_BLANK,
    NOTE_DUPLICATE,
    NOTE_GRID,
    NOTE_UNMATCHED,
    NOTE_UNSURE,
    MatchThresholds,
    MissingPage,
    PageFinding,
    assign_slots,
    consensus_slot_order,
    move_slot,
    place_slot_page,
    plan_page_order,
    unsure_neighbours,
)

_T = MatchThresholds(min_score=0.35, confident_score=0.5, confident_margin=0.08)


def test_shuffled_pages_are_sorted_by_grundseite_and_extras_follow():
    findings = [
        PageFinding(1, scores=(0.1, 0.1, 0.9)),
        PageFinding(2, scores=(0.9, 0.1, 0.1)),
        PageFinding(3, scores=(0.1, 0.1, 0.1)),  # Zusatzblatt
        PageFinding(4, scores=(0.1, 0.9, 0.1)),
    ]
    assignment = assign_slots(findings, _T)
    plan = plan_page_order(findings, assignment, consensus_slot_order([assignment.slot_of], 3, template_order=True))
    assert plan.order == [2, 4, 1, 3] and plan.deleted == set()
    assert plan.slot_of == {2: 0, 4: 1, 1: 2} and plan.notes == {3: NOTE_UNMATCHED}


def test_white_pages_go_last_and_are_deleted_grid_sheets_are_only_marked():
    findings = [PageFinding(1, blank=True), PageFinding(2, scores=(0.9,)), PageFinding(3, empty_grid=True, scores=(0.1,))]
    assignment = assign_slots(findings, _T)
    plan = plan_page_order(findings, assignment, [0])
    assert plan.order == [2, 3, 1] and plan.deleted == {1}
    assert plan.notes == {1: NOTE_BLANK, 3: NOTE_GRID}


def test_a_second_copy_of_a_grundseite_is_duplicate_and_weak_or_close_matches_are_unsure():
    findings = [
        PageFinding(1, scores=(0.95, 0.2)),
        PageFinding(2, scores=(0.80, 0.2)),  # same Grundseite again
        PageFinding(3, scores=(0.40, 0.2)),  # below confident -> but slot 0 taken, slot 1 too weak
        PageFinding(4, scores=(0.55, 0.50)),  # close call
    ]
    assignment = assign_slots(findings, _T)
    assert assignment.slot_of == {1: 0, 4: 1}
    assert assignment.notes == {2: NOTE_DUPLICATE, 3: NOTE_DUPLICATE, 4: NOTE_UNSURE}


def test_greedy_prefers_the_globally_best_pair():
    """Page 1 fits both, page 2 only slot 0: the better pair wins first, page 1 still gets slot 1."""
    findings = [PageFinding(1, scores=(0.7, 0.68)), PageFinding(2, scores=(0.9, 0.1))]
    assert assign_slots(findings, _T).slot_of == {2: 0, 1: 1}


def test_without_template_the_grundseiten_follow_the_pairwise_majority():
    """Reference person had their pages shuffled (slot 0 = their page 3); most persons have it first."""
    assignments = [{1: 0, 2: 1, 3: 2}, {1: 0, 2: 1, 3: 2}, {3: 0, 1: 1, 2: 2}]
    assert consensus_slot_order(assignments, 3, template_order=False) == [0, 1, 2]
    assert consensus_slot_order([{1: 2, 2: 0, 3: 1}], 3, template_order=False) == [2, 0, 1]
    assert consensus_slot_order([{1: 1}], 3, template_order=False) == [1, 0, 2]


def test_every_missing_grundseite_keeps_its_place_as_a_gap():
    """Gaps in the middle and at the end; Zusatzblatt and white page stand behind them, never on a missing page's place."""
    findings = [
        PageFinding(1, scores=(0.9, 0.1, 0.1, 0.1)),
        PageFinding(2, scores=(0.1, 0.1, 0.1, 0.1)),
        PageFinding(3, scores=(0.1, 0.1, 0.9, 0.1)),
        PageFinding(4, blank=True),
    ]
    plan = plan_page_order(findings, assign_slots(findings, _T), [0, 1, 2, 3])
    assert plan.order == [1, MissingPage(2), 3, MissingPage(4), 2, 4] and plan.deleted == {4}
    assert plan.slot_of == {1: 0, MissingPage(2): 1, 3: 2, MissingPage(4): 3}


def test_a_page_never_fills_the_place_of_a_missing_page_it_hardly_resembles():
    """Page 2 is a second copy of Grundseite 0; Grundseite 1 is missing and must stay visible as missing."""
    findings = [PageFinding(1, scores=(0.9, 0.4)), PageFinding(2, scores=(0.8, 0.45))]
    assignment = assign_slots(findings, _T)
    assert assignment.slot_of == {1: 0} and assignment.notes == {2: NOTE_DUPLICATE}
    # only the exam's common header fits: neither similar nor closer to one Grundseite than to the other
    assert assign_slots([PageFinding(1, scores=(0.45, 0.42))], _T).slot_of == {}


def test_pairs_nobody_has_together_follow_from_the_others():
    """Half scans: nobody has 0 and 2 together, 0-1 and 1-2 are enough. Slot 3 stands alone: its place is a guess."""
    assignments = [{1: 0, 2: 1}, {1: 1, 2: 2}, {1: 3}]
    order = consensus_slot_order(assignments, 4, template_order=False)
    assert [slot for slot in order if slot != 3] == [0, 1, 2]
    assert unsure_neighbours(assignments, order) and all(3 in pair for pair in unsure_neighbours(assignments, order))
    assert unsure_neighbours(assignments[:2], [0, 1, 2]) == []


def test_one_shuffled_submission_does_not_outweigh_a_stronger_chain():
    """One PDF has 2 before 0; that 0 comes before 1 and 1 before 2 is what two persons each agree on."""
    assignments = [{1: 0, 2: 1}, {1: 0, 2: 1}, {1: 1, 2: 2}, {1: 1, 2: 2}, {1: 2, 2: 0}]
    order = consensus_slot_order(assignments, 3, template_order=False)
    assert order == [0, 1, 2] and unsure_neighbours(assignments, order) == []


def test_a_missing_page_does_not_drag_the_others_in_the_consensus():
    """Person 3 lacks slot 1: their slot 2 sits at place 2 but casts no vote about slot 1 (a median would mix it up)."""
    assignments = [{1: 3, 2: 0, 3: 2, 4: 1}, {1: 0, 2: 1, 3: 2, 4: 3}, {1: 0, 2: 2, 3: 3}, {1: 0, 2: 1, 3: 2, 4: 3}]
    assert consensus_slot_order(assignments, 4, template_order=False) == [0, 1, 2, 3]


def test_moving_a_grundseite_reorders_and_every_person_follows():
    order = move_slot([1, 2, 3], 3, 2, after=False)
    assert order == [1, 3, 2] and move_slot([1, 2, 3], 1, 2, after=True) == [2, 1, 3]
    # complete person, person without Grundseite 2, person with a Zusatzblatt (page 9) in between
    assert place_slot_page([1, 2, 3], {1: 1, 2: 2, 3: 3}, order, 3, after=False) == [1, 3, 2]
    assert place_slot_page([1, 9, 3], {1: 1, 3: 3}, order, 3, after=False) == [1, 9, 3]  # already right: Zusatzblatt is not jumped over
    assert place_slot_page([1, 2, 9, 3], {1: 1, 2: 2, 3: 3}, order, 3, after=False) == [1, 3, 2, 9]


def test_moving_down_anchors_behind_the_nearest_earlier_grundseite():
    order = move_slot([1, 2, 3], 1, 2, after=True)
    assert place_slot_page([1, 2, 9, 3], {1: 1, 2: 2, 3: 3}, order, 1, after=True) == [2, 1, 9, 3]
    assert place_slot_page([1, 3], {1: 1, 3: 3}, order, 1, after=True) == [1, 3]
