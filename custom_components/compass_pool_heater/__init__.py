"""Compass Pool Heater integration for Home Assistant.

Controls Gulfstream, Aqua Comfort, Built Right, and other ICM Controls-based
pool heat pumps via the captouchwifi.com cloud API.
"""

from __future__ import annotations

import logging
from pathlib import Path
import shutil

from homeassistant.components.persistent_notification import async_create
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import CompassApi
from .const import (
    CONF_HEAT_ONLY,
    CONF_SCAN_INTERVAL,
    CONF_THERMOSTAT_KEY,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .coordinator import CompassCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Entities that only make sense on a unit that can cool; removed while the Heat-only option is on.
COOLING_ENTITY_SUFFIXES = {
    Platform.SWITCH: ("pool_cool", "pool_heat_cool"),
    Platform.NUMBER: ("pool_heat_cool_deadband",),
}

BLUEPRINT_FILENAMES = [
    "pump_coordination.yaml",
    "pool_smart_schedule.yaml",
]
BLUEPRINT_DIR = "compass_pool_heater"


def _install_blueprints(hass: HomeAssistant) -> None:
    """Copy bundled blueprints into the HA blueprints directory."""
    source_dir = Path(__file__).parent / "blueprints"
    dest_dir = Path(hass.config.path("blueprints", "automation", BLUEPRINT_DIR))
    installed: list[str] = []

    for filename in BLUEPRINT_FILENAMES:
        source = source_dir / filename
        if not source.is_file():
            continue

        dest = dest_dir / filename
        if dest.is_file() and source.read_bytes() == dest.read_bytes():
            continue

        action = "Updating" if dest.is_file() else "Installing"
        _LOGGER.info("%s Compass pool heater blueprint: %s", action, filename)

        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        installed.append(filename)

    if installed:
        names = ", ".join(f.replace(".yaml", "").replace("_", " ").title() for f in installed)
        async_create(
            hass,
            (
                f"The **Compass Pool Heater** integration installed or updated "
                f"automation blueprints: **{names}**.\n\n"
                "Go to **Settings → Automations & Scenes → Blueprints** to create "
                "automations from them."
            ),
            title="Compass Pool Heater – Blueprints Updated",
            notification_id=f"{DOMAIN}_blueprint_installed",
        )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Compass Pool Heater from a config entry."""
    session = async_get_clientsession(hass)
    api = CompassApi(
        thermostat_key=entry.data[CONF_THERMOSTAT_KEY],
        token=entry.data[CONF_TOKEN],
        session=session,
    )

    scan_interval = entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    heat_only = entry.options.get(CONF_HEAT_ONLY, False)
    coordinator = CompassCoordinator(hass, api, scan_interval, heat_only=heat_only)
    await coordinator.async_config_entry_first_refresh()

    if heat_only:
        registry = er.async_get(hass)
        key = entry.data[CONF_THERMOSTAT_KEY]
        for platform, suffixes in COOLING_ENTITY_SUFFIXES.items():
            for suffix in suffixes:
                entity_id = registry.async_get_entity_id(platform, DOMAIN, f"compass_{key}_{suffix}")
                if entity_id:
                    registry.async_remove(entity_id)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = {
        "api": api,
        "coordinator": coordinator,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    await hass.async_add_executor_job(_install_blueprints, hass)

    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Options changed (Heat-only): reload so entities are added or removed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok
