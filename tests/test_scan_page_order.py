"""Auto-Korrektur page order (pure domain): slot assignment, Grundseiten order, final order and review notes."""

from korrektor.core.domain.scan_page_order import (
    NOTE_BLANK,
    NOTE_DUPLICATE,
    NOTE_GRID,
    NOTE_UNMATCHED,
    NOTE_UNSURE,
    MatchThresholds,
    PageFinding,
    assign_slots,
    consensus_slot_order,
    expected_slots,
    move_slot,
    place_slot_page,
    plan_page_order,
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


def test_missing_grundseite_is_reported_only_if_most_others_have_it():
    findings = [PageFinding(1, scores=(0.9, 0.1, 0.1)), PageFinding(2, scores=(0.1, 0.1, 0.9))]
    assignment = assign_slots(findings, _T)
    others = [{1: 0, 2: 1, 3: 2}, {1: 0, 2: 1}, assignment.slot_of]
    plan = plan_page_order(findings, assignment, [0, 1, 2], expected_slots=expected_slots(others, 3))
    assert plan.missing_slots == [1]
    assert expected_slots(others, 3) == [0, 1, 2] and expected_slots([{1: 0}, {1: 0}, {1: 1}], 3) == [0]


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
