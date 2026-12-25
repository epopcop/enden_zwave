"""Position tracking for blinds driven by a timer instead of a position sensor.

Some wall switches (Z-Wave "Motor Control Class A" channels) report a Multilevel
Switch value that is not the position of the blind. It is a counter that runs
between 0 and 99 at a fixed speed for as long as the motor output is powered, no
matter how long the blind really takes. Sending a target value runs the motor
until the counter gets there, and then the switch stops by itself.

The position is therefore worked out from how far the counter moved and how long
the blind takes to open or close.
"""

from __future__ import annotations

from dataclasses import dataclass

COUNTER_MAX = 99
# Measured: a full 0-99 run takes about 62 seconds
COUNTER_PER_SECOND = 1.6

MIN_TRAVEL_TIME = 1.0
# The switch can't power the motor for longer than one full counter run
MAX_TRAVEL_TIME = 60.0
DEFAULT_TRAVEL_TIME = 60.0


@dataclass
class TravelTimes:
    """Seconds one blind needs for a full move, shared between its entities."""

    open_time: float = DEFAULT_TRAVEL_TIME
    close_time: float = DEFAULT_TRAVEL_TIME


class TimedBlindTracker:
    """Convert between the switch's counter and the position of the blind."""

    def __init__(self, times: TravelTimes) -> None:
        """Initialize the tracker."""
        self._times = times
        self.counter: int | None = None
        # 0 is closed, 100 is open
        self.position: float | None = None

    def restore(self, counter: int, position: float) -> None:
        """Continue from an earlier reading."""
        self.counter = counter
        self.position = position

    def update(self, counter: int) -> int:
        """Process a counter reading and return how far the counter moved."""
        previous, self.counter = self.counter, counter
        moved = 0 if previous is None else counter - previous

        if counter <= 0:
            # The counter can only get here by closing for at least as long as the
            # blind was opened, so this also clears any drift.
            self.position = 0.0
        elif counter >= COUNTER_MAX:
            self.position = 100.0
        elif previous is None or self.position is None:
            self.position = self._estimate(counter)
        elif moved:
            position = self.position + moved * 100 / self._full_run(moved > 0)
            self.position = min(100.0, max(0.0, position))
        return moved

    def counter_target(self, position: float) -> int:
        """Return the counter value to send to bring the blind to a position."""
        if position <= 0:
            return 0
        if position >= 100:
            return COUNTER_MAX
        if self.counter is None or self.position is None:
            raise ValueError("The counter has not been read yet")
        change = position - self.position
        target = self.counter + change / 100 * self._full_run(change > 0)
        return min(COUNTER_MAX, max(0, round(target)))

    def _full_run(self, opening: bool) -> float:
        """Return how far the counter moves during a full open or close."""
        seconds = self._times.open_time if opening else self._times.close_time
        return seconds * COUNTER_PER_SECOND

    def _estimate(self, counter: int) -> float:
        """Guess the position without history, from the nearest end of the counter."""
        if counter <= COUNTER_MAX / 2:
            return min(100.0, counter * 100 / self._full_run(True))
        return max(0.0, 100 - (COUNTER_MAX - counter) * 100 / self._full_run(False))
