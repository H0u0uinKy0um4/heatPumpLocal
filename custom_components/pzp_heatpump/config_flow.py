from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD

from .api import PzpAuthError, PzpApiError, PzpHeatPumpApi
from .const import CONF_DEVICE_ID, CONF_DEVICE_NAME, CONF_USER_ID, DOMAIN

_LOGGER = logging.getLogger(__name__)


class PzpConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._password: str | None = None
        self._user_id: str = ""
        self._devices: list[dict[str, Any]] = []

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            host_input = user_input[CONF_HOST].strip()
            self._password = user_input[CONF_PASSWORD]
            self._user_id = user_input.get(CONF_USER_ID, "")

            hosts_to_try = [host_input]
            if host_input.lower() in ("auto", "discover", ""):
                # Best-effort: scan local /24 subnets based on common prefixes.
                # Keeps it simple for the experiment; manual host is most reliable.
                candidates = []
                for prefix in ("192.168.1", "192.168.0", "192.168.2", "10.0.0"):
                    candidates.extend([f"http://{prefix}.{i}" for i in range(1, 255)])
                # quick probe: try to find x-center fingerprint
                found = []
                import asyncio, aiohttp
                sem = asyncio.Semaphore(30)

                async def probe(session, h):
                    async with sem:
                        try:
                            async with session.get(h, timeout=aiohttp.ClientTimeout(total=0.8)) as resp:
                                if resp.status != 200:
                                    return
                                text = await resp.text(errors="ignore")
                                if "kermiDebugPackage" in text or "xcenter" in text.lower():
                                    found.append(h)
                        except Exception:
                            return

                # probe only likely ranges to keep it fast
                async with aiohttp.ClientSession() as session:
                    await asyncio.gather(*(probe(session, f"http://192.168.1.{i}") for i in range(1, 255)))
                    if not found:
                        for pfx in ("192.168.0", "192.168.2", "10.0.0"):
                            await asyncio.gather(*(probe(session, f"http://{pfx}.{i}") for i in range(1, 255)))
                            if found:
                                break
                hosts_to_try = found or hosts_to_try

            last_err = "cannot_connect"
            for host in hosts_to_try:
                self._host = host
                api = PzpHeatPumpApi(self._host, self._password, self._user_id)
                try:
                    await api.login()
                    self._devices = await api.async_get_devices()
                    last_err = ""
                    break
                except PzpAuthError:
                    last_err = "invalid_auth"
                    break
                except PzpApiError:
                    _LOGGER.debug("PZP setup failed for %s", host, exc_info=True)
                    last_err = "cannot_connect"
                    continue
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Unexpected error during PZP setup")
                    last_err = "unknown"
                    break
                finally:
                    await api.close()
            if last_err:
                errors["base"] = last_err
            else:
                if not self._devices:
                    errors["base"] = "no_devices"
                else:
                    # If only one obvious heat pump, pick it automatically
                    heat_pumps = [d for d in self._devices if d.get("DeviceType") == 97]
                    if len(heat_pumps) == 1:
                        dev = heat_pumps[0]
                        return await self._create_entry(dev)
                    if len(self._devices) == 1:
                        return await self._create_entry(self._devices[0])
                    return await self.async_step_device()

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=self._host or "http://192.168.1.127"): str,
                vol.Required(CONF_PASSWORD, default=self._password or ""): str,
                vol.Optional(CONF_USER_ID, default=self._user_id): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_device(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            dev_id = user_input[CONF_DEVICE_ID]
            dev = next((d for d in self._devices if d.get("DeviceId") == dev_id), None)
            if dev:
                return await self._create_entry(dev)

        choices = {
            d["DeviceId"]: f"{d.get('Name') or d.get('DeviceId')} (type {d.get('DeviceType')}, {d.get('Address')})"
            for d in self._devices
            if d.get("DeviceId")
        }
        schema = vol.Schema({vol.Required(CONF_DEVICE_ID): vol.In(choices)})
        return self.async_show_form(step_id="device", data_schema=schema)

    async def _create_entry(self, dev: dict[str, Any]):
        dev_id = dev["DeviceId"]
        name = dev.get("Name") or "Heatpump"
        await self.async_set_unique_id(dev_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=name,
            data={
                CONF_HOST: self._host,
                CONF_PASSWORD: self._password,
                CONF_USER_ID: self._user_id,
                CONF_DEVICE_ID: dev_id,
                CONF_DEVICE_NAME: name,
            },
        )
