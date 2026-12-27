from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfPower, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, DP_TYPE_BOOL, DP_TYPE_CURVE, DP_TYPE_DATETIME, DP_TYPE_FLOAT, DP_TYPE_INT, DP_TYPE_STRING
from .coordinator import PzpCoordinator
from .entity import PzpBaseEntity, async_load_selected_entities, is_entity_selected

WRITABLE_NUMBER_WELL_KNOWN_NAMES = {
    "HeatingCircuit_TemperatureAdjust",
}
WRITABLE_NUMBER_CONFIG_IDS = {
    "6dafe512-c2ee-4c10-a85b-8da2fee077ca",
}

def _is_writable_number(cfg):
    return (cfg.get("WellKnownName") in WRITABLE_NUMBER_WELL_KNOWN_NAMES or cfg.get("DatapointConfigId") in WRITABLE_NUMBER_CONFIG_IDS)


UNIT_MAP = {
    "°C": UnitOfTemperature.CELSIUS,
    "K": UnitOfTemperature.KELVIN,
    "W": UnitOfPower.WATT,
    "kW": UnitOfPower.KILO_WATT,
    "Wh": UnitOfEnergy.WATT_HOUR,
    "kWh": UnitOfEnergy.KILO_WATT_HOUR,
    "Hz": "Hz",
    "%": "%",
    "bar": "bar",
    "l/min": "L/min",
    "rpm": "rpm",
    "h": UnitOfTime.HOURS,
    "min": UnitOfTime.MINUTES,
    "s": UnitOfTime.SECONDS,
}

# Some x-center datapoints omit or inconsistently format their unit in the
# discovery response. Keep these known measurements typed so Home Assistant's
# recorder can continue compiling statistics with their existing units.
WELL_KNOWN_UNIT_MAP = {
    "BufferSystem_HeaterRequestedElectricalPower": UnitOfPower.WATT,
    "Aussentemperatur_gemittelt": UnitOfTemperature.CELSIUS,
    "HP_Aussentemperatur_Saison": UnitOfTemperature.CELSIUS,
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    await async_load_selected_entities(hass)
    coordinator: PzpCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = []
    for cfg_id, dp in coordinator.datapoints.items():
        cfg = dp.get("config") or {}
        if not is_entity_selected(cfg):
            continue
        dp_type = cfg.get("DatapointType")
        if dp_type == DP_TYPE_BOOL or dp_type == DP_TYPE_CURVE:
            continue
        if dp_type in (DP_TYPE_INT, DP_TYPE_FLOAT) and _is_writable_number(cfg):
            # Exposed as a writable Number entity instead.
            continue
        if dp_type in (DP_TYPE_INT, DP_TYPE_FLOAT, DP_TYPE_STRING, DP_TYPE_DATETIME):
            entities.append(PzpDatapointSensor(coordinator, cfg_id))
    async_add_entities(entities)


class PzpDatapointSensor(PzpBaseEntity, SensorEntity):
    def __init__(self, coordinator: PzpCoordinator, cfg_id: str) -> None:
        super().__init__(coordinator, cfg_id)
        cfg = self.config
        dp_type = cfg.get("DatapointType")
        unit = (cfg.get("Unit") or "").strip()
        # Normalize the controller's occasional "° C" spelling to "°C".
        normalized_unit = unit.replace(" ", "")
        if not normalized_unit:
            normalized_unit = WELL_KNOWN_UNIT_MAP.get(cfg.get("WellKnownName"), "")
        possible = cfg.get("PossibleValues")

        if normalized_unit in UNIT_MAP:
            self._attr_native_unit_of_measurement = UNIT_MAP[normalized_unit]
        elif normalized_unit:
            self._attr_native_unit_of_measurement = normalized_unit

        # Device class hints
        self._attr_device_class = None
        if normalized_unit == "°C":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
        elif normalized_unit in ("kWh", "Wh"):
            self._attr_device_class = SensorDeviceClass.ENERGY
        elif normalized_unit in ("W", "kW"):
            self._attr_device_class = SensorDeviceClass.POWER

        # Enum-like ints: expose as plain string sensor (no state_class)
        if dp_type == DP_TYPE_INT and isinstance(possible, dict) and possible:
            self._attr_device_class = None
            self._attr_state_class = None
        elif dp_type in (DP_TYPE_INT, DP_TYPE_FLOAT):
            # numeric
            if self._attr_device_class in (SensorDeviceClass.ENERGY,):
                self._attr_state_class = SensorStateClass.TOTAL_INCREASING
            else:
                self._attr_state_class = SensorStateClass.MEASUREMENT
        elif dp_type == DP_TYPE_DATETIME:
            # keep as string; parsing to datetime can be added later
            self._attr_device_class = None
        else:
            self._attr_state_class = None

        # If it's an enum-like int, don't report measurement
        self._is_enum = dp_type == DP_TYPE_INT and isinstance(possible, dict) and bool(possible)

    @property
    def native_value(self) -> Any:
        val_obj = self.value_obj
        value = val_obj.get("Value")
        if value is None:
            return None
        cfg = self.config
        dp_type = cfg.get("DatapointType")
        possible = cfg.get("PossibleValues")

        if self._is_enum:
            # Map numeric code to label if known
            key = str(int(value)) if isinstance(value, (int, float)) else str(value)
            if isinstance(possible, dict) and key in possible:
                return possible[key]
            return key

        if dp_type == DP_TYPE_DATETIME:
            return str(value)

        if dp_type == DP_TYPE_FLOAT:
            try:
                return round(float(value), 4)
            except (TypeError, ValueError):
                return value

        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        cfg = self.config
        val_obj = self.value_obj
        attrs: dict[str, Any] = {
            "datapoint_config_id": cfg.get("DatapointConfigId"),
            "well_known_name": cfg.get("WellKnownName"),
            "menu": self.datapoint.get("menu_name") if self.datapoint else None,
        }
        # For enums also expose raw code
        if self._is_enum:
            attrs["raw_value"] = val_obj.get("Value")
        # Flags may indicate status; expose for debugging
        if val_obj.get("Flags") is not None:
            attrs["flags"] = val_obj.get("Flags")
        return attrs
