from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, DP_TYPE_BOOL
from .coordinator import PzpCoordinator
from .entity import PzpBaseEntity, async_load_selected_entities, is_entity_selected


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    await async_load_selected_entities(hass)
    coordinator: PzpCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[BinarySensorEntity] = []
    for cfg_id, dp in coordinator.datapoints.items():
        cfg = dp.get("config") or {}
        if not is_entity_selected(cfg):
            continue
        if cfg.get("DatapointType") == DP_TYPE_BOOL:
            entities.append(PzpDatapointBinarySensor(coordinator, cfg_id))
    async_add_entities(entities)


def _guess_device_class(name: str, wkn: str) -> BinarySensorDeviceClass | None:
    text = f"{name} {wkn}".lower()
    if "alarm" in text or "warning" in text or "fault" in text or "error" in text:
        return BinarySensorDeviceClass.PROBLEM
    if "connect" in text:
        return BinarySensorDeviceClass.CONNECTIVITY
    if "running" in text or "active" in text or "pv modulation" in text:
        return BinarySensorDeviceClass.RUNNING
    return None


class PzpDatapointBinarySensor(PzpBaseEntity, BinarySensorEntity):
    def __init__(self, coordinator: PzpCoordinator, cfg_id: str) -> None:
        super().__init__(coordinator, cfg_id)
        cfg = self.config
        name = (cfg.get("DisplayName") or "") + " " + (cfg.get("WellKnownName") or "")
        self._attr_device_class = _guess_device_class(cfg.get("DisplayName") or "", cfg.get("WellKnownName") or "")

    @property
    def is_on(self) -> bool | None:
        value = self.value_obj.get("Value")
        if value is None:
            return None
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            return value.lower() in ("true", "1", "on", "yes")
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        cfg = self.config
        val_obj = self.value_obj
        attrs = {
            "datapoint_config_id": cfg.get("DatapointConfigId"),
            "well_known_name": cfg.get("WellKnownName"),
            "menu": self.datapoint.get("menu_name") if self.datapoint else None,
        }
        possible = cfg.get("PossibleValues")
        if isinstance(possible, dict):
            attrs["meaning_true"] = possible.get("True")
            attrs["meaning_false"] = possible.get("False")
        if val_obj.get("Flags") is not None:
            attrs["flags"] = val_obj.get("Flags")
        return attrs
