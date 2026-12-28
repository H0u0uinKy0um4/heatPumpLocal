# PZP Heat Pump (Home Assistant / HACS) - local x-center integration

Experimental Home Assistant custom integration for PZP/Kermi x-center controlled heat pumps.
It connects to the local x-center web interface (the same UI served at `http://<heat-pump-ip>/`) and exposes selected datapoints as Home Assistant entities.

## What it does

- Connects locally to the x-center IFM web API (`/api/...`) using the web UI password.
- Discovers devices on the controller (heat pump, system modules, IFM).
- Reads datapoints (values + settings) from the controller.
- Creates only the entities you select (to avoid adding 50+ entities and clutter).

## Setup

1. Copy `custom_components/pzp_heatpump` to your Home Assistant `custom_components` folder (or install via HACS as a custom repository).
2. Edit `custom_components/pzp_heatpump/selected_entities.json` to choose which entities to add.
3. Restart Home Assistant.
4. Add integration: **Settings -> Devices & Services -> Add Integration -> PZP Heat Pump (x-center local)**.
5. Enter:
   - Host: `http://192.168.1.127` (your heat pump/controller IP). You can also use `auto` for best-effort local subnet discovery.
   - Password: the local web UI password/PIN (e.g. `0015`)

## Selecting entities (important)

Entity selection is controlled by:

`custom_components/pzp_heatpump/selected_entities.json`

- `mode: "allowlist"` (recommended): only entities listed in `enabled_well_known_names` / `enabled_config_ids` are created.
- `mode: "all"`: create entities for every discovered datapoint (can be noisy).
- `mode: "all_disabled_by_default"`: create everything but keep most disabled by default.

After changing this file, restart Home Assistant.

The default allowlist includes common power readings such as `Rubin_CurrentPowerInverter`, its heating/DHW/cooling/PV variants, requested power, and `S0_1_W`, when the controller exposes them. It also includes more heat pump, buffer, heating circuit, and status datapoints; availability depends on the controller model and firmware.

Tip: to find a datapoint's `WellKnownName`/`DatapointConfigId`, temporarily set `mode` to `all`, reload, inspect entity attributes, then switch back to `allowlist`.

## Entities / datapoints

Entities are discovered dynamically from your controller (model/config dependent). The integration maps datapoints like this:

| Controller datapoint type | Home Assistant platform | Notes |
|---|---|---|
| Bool (`type 2`) | `binary_sensor` | On/off states (presence, running, alarms, pump/relay status, etc.) |
| Int/Float (`type 0/1`) | `sensor` | Temperatures, setpoints, power, hours, percentages, enum/status codes |
| String/DateTime (`type 3/4`) | `sensor` | Text/status/time values |
| Allowlisted writable number | `number` | Writable control (see below) |

### Writable (output/control) entities

Only explicitly allowlisted controls are writable (safety):

| HA entity (name) | WellKnownName | Range | What it does |
|---|---|---|---|
| Parallel displacement curve (`number`) | `HeatingCircuit_TemperatureAdjust` | -5 .. +5 (step 1) | Shifts heating curve up/down. Higher = higher calculated water temperature = warmer house. |

### Read-only input/status entities (examples from PZP/Kermi x-center)

These are examples of datapoints available on this type of controller (enable the ones you want in `selected_entities.json`):

**Heating circuit / temperatures (sensors)**
- `LuftTemperatur` - Outdoor temperature (°C)
- `Aussentemperatur_gemittelt` - Average outside temperature (°C)
- `HP_Aussentemperatur_Saison` - Seasonal outdoor temperature (°C)
- `HeatingCircuit_TemperatureSetpoint` - Heating circuit setpoint temperature (°C)
- `HeatingCircuit_TemperatureActualValue` - Actual heating circuit temperature (°C)
- `BufferSystem_HeatingTemperatureActual` - Actual storage heater temperature (°C)
- `BufferSystem_HeatingSetpoint` - Heating tank set temperature (°C)
- `BufferSystem_Tsensor1/3/4` - Temperature sensors T1/T3/T4 (°C)

**Heating circuit settings/status (sensors / binary_sensors)**
- `BufferSystem_HeatingEnableUser` - Activate heating (bool)
- `HeatingCircuit_OperationMode` - Operating mode
- `HeatingCircuit_EnergyMode` - Energy mode
- `HeatingCircuit_HeatingWaterMode` - Heating mode
- `HeatingCircuit_SummerMode` - Summer operation (bool)
- `HeatingCircuit_ChangeOver` - Cooling mode (bool)
- `HeatingCircuit_MixerPosition` - Mixer opening (%)
- `HeatingCircuit_OperatingHoursPump` - Heating circuit pump runtime (h)

**Heat pump / system (examples)**
- `Rubin_CombinedHeatpumpState` - Heat pump status
- `Rubin_PvIsActive` - PV modulation status (bool)
- `GlobalAlarmFlag` - Alarm status
- `S0_1_W` - S0 power (W)
- `RemoteControlConnected` - Connected to server (bool)
- `SoftwareVersion` / system time fields

**Inputs/outputs (binary sensors / sensors, device-dependent)**
- Digital inputs: `BufferSystem_StateDigitalInput1/2` (DI1/DI2 status)
- Digital outputs / relays / pumps: `BufferSystem_StateUni1/2_1/2_2/3`, `BufferSystem_StateRod1/2/3`
- Other module-specific I/O and runtime counters exposed by the controller

> Names/availability depend on your heat pump model, firmware, and configuration. Use `mode: "all"` temporarily to discover everything your controller exposes.

## How it works (local API)

The integration uses the local x-center IFM web API:
- `POST /api/Security/Login` (body: `{ "Password": "...", "UserId": "" }`)
- `GET /api/Device/GetAllDevices/<destinationId>`
- `POST /api/Menu/GetBundlesByCategory/<destinationId>` (by `DeviceId` + `Category`)
- `POST /api/Datapoint/GetConfigsByDatapointValues/<destinationId>` (for explicitly allowlisted hidden datapoints)
- `POST /api/Datapoint/ReadValues/<destinationId>`
- `POST /api/Datapoint/WriteValues/<destinationId>` (for allowlisted writable controls)

`<destinationId>` is `00000000-0000-0000-0000-000000000000` for local IFM.

## Notes

- This is an experimental integration based on observed local API behavior (Kermi x-center / IFM vNext web UI).
- The local IP must be reachable from Home Assistant. If the heat pump IP changes, update it in the integration config.
- Writes are intentionally limited to an allowlist. Add more controls only after confirming the datapoint meaning/range on your device.
