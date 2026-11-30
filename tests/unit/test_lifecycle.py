import pytest

from agent_runtime import InvalidTransitionError, Lifecycle, RunState
from agent_runtime.lifecycle import ALLOWED_TRANSITIONS


def test_starts_pending() -> None:
    assert Lifecycle(clock=lambda: 0.0).state is RunState.PENDING


def test_records_history() -> None:
    times = iter([1.0, 2.0])
    lc = Lifecycle(clock=lambda: next(times))
    lc.transition(RunState.RUNNING)
    lc.transition(RunState.SUCCEEDED)
    assert lc.state is RunState.SUCCEEDED
    assert [(t.source, t.target, t.at) for t in lc.history] == [
        (RunState.PENDING, RunState.RUNNING, 1.0),
        (RunState.RUNNING, RunState.SUCCEEDED, 2.0),
    ]


@pytest.mark.parametrize("terminal", [RunState.SUCCEEDED, RunState.FAILED, RunState.CANCELLED])
def test_terminal_states_reject_every_transition(terminal: RunState) -> None:
    lc = Lifecycle(clock=lambda: 0.0, state=terminal)
    assert terminal.is_terminal
    for target in RunState:
        with pytest.raises(InvalidTransitionError):
            lc.transition(target)
    assert lc.history == []


def test_cannot_skip_running() -> None:
    lc = Lifecycle(clock=lambda: 0.0)
    with pytest.raises(InvalidTransitionError, match="pending -> succeeded"):
        lc.transition(RunState.SUCCEEDED)


def test_transition_table_covers_every_state() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(RunState)
    non_terminal = {s for s in RunState if not s.is_terminal}
    assert non_terminal == {RunState.PENDING, RunState.RUNNING}
