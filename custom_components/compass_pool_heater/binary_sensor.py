"""Binary sensors for Compass Pool Heater: real run status reported by the unit."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import HeaterState
from .const import CONF_THERMOSTAT_KEY, DOMAIN
from .coordinator import CompassCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: CompassCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    key = entry.data[CONF_THERMOSTAT_KEY]
    async_add_entities([
        CompassRunSensor(
            coordinator, key, attr="compressor_running", name="Compressor",
            unique_suffix="compressor_running", icon="mdi:heat-pump",
            device_class=BinarySensorDeviceClass.RUNNING,
        ),
        CompassRunSensor(
            coordinator, key, attr="call_for_heat", name="Call for Heat",
            unique_suffix="call_for_heat", icon="mdi:fire-circle", device_class=None,
        ),
    ])


class CompassRunSensor(CoordinatorEntity[CompassCoordinator], BinarySensorEntity):
    """On/off status read straight from the heater (unknown if the unit does not report it)."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: CompassCoordinator,
        key: str,
        *,
        attr: str,
        name: str,
        unique_suffix: str,
        icon: str,
        device_class: BinarySensorDeviceClass | None,
    ) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_name_str = attr
        self._attr_unique_id = f"compass_{key}_{unique_suffix}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_device_class = device_class

    @property
    def _state(self) -> HeaterState | None:
        return self.coordinator.data

    @property
    def device_info(self) -> dict[str, Any]:
        return {
            "identifiers": {(DOMAIN, self._key)},
            "name": self._state.name if self._state else "Compass Pool Heater",
            "manufacturer": "Gulfstream / ICM Controls",
            "model": "Compass WiFi Heat Pump",
        }

    @property
    def is_on(self) -> bool | None:
        if self._state is None:
            return None
        return getattr(self._state, self._attr_name_str)
