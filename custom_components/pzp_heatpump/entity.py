from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PzpCoordinator


@lru_cache(maxsize=1)
def _load_selected_entities() -> dict[str, Any]:
    """Load entity selection config from selected_entities.json.

    This lets you control which discovered datapoints are added to HA.
    Edit custom_components/pzp_heatpump/selected_entities.json.
    """
    path = Path(__file__).with_name("selected_entities.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    # Safe default: allowlist with nothing extra (only explicit items)
    return {"mode": "allowlist", "enabled_well_known_names": [], "enabled_config_ids": []}


def is_entity_selected(cfg: dict[str, Any]) -> bool:
    """Return True if this datapoint should be created as an HA entity."""
    sel = _load_selected_entities()
    mode = (sel.get("mode") or "allowlist").lower()

    if mode == "all":
        return True

    wkn = cfg.get("WellKnownName") or ""
    cfg_id = cfg.get("DatapointConfigId") or ""

    enabled_wkn = set(sel.get("enabled_well_known_names") or [])
    enabled_ids = set(sel.get("enabled_config_ids") or [])

    if wkn and wkn in enabled_wkn:
        return True
    if cfg_id and cfg_id in enabled_ids:
        return True

    if mode in ("all_disabled_by_default", "disabled_by_default"):
        # Caller may still create entity but disabled; handled elsewhere.
        return True

    # allowlist mode: not listed => do not create
    return False


def is_entity_enabled_by_default(cfg: dict[str, Any]) -> bool:
    """Whether entity should be enabled by default when created."""
    sel = _load_selected_entities()
    mode = (sel.get("mode") or "allowlist").lower()
    if mode == "all_disabled_by_default":
        # Only enable the explicitly listed ones
        wkn = cfg.get("WellKnownName") or ""
        cfg_id = cfg.get("DatapointConfigId") or ""
        enabled_wkn = set(sel.get("enabled_well_known_names") or [])
        enabled_ids = set(sel.get("enabled_config_ids") or [])
        return (wkn in enabled_wkn) or (cfg_id in enabled_ids)
    # In allowlist mode, selected items are enabled. In all mode, enable.
    return True


def build_device_info(coordinator: PzpCoordinator, dp: dict[str, Any]) -> DeviceInfo:
    """Build DeviceInfo for the device that owns this datapoint."""
    val = dp.get("value") or {}
    dev_id = val.get("DeviceId") or coordinator.device_id
    dev = next((d for d in coordinator.devices if d.get("DeviceId") == dev_id), None)
    name = (dev or {}).get("Name") or "PZP Heat Pump"
    model = (dev or {}).get("DeviceType")
    sw = (dev or {}).get("SoftwareVersion")
    serial = (dev or {}).get("Serial")
    return DeviceInfo(
        identifiers={(DOMAIN, dev_id)},
        name=name,
        manufacturer="PZP / Kermi x-center",
        model=str(model) if model is not None else None,
        sw_version=sw,
        serial_number=serial,
    )


def datapoint_unique_id(dev_id: str, cfg: dict[str, Any]) -> str:
    cfg_id = cfg.get("DatapointConfigId") or "unknown"
    return f"{dev_id}_{cfg_id}"


def datapoint_name(dp: dict[str, Any]) -> str:
    cfg = dp.get("config") or {}
    return cfg.get("DisplayName") or cfg.get("WellKnownName") or cfg.get("DatapointConfigId") or "Datapoint"


class PzpBaseEntity(CoordinatorEntity[PzpCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: PzpCoordinator, cfg_id: str) -> None:
        super().__init__(coordinator)
        self._cfg_id = cfg_id
        dp = coordinator.datapoints.get(cfg_id, {})
        cfg = dp.get("config") or {}
        val = dp.get("value") or {}
        self._dev_id = val.get("DeviceId") or coordinator.device_id
        self._attr_unique_id = datapoint_unique_id(self._dev_id, cfg)
        self._attr_name = datapoint_name(dp)
        self._attr_device_info = build_device_info(coordinator, dp)
        if cfg.get("Hidden") or not is_entity_enabled_by_default(cfg):
            self._attr_entity_registry_enabled_default = False

    @property
    def datapoint(self) -> dict[str, Any] | None:
        return self.coordinator.datapoints.get(self._cfg_id)

    @property
    def config(self) -> dict[str, Any]:
        dp = self.datapoint or {}
        return dp.get("config") or {}

    @property
    def value_obj(self) -> dict[str, Any]:
        dp = self.datapoint or {}
        return dp.get("value") or {}

    @property
    def available(self) -> bool:
        return super().available and self.datapoint is not None
