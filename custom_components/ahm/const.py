"""Constants for the Allen & Heath AHM integration."""

from __future__ import annotations

DOMAIN = "ahm"

DEFAULT_PORT = 51325  # plain TCP. 51327 is TLS (not implemented yet, see TODO)

CONF_INPUTS = "inputs"
CONF_ZONES = "zones"
CONF_CONTROL_GROUPS = "control_groups"
CONF_PRESETS = "presets"

DEFAULT_INPUTS = "1-8"
DEFAULT_ZONES = "1-4"
DEFAULT_CONTROL_GROUPS = "1-4"
DEFAULT_PRESETS = 10

# Bus event fired for every change received from the unit
EVENT_AHM = "ahm_event"

# Dispatcher signals (formatted with the config entry id)
SIGNAL_MESSAGE = "ahm_message_{}"
SIGNAL_CONNECTION = "ahm_connection_{}"

MANUFACTURER = "Allen & Heath"
MODEL = "AHM-32"
