"""Support for Z-Wave controls using the number platform."""

from __future__ import annotations

from zwave_js_server.client import Client as ZwaveClient

from homeassistant.components.number import (
    DOMAIN as NUMBER_DOMAIN,
    NumberEntity,
    NumberMode,
    RestoreNumber,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DATA_CLIENT, DATA_UNSUBSCRIBE, DOMAIN
from .discovery import ZwaveDiscoveryInfo
from .entity import ZWaveBaseEntity
from .helpers import async_get_travel_times
from .timed_blind import MAX_TRAVEL_TIME, MIN_TRAVEL_TIME, TravelTimes


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Z-Wave Number entity from Config Entry."""
    client: ZwaveClient = hass.data[DOMAIN][config_entry.entry_id][DATA_CLIENT]

    @callback
    def async_add_number(info: ZwaveDiscoveryInfo) -> None:
        """Add Z-Wave number entity."""
        entities: list[ZWaveBaseEntity] = []
        if info.platform_hint == "timed_blind":
            entities.extend(
                TravelTimeNumber(config_entry, client, info, key)
                for key in ("open_time", "close_time")
            )
        else:
            entities.append(ZwaveNumberEntity(config_entry, client, info))
        async_add_entities(entities)

    hass.data[DOMAIN][config_entry.entry_id][DATA_UNSUBSCRIBE].append(
        async_dispatcher_connect(
            hass,
            f"{DOMAIN}_{config_entry.entry_id}_add_{NUMBER_DOMAIN}",
            async_add_number,
        )
    )


class ZwaveNumberEntity(ZWaveBaseEntity, NumberEntity):
    """Representation of a Z-Wave number entity."""

    def __init__(
        self, config_entry: ConfigEntry, client: ZwaveClient, info: ZwaveDiscoveryInfo
    ) -> None:
        """Initialize a ZwaveNumberEntity entity."""
        super().__init__(config_entry, client, info)
        if self.info.primary_value.metadata.writeable:
            self._target_value = self.info.primary_value
        else:
            self._target_value = self.get_zwave_value("targetValue")

        # Entity class attributes
        self._attr_name = self.generate_name(
            include_value_name=True, alternate_value_name=info.platform_hint
        )

    @property
    def native_min_value(self) -> float:
        """Return the minimum value."""
        if self.info.primary_value.metadata.min is None:
            return 0
        return float(self.info.primary_value.metadata.min)

    @property
    def native_max_value(self) -> float:
        """Return the maximum value."""
        if self.info.primary_value.metadata.max is None:
            return 255
        return float(self.info.primary_value.metadata.max)

    @property
    def native_value(self) -> float | None:
        """Return the entity value."""
        if self.info.primary_value.value is None:
            return None
        return float(self.info.primary_value.value)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit of measurement of this entity, if any."""
        if self.info.primary_value.metadata.unit is None:
            return None
        return str(self.info.primary_value.metadata.unit)

    async def async_set_native_value(self, value: float) -> None:
        """Set new value."""
        await self.info.node.async_set_value(self._target_value, value)


class TravelTimeNumber(ZWaveBaseEntity, RestoreNumber):
    """How long a timed blind takes to open or close, used to work out its position."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = MIN_TRAVEL_TIME
    _attr_native_max_value = MAX_TRAVEL_TIME
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS

    def __init__(
        self,
        config_entry: ConfigEntry,
        client: ZwaveClient,
        info: ZwaveDiscoveryInfo,
        key: str,
    ) -> None:
        """Initialize a TravelTimeNumber entity."""
        super().__init__(config_entry, client, info)
        self._key = key
        self._times = TravelTimes()
        self._attr_unique_id = f"{self._attr_unique_id}.{key}"
        self._attr_name = self.generate_name(
            include_value_name=True,
            alternate_value_name=key.replace("_", " ").capitalize(),
        )

    async def async_added_to_hass(self) -> None:
        """Restore the saved travel time."""
        await super().async_added_to_hass()
        self._times = async_get_travel_times(
            self.hass, self.config_entry, self.info.primary_value
        )
        if (
            (data := await self.async_get_last_number_data())
            and data.native_value is not None
            and MIN_TRAVEL_TIME <= data.native_value <= MAX_TRAVEL_TIME
        ):
            setattr(self._times, self._key, float(data.native_value))
        self._attr_native_value = getattr(self._times, self._key)

    async def async_set_native_value(self, value: float) -> None:
        """Change the travel time."""
        setattr(self._times, self._key, value)
        self._attr_native_value = value
        self.async_write_ha_state()
