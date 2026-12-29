from korrektor.adapters.undo import HistoryAction, UndoHistory


def test_push_undo_redo_cycle() -> None:
    history = UndoHistory()
    state: list[str] = []

    action = HistoryAction(
        description="append-a",
        undo=lambda: state.pop(),
        redo=lambda: state.append("a"),
    )

    action.redo()
    history.push(action)
    assert state == ["a"]
    assert history.peek_undo() == "append-a"

    undone = history.undo()
    assert undone is not None
    assert undone.description == "append-a"
    assert undone.context == "content"
    assert state == []
    assert history.peek_redo() == "append-a"

    redone = history.redo()
    assert redone is not None
    assert redone.description == "append-a"
    assert state == ["a"]


def test_discard_drops_matching_steps_from_both_stacks_and_keeps_the_order() -> None:
    history = UndoHistory()
    for name, drafts_only in (("region-1", False), ("draft-1", True), ("region-2", False), ("draft-2", True), ("region-3", False)):
        history.push(HistoryAction(description=name, undo=lambda: None, redo=lambda: None, drafts_only=drafts_only))
    history.undo()
    history.undo()

    history.discard(lambda action: action.drafts_only)
    assert history.peek_undo() == "region-2" and history.peek_redo() == "region-3"
    history.undo()
    history.undo()
    assert not history.can_undo()


def test_push_clears_redo_stack() -> None:
    history = UndoHistory()
    state: list[str] = []

    first = HistoryAction(
        description="first",
        undo=lambda: state.pop(),
        redo=lambda: state.append("first"),
    )
    second = HistoryAction(
        description="second",
        undo=lambda: state.pop(),
        redo=lambda: state.append("second"),
    )

    first.redo()
    history.push(first)
    history.undo()
    assert history.can_redo() is True

    second.redo()
    history.push(second)
    assert history.can_redo() is False
    assert history.peek_undo() == "second"


def test_newest_lists_what_undo_would_run_and_the_listener_hears_of_every_change() -> None:
    history, heard = UndoHistory(), []
    history.on_change = lambda: heard.append(len(history.newest()))
    steps = [HistoryAction(description=name, undo=lambda: None, redo=lambda: None) for name in "abc"]
    for step in steps:
        history.push(step)
    assert history.newest(2) == [steps[2], steps[1]] and history.newest() == steps[::-1]
    history.undo()
    history.redo()
    history.discard(lambda step: step is steps[0])
    assert heard == [1, 2, 3, 2, 3, 2]
