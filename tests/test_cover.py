"""Tests for the timed blind cover, against a simulated wall switch."""

import asyncio
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from zwave_js_server.exceptions import FailedCommand

from custom_components.enden_zwave import cover
from custom_components.enden_zwave.timed_blind import TimedBlindTracker, TravelTimes
from homeassistant.exceptions import HomeAssistantError


class FakeSwitch:
    """A blind channel whose counter moves by up to 4 with every reading."""

    def __init__(self, counter: int) -> None:
        """Initialize the switch."""
        self.counter = self.target = counter
        self.sent: list[tuple] = []
        self.reads = 0
        self.fail = False

    async def async_send_command(self, command: str, **kwargs) -> dict:
        """Read the counter."""
        assert command == "poll_value"
        self.reads += 1
        if self.fail:
            raise FailedCommand("1", "timeout")
        self.counter += max(-4, min(4, self.target - self.counter))
        return {"value": self.counter}

    async def async_set_value(self, value: str, new_value) -> bool:
        """Handle a command."""
        self.sent.append((value, new_value))
        if value == "targetValue":
            self.target = new_value
        elif value == "Up" and new_value is False:
            self.target = self.counter
        return True


def run(
    monkeypatch: pytest.MonkeyPatch,
    counter: int,
    scenario: Callable[[cover.ZWaveTimedBlind, FakeSwitch], Awaitable[None]],
) -> None:
    """Run a scenario with a blind that takes 14 seconds."""
    monkeypatch.setattr(cover, "POLL_INTERVAL", 0)
    monkeypatch.setattr(cover, "STOP_DELAY", 0)

    async def main() -> None:
        switch = FakeSwitch(counter)
        entry = MagicMock()
        entry.async_create_background_task = lambda _hass, coro, _name: (
            asyncio.get_running_loop().create_task(coro)
        )
        client = MagicMock()
        client.driver.controller.home_id = "home"
        node = SimpleNamespace(
            name="Blind",
            node_id=10,
            async_send_command=switch.async_send_command,
            async_set_value=switch.async_set_value,
        )
        value = SimpleNamespace(value_id="blind", endpoint=1, data={})
        info = SimpleNamespace(
            node=node,
            primary_value=value,
            additional_value_ids_to_watch=None,
            assumed_state=False,
        )
        monkeypatch.setattr(
            cover.ZWaveBaseEntity, "generate_name", lambda self: "Blind"
        )
        blind = cover.ZWaveTimedBlind(entry, client, info)
        blind.hass = MagicMock()
        blind.entity_id = "cover.blind"
        blind.async_write_ha_state = lambda: None
        blind.get_zwave_value = lambda name, **kwargs: name
        blind._tracker = TimedBlindTracker(TravelTimes(14, 14))
        blind._tracker.update(counter)
        await scenario(blind, switch)

    asyncio.run(main())


async def settle(blind: cover.ZWaveTimedBlind) -> None:
    """Wait until the blind is no longer followed."""
    await blind._follow_task
    assert not blind.is_opening
    assert not blind.is_closing


def event(command_class: int, value_id: str) -> dict:
    """Create a value updated event."""
    return {
        "value": SimpleNamespace(
            command_class=command_class, value_id=value_id, property_="currentValue"
        )
    }


def test_partial_and_full_moves(monkeypatch: pytest.MonkeyPatch) -> None:
    """Moves send one target and end at the requested position."""

    async def scenario(blind, switch) -> None:
        await blind.async_set_cover_position(position=50)
        assert blind.is_opening
        await settle(blind)
        assert blind.current_cover_position == 49
        await blind.async_open_cover()
        await settle(blind)
        assert blind.current_cover_position == 100
        await blind.async_close_cover()
        await settle(blind)
        assert blind.is_closed
        assert switch.sent == [
            ("targetValue", 11),
            ("targetValue", 99),
            ("targetValue", 0),
        ]

    run(monkeypatch, 0, scenario)


def test_reversing_stops_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """The switch only stops when it gets the other direction while moving."""

    async def scenario(blind, switch) -> None:
        await blind.async_open_cover()
        await blind.async_close_cover()
        assert switch.sent[1:] == [("Up", False), ("targetValue", 0)]
        await settle(blind)
        assert blind.is_closed

    run(monkeypatch, 0, scenario)


def test_wall_press(monkeypatch: pytest.MonkeyPatch) -> None:
    """A relay report makes the blind check the counter without sending commands."""

    async def scenario(blind, switch) -> None:
        switch.target = 0
        blind._node_value_updated(event(37, "relay"))
        await settle(blind)
        assert blind.is_closed
        assert switch.sent == []

    run(monkeypatch, 99, scenario)


def test_other_blind_does_not_trigger_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reading one blind must not make the others on the switch read forever."""

    async def scenario(blind, switch) -> None:
        blind._node_value_updated(event(38, "other blind"))
        assert blind._follow_task is None

    run(monkeypatch, 99, scenario)


def test_unreachable_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Failures are reported, and reading stops after a few attempts."""

    async def scenario(blind, switch) -> None:
        switch.fail = True
        with pytest.raises(HomeAssistantError):
            await blind.async_open_cover()
        assert switch.sent == []
        await blind._follow_task
        assert switch.reads == 1 + cover.MAX_FAILED_READINGS

    run(monkeypatch, 0, scenario)
