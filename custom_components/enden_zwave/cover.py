"""Support for Z-Wave cover devices."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from zwave_js_server.client import Client as ZwaveClient
from zwave_js_server.const import CommandClass
from zwave_js_server.exceptions import BaseZwaveJSServerError
from zwave_js_server.model.value import Value as ZwaveValue

from homeassistant.components.cover import (
    ATTR_POSITION,
    DOMAIN as COVER_DOMAIN,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoredExtraData, RestoreEntity

from .const import DATA_CLIENT, DATA_UNSUBSCRIBE, DOMAIN
from .discovery import ZwaveDiscoveryInfo
from .entity import EVENT_VALUE_UPDATED, ZWaveBaseEntity
from .helpers import async_get_travel_times
from .timed_blind import TimedBlindTracker

LOGGER = logging.getLogger(__name__)

BARRIER_TARGET_CLOSE = 0
BARRIER_TARGET_OPEN = 255

BARRIER_STATE_CLOSED = 0
BARRIER_STATE_CLOSING = 252
BARRIER_STATE_STOPPED = 253
BARRIER_STATE_OPENING = 254
BARRIER_STATE_OPEN = 255

# Timed blinds: seconds between readings while the motor may be running
POLL_INTERVAL = 1.0
# Equal readings in a row before the motor is considered stopped
SETTLED_READINGS = 3
MAX_FAILED_READINGS = 5
# A full run takes about 62 seconds
MAX_READINGS = 90
# The switch needs a moment to stop before it accepts the next move
STOP_DELAY = 1.0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Z-Wave Cover from Config Entry."""
    client: ZwaveClient = hass.data[DOMAIN][config_entry.entry_id][DATA_CLIENT]

    @callback
    def async_add_cover(info: ZwaveDiscoveryInfo) -> None:
        """Add Z-Wave cover."""
        entities: list[ZWaveBaseEntity] = []
        if info.platform_hint == "motorized_barrier":
            entities.append(ZwaveMotorizedBarrier(config_entry, client, info))
        elif info.platform_hint == "timed_blind":
            entities.append(ZWaveTimedBlind(config_entry, client, info))
        else:
            entities.append(ZWaveCover(config_entry, client, info))
        async_add_entities(entities)

    hass.data[DOMAIN][config_entry.entry_id][DATA_UNSUBSCRIBE].append(
        async_dispatcher_connect(
            hass,
            f"{DOMAIN}_{config_entry.entry_id}_add_{COVER_DOMAIN}",
            async_add_cover,
        )
    )


def percent_to_zwave_position(value: int) -> int:
    """Convert position in 0-100 scale to 0-99 scale.

    `value` -- (int) Position byte value from 0-100.
    """
    if value > 0:
        return max(1, round((value / 100) * 99))
    return 0


class ZWaveCover(ZWaveBaseEntity, CoverEntity):
    """Representation of a Z-Wave Cover device."""

    def __init__(
        self,
        config_entry: ConfigEntry,
        client: ZwaveClient,
        info: ZwaveDiscoveryInfo,
    ) -> None:
        """Initialize a ZWaveCover entity."""
        super().__init__(config_entry, client, info)

        # Entity class attributes
        self._attr_device_class = CoverDeviceClass.WINDOW
        if self.info.platform_hint == "window_shutter":
            self._attr_device_class = CoverDeviceClass.SHUTTER
        if self.info.platform_hint == "window_blind":
            self._attr_device_class = CoverDeviceClass.BLIND

    @property
    def is_closed(self) -> bool | None:
        """Return true if cover is closed."""
        if self.info.primary_value.value is None:
            # guard missing value
            return None
        return bool(self.info.primary_value.value == 0)

    @property
    def current_cover_position(self) -> int | None:
        """Return the current position of cover where 0 means closed and 100 is fully open."""
        if self.info.primary_value.value is None:
            # guard missing value
            return None
        return round((self.info.primary_value.value / 99) * 100)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Move the cover to a specific position."""
        target_value = self.get_zwave_value("targetValue")
        await self.info.node.async_set_value(
            target_value, percent_to_zwave_position(kwargs[ATTR_POSITION])
        )

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the cover."""
        target_value = self.get_zwave_value("targetValue")
        await self.info.node.async_set_value(target_value, 99)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close cover."""
        target_value = self.get_zwave_value("targetValue")
        await self.info.node.async_set_value(target_value, 0)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop cover."""
        target_value = self.get_zwave_value("Open") or self.get_zwave_value("Up")
        if target_value:
            await self.info.node.async_set_value(target_value, False)
        target_value = self.get_zwave_value("Close") or self.get_zwave_value("Down")
        if target_value:
            await self.info.node.async_set_value(target_value, False)


class ZwaveMotorizedBarrier(ZWaveBaseEntity, CoverEntity):
    """Representation of a Z-Wave motorized barrier device."""

    _attr_supported_features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE
    _attr_device_class = CoverDeviceClass.GARAGE

    def __init__(
        self,
        config_entry: ConfigEntry,
        client: ZwaveClient,
        info: ZwaveDiscoveryInfo,
    ) -> None:
        """Initialize a ZwaveMotorizedBarrier entity."""
        super().__init__(config_entry, client, info)
        self._target_state: ZwaveValue = self.get_zwave_value(
            "targetState", add_to_watched_value_ids=False
        )

    @property
    def is_opening(self) -> bool | None:
        """Return if the cover is opening or not."""
        if self.info.primary_value.value is None:
            return None
        return bool(self.info.primary_value.value == BARRIER_STATE_OPENING)

    @property
    def is_closing(self) -> bool | None:
        """Return if the cover is closing or not."""
        if self.info.primary_value.value is None:
            return None
        return bool(self.info.primary_value.value == BARRIER_STATE_CLOSING)

    @property
    def is_closed(self) -> bool | None:
        """Return if the cover is closed or not."""
        if self.info.primary_value.value is None:
            return None
        # If a barrier is in the stopped state, the only way to proceed is by
        # issuing an open cover command. Return None in this case which
        # produces an unknown state and allows it to be resolved with an open
        # command.
        if self.info.primary_value.value == BARRIER_STATE_STOPPED:
            return None

        return bool(self.info.primary_value.value == BARRIER_STATE_CLOSED)

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the garage door."""
        await self.info.node.async_set_value(self._target_state, BARRIER_TARGET_OPEN)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close the garage door."""
        await self.info.node.async_set_value(self._target_state, BARRIER_TARGET_CLOSE)


class ZWaveTimedBlind(ZWaveBaseEntity, CoverEntity, RestoreEntity):
    """Representation of a blind that is driven by a timer in the wall switch.

    See timed_blind.py for how the position is worked out. Only direct readings of
    the switch are used: Z-Wave JS updates the current value to the target as soon as
    a command is sent, and the switch itself only reports after the timer ended.
    """

    _attr_device_class = CoverDeviceClass.SHUTTER
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(
        self,
        config_entry: ConfigEntry,
        client: ZwaveClient,
        info: ZwaveDiscoveryInfo,
    ) -> None:
        """Initialize a ZWaveTimedBlind entity."""
        super().__init__(config_entry, client, info)
        # The position is calculated, so keep all buttons usable at the ends
        self._attr_assumed_state = True
        self._tracker: TimedBlindTracker | None = None
        # 1 while the counter goes up, -1 while it goes down, 0 when stopped
        self._direction = 0
        self._command_lock = asyncio.Lock()
        self._follow_task: asyncio.Task[None] | None = None

    async def async_added_to_hass(self) -> None:
        """Restore the position and start listening for movement."""
        await super().async_added_to_hass()
        self._tracker = TimedBlindTracker(
            async_get_travel_times(
                self.hass, self.config_entry, self.info.primary_value
            )
        )
        if extra := await self.async_get_last_extra_data():
            data = extra.as_dict()
            if data.get("counter") is not None and data.get("position") is not None:
                self._tracker.restore(data["counter"], data["position"])
        self.async_on_remove(
            self.info.node.on(EVENT_VALUE_UPDATED, self._node_value_updated)
        )
        self.async_on_remove(self._stop_following)
        self._start_following()

    @property
    def extra_restore_state_data(self) -> RestoredExtraData:
        """Return the counter and position to continue from after a restart."""
        return RestoredExtraData(
            {
                "counter": self._tracker.counter if self._tracker else None,
                "position": self._tracker.position if self._tracker else None,
            }
        )

    @property
    def current_cover_position(self) -> int | None:
        """Return the calculated position, 0 is closed and 100 is open."""
        if self._tracker is None or self._tracker.position is None:
            return None
        return round(self._tracker.position)

    @property
    def is_closed(self) -> bool | None:
        """Return true if the blind is closed."""
        if (position := self.current_cover_position) is None:
            return None
        return position == 0

    @property
    def is_opening(self) -> bool:
        """Return true if the blind is opening."""
        return self._direction > 0 and self.current_cover_position != 100

    @property
    def is_closing(self) -> bool:
        """Return true if the blind is closing."""
        return self._direction < 0 and self.current_cover_position != 0

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the blind."""
        await self._async_move(100)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close the blind."""
        await self._async_move(0)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Move the blind to a position."""
        await self._async_move(kwargs[ATTR_POSITION])

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop the blind."""
        async with self._command_lock:
            self._stop_following()
            try:
                await self._async_send("Up", False)
            finally:
                self._start_following()

    async def _async_move(self, position: int) -> None:
        """Move the blind to a position between 0 and 100."""
        async with self._command_lock:
            was_moving = self._direction != 0
            self._stop_following()
            target: int | None = None
            try:
                moved = await self._async_read_counter()
                if was_moving or moved:
                    # A new target in the other direction only stops the motor
                    await self._async_send("Up", False)
                    await asyncio.sleep(STOP_DELAY)
                    await self._async_read_counter()
                target = self._tracker.counter_target(position)
                counter = self._tracker.counter
                if target != counter:
                    await self._async_send("targetValue", target)
                    self._direction = 1 if target > counter else -1
                else:
                    self._direction = 0
            finally:
                self._start_following(target)
                self.async_write_ha_state()

    async def _async_send(self, property_: str, value: Any) -> None:
        """Send a value to the blind's channel."""
        zwave_value = self.get_zwave_value(property_, add_to_watched_value_ids=False)
        if zwave_value is None:
            raise HomeAssistantError(f"{self.entity_id} has no {property_} value")
        try:
            success = await self.info.node.async_set_value(zwave_value, value)
        except BaseZwaveJSServerError as err:
            raise HomeAssistantError(
                f"Could not send {property_} to {self.entity_id}: {err}"
            ) from err
        if success is False:
            raise HomeAssistantError(f"{self.entity_id} did not accept {property_}")

    async def _async_read_counter(self) -> int:
        """Ask the switch for its counter and return how far it moved."""
        try:
            result = await self.info.node.async_send_command(
                "poll_value",
                valueId=self.info.primary_value.data,
                require_schema=1,
                wait_for_result=True,
            )
        except BaseZwaveJSServerError as err:
            raise HomeAssistantError(f"Could not read {self.entity_id}: {err}") from err
        counter = (result or {}).get("value")
        if not isinstance(counter, int) or not 0 <= counter <= 99:
            raise HomeAssistantError(f"{self.entity_id} did not report its counter")
        return self._tracker.update(counter)

    @callback
    def _node_value_updated(self, event_data: dict) -> None:
        """Check the blind when the switch reports that something happened.

        A press on the wall makes the switch report its relay channels right away, but
        not the blind channel that started moving. Reports of other blind channels are
        ignored, as those are also caused by reading them.
        """
        value = event_data["value"]
        if (
            self._command_lock.locked()
            or (self._follow_task and not self._follow_task.done())
            or value.property_ != "currentValue"
        ):
            return
        if (
            value.command_class == CommandClass.SWITCH_BINARY
            or value.value_id == self.info.primary_value.value_id
        ):
            self._start_following()

    @callback
    def _start_following(self, target: int | None = None) -> None:
        """Read the counter until the motor stopped."""
        self._stop_following()
        self._follow_task = self.config_entry.async_create_background_task(
            self.hass, self._async_follow(target), f"{self.entity_id} follow movement"
        )

    @callback
    def _stop_following(self) -> None:
        """Stop reading the counter."""
        if self._follow_task:
            self._follow_task.cancel()
            self._follow_task = None

    async def _async_follow(self, target: int | None) -> None:
        """Read the counter until it reached the target or stopped changing."""
        settled = failed = 0
        for _ in range(MAX_READINGS):
            await asyncio.sleep(POLL_INTERVAL)
            try:
                moved = await self._async_read_counter()
            except HomeAssistantError as err:
                LOGGER.debug("%s", err)
                failed += 1
                if failed >= MAX_FAILED_READINGS:
                    break
                continue
            failed = 0
            if moved:
                settled = 0
                self._direction = 1 if moved > 0 else -1
            else:
                settled += 1
            if settled >= SETTLED_READINGS or self._tracker.counter == target:
                break
            self.async_write_ha_state()
        self._direction = 0
        self.async_write_ha_state()
