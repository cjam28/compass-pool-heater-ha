"""DataUpdateCoordinator for Compass Pool Heater."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import logging
from datetime import timedelta
import time
from typing import Any

from homeassistant.components.persistent_notification import async_create
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CompassApi, CompassApiError, HeaterState
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN, MODE_POOL, MODE_POOL_HEAT_COOL

_LOGGER = logging.getLogger(__name__)

COMMAND_REFRESH_DELAY = 3
MAX_FAILED_POLLS = 4
# After a write, the cloud keeps returning the old value for a while (seconds, sometimes longer). Until it
# reports the written value, or this many seconds pass, polls show the written value instead of bouncing back.
PENDING_HOLD_SECONDS = 90
HEAT_ONLY_ENFORCE_INTERVAL = 60


class CompassCoordinator(DataUpdateCoordinator[HeaterState]):
    """Shared data coordinator that polls the heater API once per interval."""

    def __init__(
        self,
        hass: HomeAssistant,
        api: CompassApi,
        scan_interval: int = DEFAULT_SCAN_INTERVAL,
        heat_only: bool = False,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="Compass Pool Heater",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.api = api
        self.heat_only = heat_only
        self._failed_polls = 0
        self._pending: dict[str, tuple[Any, float]] = {}
        self._last_enforce = 0.0

    def expect(self, **values: Any) -> None:
        """Record values just written to the heater and show them at once."""
        expires = time.monotonic() + PENDING_HOLD_SECONDS
        for attr, value in values.items():
            self._pending[attr] = (value, expires)
        if self.data is not None:
            self.async_set_updated_data(replace(self.data, **values))

    def _apply_pending(self, data: HeaterState) -> HeaterState:
        now = time.monotonic()
        held: dict[str, Any] = {}
        for attr, (value, expires) in list(self._pending.items()):
            if getattr(data, attr) == value or now >= expires:
                del self._pending[attr]
            else:
                held[attr] = value
        return replace(data, **held) if held else data

    async def _async_update_data(self) -> HeaterState:
        # The Compass cloud API returns occasional 500/504s. Keep the last good reading for up to
        # MAX_FAILED_POLLS consecutive failures so one bad poll does not mark every entity unavailable.
        try:
            data = await self.api.get_state()
        except CompassApiError as err:
            self._failed_polls += 1
            if self.data is not None and self._failed_polls <= MAX_FAILED_POLLS:
                _LOGGER.debug(
                    "Heater API poll failed (%s of %s tolerated), keeping last reading: %s",
                    self._failed_polls, MAX_FAILED_POLLS, err,
                )
                return self.data
            raise UpdateFailed(f"Error communicating with heater API: {err}") from err
        self._failed_polls = 0
        data = self._apply_pending(data)
        if self.heat_only and (
            data.pool_cool or data.pool_heat_cool or data.mode == MODE_POOL_HEAT_COOL
        ):
            now = time.monotonic()
            if now - self._last_enforce >= HEAT_ONLY_ENFORCE_INTERVAL:
                self._last_enforce = now
                self.hass.async_create_task(self._enforce_heat_only(data))
        return data

    async def _enforce_heat_only(self, data: HeaterState) -> None:
        """Heat-only unit: a cooling mode was enabled at the panel or in the app. Put it back."""
        _LOGGER.warning(
            "Heat-only heater reported a cooling setting (mode=%s, Pool Cool=%s, Pool Heat/Cool=%s); "
            "turning it off",
            data.mode, data.pool_cool, data.pool_heat_cool,
        )
        try:
            if data.pool_cool or data.pool_heat_cool:
                await self.api.set_fields({"DF1": 0, "DF2": 0})
            if data.mode == MODE_POOL_HEAT_COOL:
                await self.api.set_state(
                    pool_setpoint=data.pool_setpoint,
                    spa_setpoint=data.spa_setpoint,
                    mode=MODE_POOL,
                )
        except CompassApiError as err:
            _LOGGER.error("Could not switch the heater back to Pool Heat: %s", err)
            return
        values: dict[str, Any] = {"pool_cool": False, "pool_heat_cool": False}
        if data.mode == MODE_POOL_HEAT_COOL:
            values["mode"] = MODE_POOL
        self.expect(**values)
        async_create(
            self.hass,
            (
                "A cooling mode (Pool Cool or Pool Heat/Cool) was enabled on the heater panel or in the "
                "Compass app. This heater is set up as heat-only, so both cooling settings were turned off "
                "again (and the mode put back to Pool Heat if it had changed to Pool Heat/Cool)."
            ),
            title="Compass Pool Heater: cooling mode blocked",
            notification_id=f"{DOMAIN}_heat_only_enforced",
        )

    async def async_refresh_after_command(self) -> None:
        """Wait for the cloud API to propagate, then refresh."""
        await asyncio.sleep(COMMAND_REFRESH_DELAY)
        await self.async_request_refresh()
