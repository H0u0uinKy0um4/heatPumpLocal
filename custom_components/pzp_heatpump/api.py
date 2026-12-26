from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from .const import DESTINATION_ID

_LOGGER = logging.getLogger(__name__)


class PzpAuthError(Exception):
    """Authentication failed."""


class PzpApiError(Exception):
    """API request failed."""


# Datapoint type -> .NET type string (needed for WriteValues)
_DP_VALUE_TYPES: dict[int, str] = {
    0: "BMS.Shared.DatapointCore.DatapointValue`1[[System.Int32, mscorlib]], BMS.Shared",
    1: "BMS.Shared.DatapointCore.DatapointValue`1[[System.Single, mscorlib]], BMS.Shared",
    2: "BMS.Shared.DatapointCore.DatapointValue`1[[System.Boolean, mscorlib]], BMS.Shared",
    3: "BMS.Shared.DatapointCore.DatapointValue`1[[System.String, mscorlib]], BMS.Shared",
    4: "BMS.Shared.DatapointCore.DatapointValue`1[[System.DateTime, mscorlib]], BMS.Shared",
    5: "BMS.Shared.DatapointCore.DatapointValue`1[[BMS.Shared.Model.System.Curve2d, BMS.Shared]], BMS.Shared",
}


class PzpHeatPumpApi:
    """Client for the PZP/Kermi x-center local IFM web API."""

    def __init__(
        self,
        host: str,
        password: str,
        user_id: str = "",
    ) -> None:
        self._host = host.strip().rstrip("/")
        if not self._host.startswith("http"):
            self._host = f"http://{self._host}"
        self._password = password
        self._user_id = user_id
        # Own session: the controller sets an XCenter cookie, and aiohttp
        # refuses cookies for raw IP hosts unless the jar is marked unsafe.
        # The shared HA session also has cookies disabled.
        self._session: aiohttp.ClientSession | None = None
        self._dest = DESTINATION_ID

    @property
    def host(self) -> str:
        return self._host

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    def _url(self, path: str, *, add_dest: bool = True) -> str:
        path = path.lstrip("/")
        base = f"{self._host}/api/{path}"
        if add_dest:
            base = f"{base}/{self._dest}"
        return base

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        add_dest: bool = True,
        retry_auth: bool = True,
    ) -> Any:
        session = await self._ensure_session()
        url = self._url(path, add_dest=add_dest)
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json;charset=UTF-8",
        }
        try:
            async with session.request(
                method,
                url,
                json=json_body,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                text = await resp.text()
                if resp.status in (401, 403) and retry_auth and path != "Security/Login":
                    await self.login()
                    return await self._request(
                        method,
                        path,
                        json_body=json_body,
                        add_dest=add_dest,
                        retry_auth=False,
                    )
                if resp.status != 200:
                    raise PzpApiError(f"HTTP {resp.status} for {path}: {text[:200]}")
                if "application/json" not in resp.content_type:
                    if retry_auth and path != "Security/Login":
                        await self.login()
                        return await self._request(
                            method,
                            path,
                            json_body=json_body,
                            add_dest=add_dest,
                            retry_auth=False,
                        )
                    raise PzpApiError(f"Non-JSON response for {path}")
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise PzpApiError(f"Error calling {path}: {err}") from err

        if isinstance(data, dict) and data.get("StatusCode", 0) not in (0, None):
            msg = data.get("DisplayText") or data.get("DetailedText") or str(data.get("StatusCode"))
            if retry_auth and path != "Security/Login":
                await self.login()
                return await self._request(
                    method,
                    path,
                    json_body=json_body,
                    add_dest=add_dest,
                    retry_auth=False,
                )
            raise PzpApiError(f"API error {path}: {msg}")
        return data

    async def login(self) -> None:
        session = await self._ensure_session()
        session.cookie_jar.clear()
        data = await self._request(
            "POST",
            "Security/Login",
            json_body={"Password": self._password, "UserId": self._user_id},
            add_dest=False,
            retry_auth=False,
        )
        if not isinstance(data, dict) or not (data.get("isValid") or data.get("IsValid")):
            raise PzpAuthError("Invalid password or login rejected")
        _LOGGER.debug("Logged in to PZP heat pump at %s", self._host)

    async def async_get_devices(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "Device/GetAllDevices")
        return list((data or {}).get("ResponseData") or [])

    async def async_get_child_menu_entries(
        self, device_id: str, parent_menu_entry_id: str = "00000000-0000-0000-0000-000000000000"
    ) -> list[dict[str, Any]]:
        data = await self._request(
            "POST",
            "Menu/GetChildEntries",
            json_body={"DeviceId": device_id, "ParentMenuEntryId": parent_menu_entry_id},
        )
        rd = (data or {}).get("ResponseData") or {}
        return list(rd.get("MenuEntries") or [])

    async def async_get_bundles_for_menu(self, menu_entry_id: str) -> list[dict[str, Any]]:
        data = await self._request(
            "POST",
            "Menu/GetBundlesByCategory",
            json_body={"MenuEntryId": menu_entry_id},
        )
        return list((data or {}).get("ResponseData") or [])

    async def async_get_bundles_by_device_category(
        self, device_id: str, category: int
    ) -> list[dict[str, Any]]:
        """Fetch datapoint bundles for a device by category (0=values, 1=settings, ...)."""
        data = await self._request(
            "POST",
            "Menu/GetBundlesByCategory",
            json_body={"DeviceId": device_id, "Category": category},
        )
        return list((data or {}).get("ResponseData") or [])

    async def async_read_values(self, refs: list[dict[str, str]]) -> list[dict[str, Any]]:
        if not refs:
            return []
        data = await self._request(
            "POST",
            "Datapoint/ReadValues",
            json_body={"DatapointValues": refs},
        )
        return list((data or {}).get("ResponseData") or [])

    async def async_write_value(self, *, device_id: str, config_id: str, value: Any, datapoint_type: int) -> None:
        """Write a single datapoint value."""
        type_name = _DP_VALUE_TYPES.get(datapoint_type)
        payload: dict[str, Any] = {
            "DeviceId": device_id,
            "DatapointConfigId": config_id,
            "Value": value,
        }
        if type_name:
            payload["$type"] = type_name
        await self._request(
            "POST",
            "Datapoint/WriteValues",
            json_body={"DatapointValues": [payload]},
        )

    async def async_walk_menu(
        self,
        device_id: str,
        parent_menu_entry_id: str = "00000000-0000-0000-0000-000000000000",
        depth: int = 0,
    ) -> list[dict[str, Any]]:
        if depth > 8:
            return []
        entries = await self.async_get_child_menu_entries(device_id, parent_menu_entry_id)
        result: list[dict[str, Any]] = []
        for entry in entries:
            result.append(entry)
            children = await self.async_walk_menu(device_id, entry["MenuEntryId"], depth + 1)
            result.extend(children)
        return result

    async def async_get_all_datapoints(self, device_id: str) -> list[dict[str, Any]]:
        """Collect datapoints for a device.

        Uses device+category fetch (reliable for this API). Also walks the menu
        as a fallback to pick up any menu-only datapoints.
        """
        seen: set[str] = set()
        datapoints: list[dict[str, Any]] = []

        # Primary: category-based fetch (cat 0=status/values, cat 1=settings)
        for category in range(0, 6):
            try:
                bundles = await self.async_get_bundles_by_device_category(device_id, category)
            except PzpApiError as err:
                _LOGGER.debug("No bundles for device %s category %s: %s", device_id, category, err)
                continue
            for bundle in bundles:
                for dp in bundle.get("Datapoints") or []:
                    cfg = dp.get("Config") or {}
                    cfg_id = cfg.get("DatapointConfigId")
                    if not cfg_id or cfg_id in seen:
                        continue
                    seen.add(cfg_id)
                    datapoints.append(
                        {
                            "config": cfg,
                            "value": dp.get("DatapointValue"),
                            "menu_entry_id": cfg.get("MenuEntryId"),
                            "menu_name": f"Category {category}",
                        }
                    )

        # Fallback: menu walk (in case some datapoints are only menu-scoped)
        try:
            menu_entries = await self.async_walk_menu(device_id)
        except PzpApiError as err:
            _LOGGER.debug("Menu walk failed for device %s: %s", device_id, err)
            menu_entries = []

        for entry in menu_entries:
            menu_id = entry.get("MenuEntryId")
            if not menu_id:
                continue
            try:
                bundles = await self.async_get_bundles_for_menu(menu_id)
            except PzpApiError:
                continue
            for bundle in bundles:
                for dp in bundle.get("Datapoints") or []:
                    cfg = dp.get("Config") or {}
                    cfg_id = cfg.get("DatapointConfigId")
                    if not cfg_id or cfg_id in seen:
                        continue
                    seen.add(cfg_id)
                    datapoints.append(
                        {
                            "config": cfg,
                            "value": dp.get("DatapointValue"),
                            "menu_entry_id": menu_id,
                            "menu_name": entry.get("DisplayName"),
                        }
                    )

        await self._refresh_values(device_id, datapoints)
        return datapoints

    async def _refresh_values(self, device_id: str, datapoints: list[dict[str, Any]]) -> None:
        refs = []
        for dp in datapoints:
            cfg = dp["config"]
            val = dp.get("value") or {}
            dev_id = val.get("DeviceId") or device_id
            cfg_id = cfg["DatapointConfigId"]
            refs.append({"DeviceId": dev_id, "DatapointConfigId": cfg_id})

        batch_size = 100
        value_map: dict[str, dict[str, Any]] = {}
        for i in range(0, len(refs), batch_size):
            batch = refs[i : i + batch_size]
            try:
                values = await self.async_read_values(batch)
            except PzpApiError as err:
                _LOGGER.warning("Failed to read datapoint batch: %s", err)
                continue
            for v in values:
                key = v.get("DatapointConfigId")
                if key:
                    value_map[key] = v
        for dp in datapoints:
            cfg_id = dp["config"].get("DatapointConfigId")
            if cfg_id in value_map:
                dp["value"] = value_map[cfg_id]
