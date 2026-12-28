DOMAIN = "pzp_heatpump"
DEFAULT_NAME = "Heatpump"
DEFAULT_SCAN_INTERVAL = 30
DESTINATION_ID = "00000000-0000-0000-0000-000000000000"

CONF_HOST = "host"
CONF_PASSWORD = "password"
CONF_USER_ID = "user_id"
CONF_DEVICE_ID = "device_id"
CONF_DEVICE_NAME = "device_name"

# Datapoint types from x-center API
DP_TYPE_INT = 0
DP_TYPE_FLOAT = 1
DP_TYPE_BOOL = 2
DP_TYPE_STRING = 3
DP_TYPE_DATETIME = 4
DP_TYPE_CURVE = 5

# Hidden datapoints (Hidden: true) that the controller does not expose in any
# menu bundle, but which can be fetched via Datapoint/GetConfigsByDatapointValues.
EXTRA_HIDDEN_DATAPOINTS: dict[str, str] = {
    "Rubin_Link_Druck_Flowmeter_Ladekreis": "e34c9944-a1f9-43b2-90f9-38a1c1c82b75",
}
