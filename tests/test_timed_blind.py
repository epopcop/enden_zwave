"""Tests for the position tracking of timed blinds."""

import pytest

from custom_components.enden_zwave.timed_blind import TimedBlindTracker, TravelTimes


def make_tracker(open_time: float = 14, close_time: float = 14) -> TimedBlindTracker:
    """Create a tracker."""
    return TimedBlindTracker(TravelTimes(open_time, close_time))


@pytest.mark.parametrize(
    ("counter", "position"),
    [(0, 0), (11, 49), (22, 98), (40, 100), (88, 51), (99, 100)],
)
def test_first_reading(counter: int, position: int) -> None:
    """Without history the position is estimated from the nearest end."""
    tracker = make_tracker()
    assert tracker.update(counter) == 0
    assert tracker.position == pytest.approx(position, abs=1)


def test_partial_moves_from_both_ends() -> None:
    """The same position has a different counter depending on where it came from."""
    tracker = make_tracker()
    tracker.update(0)
    assert tracker.counter_target(50) == 11
    tracker.update(11)
    assert tracker.position == pytest.approx(50, abs=3)

    tracker.update(99)
    assert tracker.counter_target(50) == 88
    tracker.update(88)
    assert tracker.position == pytest.approx(50, abs=3)


def test_position_stays_at_the_end_while_the_timer_keeps_running() -> None:
    """The timer runs for a minute, even when the blind is done after 14 seconds."""
    tracker = make_tracker()
    tracker.update(99)
    for counter in range(98, 0, -1):
        tracker.update(counter)
    assert tracker.position == 0
    # Reversed before the timer ended: the blind opens from fully closed
    tracker.update(12)
    assert tracker.position == pytest.approx(49, abs=1)


def test_separate_open_and_close_times() -> None:
    """Opening and closing use their own time."""
    tracker = make_tracker(open_time=20, close_time=10)
    tracker.restore(50, 50)
    assert tracker.counter_target(100 - 25) == 58
    assert tracker.counter_target(25) == 46


def test_full_moves_use_the_whole_counter() -> None:
    """Full moves run to the end of the counter, which clears drift."""
    tracker = make_tracker()
    assert tracker.counter_target(0) == 0
    assert tracker.counter_target(100) == 99
    tracker.restore(5, 60)
    tracker.update(0)
    assert tracker.position == 0


def test_partial_move_needs_a_reading() -> None:
    """A partial move can't be calculated without knowing the counter."""
    with pytest.raises(ValueError):
        make_tracker().counter_target(50)
