from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, DP_TYPE_FLOAT, DP_TYPE_INT
from .coordinator import PzpCoordinator
from .entity import PzpBaseEntity, is_entity_selected

# Allowlisted writable datapoints (WellKnownName) exposed as number controls.
# Keep this small/safe; "otopná křivka" = parallel shift of heating curve.
WRITABLE_NUMBER_WELL_KNOWN_NAMES: set[str] = {
    "HeatingCircuit_TemperatureAdjust",  # Parallel displacement curve (-5..+5)
}

# Also allowlist by config id as a fallback (stable on this controller).
WRITABLE_NUMBER_CONFIG_IDS: set[str] = {
    "6dafe512-c2ee-4c10-a85b-8da2fee077ca",  # Parallel displacement curve
}


def _is_writable_number(dp: dict[str, Any]) -> bool:
    cfg = dp.get("config") or {}
    wkn = cfg.get("WellKnownName") or ""
    cfg_id = cfg.get("DatapointConfigId") or ""
    if wkn in WRITABLE_NUMBER_WELL_KNOWN_NAMES or cfg_id in WRITABLE_NUMBER_CONFIG_IDS:
        return True
    return False


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: PzpCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[NumberEntity] = []
    for cfg_id, dp in coordinator.datapoints.items():
        cfg = dp.get("config") or {}
        if not is_entity_selected(cfg):
            continue
        dp_type = cfg.get("DatapointType")
        if dp_type not in (DP_TYPE_INT, DP_TYPE_FLOAT):
            continue
        if _is_writable_number(dp):
            entities.append(PzpHeatCurveNumber(coordinator, cfg_id))
    async_add_entities(entities)


class PzpHeatCurveNumber(PzpBaseEntity, NumberEntity):
    _attr_mode = NumberMode.SLIDER
    _attr_icon = "mdi:chart-bell-curve-cumulative"

    def __init__(self, coordinator: PzpCoordinator, cfg_id: str) -> None:
        super().__init__(coordinator, cfg_id)
        cfg = self.config
        dp_type = cfg.get("DatapointType")

        min_v = cfg.get("MinValue")
        max_v = cfg.get("MaxValue")
        # x-center sometimes uses 0/0 for "no limit" on read-only values; for our
        # allowlisted control we fall back to sane defaults.
        if isinstance(min_v, (int, float)) and isinstance(max_v, (int, float)) and not (min_v == 0 and max_v == 0):
            self._attr_native_min_value = float(min_v)
            self._attr_native_max_value = float(max_v)
        else:
            self._attr_native_min_value = -5.0
            self._attr_native_max_value = 5.0

        self._attr_native_step = 1.0 if dp_type == DP_TYPE_INT else 0.1
        unit = (cfg.get("Unit") or "").strip()
        if unit:
            self._attr_native_unit_of_measurement = unit

    @property
    def native_value(self) -> float | None:
        value = self.value_obj.get("Value")
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    async def async_set_native_value(self, value: float) -> None:
        cfg = self.config
        dp_type = cfg.get("DatapointType")
        # Send as int for int datapoints (important for this API)
        send_value: Any = int(round(value)) if dp_type == DP_TYPE_INT else float(value)

        dev_id = self.value_obj.get("DeviceId") or self._dev_id
        cfg_id = cfg["DatapointConfigId"]
        await self.coordinator.api.async_write_value(
            device_id=dev_id,
            config_id=cfg_id,
            value=send_value,
            datapoint_type=dp_type,
        )

        # Optimistically update local value then refresh
        if self.value_obj:
            self.value_obj["Value"] = send_value
        else:
            dp = self.datapoint
            if dp is not None:
                dp["value"] = {"DeviceId": dev_id, "DatapointConfigId": cfg_id, "Value": send_value}
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()
