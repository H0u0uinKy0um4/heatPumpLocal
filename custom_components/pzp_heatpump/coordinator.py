from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import PzpApiError, PzpAuthError, PzpHeatPumpApi
from .const import DEFAULT_NAME, DEFAULT_SCAN_INTERVAL, DOMAIN, EXTRA_HIDDEN_DATAPOINTS

_LOGGER = logging.getLogger(__name__)


class PzpCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls the PZP heat pump local API."""

    def __init__(
        self,
        hass: HomeAssistant,
        api: PzpHeatPumpApi,
        device_id: str,
        device_name: str | None = None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=DEFAULT_SCAN_INTERVAL),
        )
        self.api = api
        self.device_id = device_id
        self.device_name = device_name or DEFAULT_NAME
        self.devices: list[dict[str, Any]] = []
        self.datapoints: dict[str, dict[str, Any]] = {}  # key = DatapointConfigId
        self._structure_loaded = False

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            if not self._structure_loaded:
                await self._load_structure()
            else:
                await self._refresh_values()
            return self.datapoints
        except PzpAuthError as err:
            self._structure_loaded = False
            self.devices = []
            raise UpdateFailed(f"Authentication failed: {err}") from err
        except PzpApiError as err:
            # On API error, try re-login next time by forcing structure reload? No, just fail.
            raise UpdateFailed(f"API error: {err}") from err

    async def _load_structure(self) -> None:
        """Login, discover devices, walk menus, collect datapoint configs + initial values."""
        await self.api.login()
        self.devices = await self.api.async_get_devices()

        all_dps: list[dict[str, Any]] = []
        seen: set[str] = set()

        # Walk selected device first, then other devices (system modules, IFM)
        device_ids: list[str] = [self.device_id]
        for dev in self.devices:
            dev_id = dev.get("DeviceId")
            if dev_id and dev_id not in device_ids:
                device_ids.append(dev_id)

        for dev_id in device_ids:
            try:
                dps = await self.api.async_get_all_datapoints(dev_id)
            except PzpApiError as err:
                _LOGGER.debug("Skipping device %s during discovery: %s", dev_id, err)
                continue
            for dp in dps:
                cfg_id = dp["config"].get("DatapointConfigId")
                if cfg_id and cfg_id not in seen:
                    seen.add(cfg_id)
                    all_dps.append(dp)

        # Hidden link datapoints are not returned by any menu bundle; fetch
        # their configs explicitly so allowlisted ones can be exposed.
        extra_refs = [
            {"DatapointConfigId": cfg_id, "DeviceId": self.device_id}
            for cfg_id in EXTRA_HIDDEN_DATAPOINTS.values()
            if cfg_id not in seen
        ]
        if extra_refs:
            try:
                extra_cfgs = await self.api.async_get_configs_by_values(extra_refs)
                extra_values = await self.api.async_read_values(extra_refs)
                value_by_id = {v.get("DatapointConfigId"): v for v in extra_values}
                for cfg in extra_cfgs:
                    cfg_id = cfg.get("DatapointConfigId")
                    if cfg_id and cfg_id not in seen:
                        seen.add(cfg_id)
                        all_dps.append(
                            {
                                "config": cfg,
                                "value": value_by_id.get(cfg_id),
                                "menu_entry_id": cfg.get("MenuEntryId"),
                                "menu_name": "Hidden config",
                            }
                        )
            except PzpApiError as err:
                _LOGGER.debug("Could not load hidden datapoints: %s", err)

        self.datapoints = {
            dp["config"]["DatapointConfigId"]: dp
            for dp in all_dps
            if dp.get("config", {}).get("DatapointConfigId")
        }
        self._structure_loaded = True
        _LOGGER.info("PZP heat pump: discovered %s datapoints across %s devices", len(self.datapoints), len(device_ids))

    async def _refresh_values(self) -> None:
        """Refresh only values for already-known datapoints."""
        refs: list[dict[str, str]] = []
        for dp in self.datapoints.values():
            cfg = dp["config"]
            val = dp.get("value") or {}
            dev_id = val.get("DeviceId") or self.device_id
            refs.append({"DeviceId": dev_id, "DatapointConfigId": cfg["DatapointConfigId"]})

        batch_size = 100
        value_map: dict[str, dict[str, Any]] = {}
        for i in range(0, len(refs), batch_size):
            batch = refs[i : i + batch_size]
            try:
                values = await self.api.async_read_values(batch)
            except PzpApiError:
                # try one re-login then retry this batch once
                await self.api.login()
                values = await self.api.async_read_values(batch)
            for v in values:
                key = v.get("DatapointConfigId")
                if key:
                    value_map[key] = v

        for cfg_id, dp in self.datapoints.items():
            if cfg_id in value_map:
                dp["value"] = value_map[cfg_id]

    def heatpump_device(self) -> dict[str, Any] | None:
        """Return the selected heat pump, the single Home Assistant device."""
        return next((d for d in self.devices if d.get("DeviceId") == self.device_id), None)

    def device_info(self) -> DeviceInfo:
        """One device for the config entry. Every entity belongs to it."""
        dev = self.heatpump_device() or {}
        model = dev.get("DeviceType")
        return DeviceInfo(
            identifiers={(DOMAIN, self.device_id)},
            name=self.device_name or dev.get("Name") or DEFAULT_NAME,
            manufacturer="PZP",
            model=str(model) if model is not None else None,
            sw_version=dev.get("SoftwareVersion"),
            serial_number=dev.get("Serial"),
        )
