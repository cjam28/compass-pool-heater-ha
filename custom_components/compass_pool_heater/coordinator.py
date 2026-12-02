"""DataUpdateCoordinator for Compass Pool Heater."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import CompassApi, CompassApiError, HeaterState
from .const import DEFAULT_SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)

COMMAND_REFRESH_DELAY = 3
MAX_FAILED_POLLS = 4


class CompassCoordinator(DataUpdateCoordinator[HeaterState]):
    """Shared data coordinator that polls the heater API once per interval."""

    def __init__(
        self, hass: HomeAssistant, api: CompassApi, scan_interval: int = DEFAULT_SCAN_INTERVAL
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="Compass Pool Heater",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.api = api
        self._failed_polls = 0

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
        return data

    async def async_refresh_after_command(self) -> None:
        """Wait for the cloud API to propagate, then refresh."""
        await asyncio.sleep(COMMAND_REFRESH_DELAY)
        await self.async_request_refresh()
