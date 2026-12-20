"""Sensor for the ComfoConnect integration."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import timedelta

from aiocomfoconnect.const import (
    SCHEDULE_BYPASS,
    SCHEDULE_COMFOCOOL,
    SCHEDULE_EXHAUST_ONLY,
    SCHEDULE_MANUAL_MODE,
    SCHEDULE_PRESET,
    SCHEDULE_SUPPLY_ONLY,
    SCHEDULE_TEMPERATURE_PROFILE,
)
from aiocomfoconnect.exceptions import AioComfoConnectError

from aiocomfoconnect.sensors import (
    ADDITIONAL_SENSORS,
    SENSOR_AIRFLOW_CONSTRAINTS,
    SENSOR_ANALOG_INPUT_1,
    SENSOR_ANALOG_INPUT_2,
    SENSOR_ANALOG_INPUT_3,
    SENSOR_ANALOG_INPUT_4,
    SENSOR_AVOIDED_COOLING,
    SENSOR_AVOIDED_COOLING_TOTAL,
    SENSOR_AVOIDED_COOLING_TOTAL_YEAR,
    SENSOR_AVOIDED_HEATING,
    SENSOR_AVOIDED_HEATING_TOTAL,
    SENSOR_AVOIDED_HEATING_TOTAL_YEAR,
    SENSOR_BYPASS_STATE,
    SENSOR_COMFOCOOL_CONDENSOR_TEMP,
    SENSOR_COMFOFOND_GHE_STATE,
    SENSOR_COMFOFOND_TEMP_GROUND,
    SENSOR_COMFOFOND_TEMP_OUTDOOR,
    SENSOR_COMFORTCONTROL_MODE,
    SENSOR_DAYS_TO_REPLACE_FILTER,
    SENSOR_FAN_EXHAUST_DUTY,
    SENSOR_FAN_EXHAUST_FLOW,
    SENSOR_FAN_EXHAUST_SPEED,
    SENSOR_FAN_SUPPLY_DUTY,
    SENSOR_FAN_SUPPLY_FLOW,
    SENSOR_FAN_SUPPLY_SPEED,
    SENSOR_HUMIDITY_AFTER_PREHEATER,
    SENSOR_HUMIDITY_EXHAUST,
    SENSOR_HUMIDITY_EXTRACT,
    SENSOR_HUMIDITY_OUTDOOR,
    SENSOR_HUMIDITY_SUPPLY,
    SENSOR_POSTHEATER_STATE,
    SENSOR_POSTHEATER_TEMPERATURE_BEFORE,
    SENSOR_POWER_USAGE,
    SENSOR_POWER_USAGE_TOTAL,
    SENSOR_POWER_USAGE_TOTAL_YEAR,
    SENSOR_PREHEATER_POWER,
    SENSOR_PREHEATER_POWER_TOTAL,
    SENSOR_PREHEATER_POWER_TOTAL_YEAR,
    SENSOR_RMOT,
    SENSOR_TARGET_TEMPERATURE,
    SENSOR_TEMPERATURE_EXHAUST,
    SENSOR_TEMPERATURE_EXTRACT,
    SENSOR_TEMPERATURE_OUTDOOR,
    SENSOR_TEMPERATURE_SUPPLY,
    SENSOR_UNIT_AIRFLOW,
    SENSORS,
)
from aiocomfoconnect.sensors import (
    Sensor as AioComfoConnectSensor,
)
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    REVOLUTIONS_PER_MINUTE,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfRatio,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import (
    SIGNAL_COMFOCONNECT_UPDATE_RECEIVED,
    ComfoConnectBridge,
    ComfoConnectConfigEntry,
    find_co2_sensors,
)
from .const import DOMAIN
from .entity import ComfoConnectEntity, sensor_translation_key_from_name

_LOGGER = logging.getLogger(__name__)

# Push only: the entities subscribe to their sensor once, they never poll or send commands.
PARALLEL_UPDATES = 0

MIN_TIME_BETWEEN_UPDATES = timedelta(seconds=10)
WEEK_SCHEDULE_UPDATE_INTERVAL = timedelta(minutes=5)

WEEK_SCHEDULES = {
    "preset": SCHEDULE_PRESET,
    "bypass": SCHEDULE_BYPASS,
    "temperature_profile": SCHEDULE_TEMPERATURE_PROFILE,
    "comfocool": SCHEDULE_COMFOCOOL,
    "supply_only": SCHEDULE_SUPPLY_ONLY,
    "exhaust_only": SCHEDULE_EXHAUST_ONLY,
    "manual_mode": SCHEDULE_MANUAL_MODE,
}

WEEK_SCHEDULE_DAYS = {
    0: {"de": "Jeden Tag", "en": "Every day", "nl": "Elke dag"},
    1: {"de": "Montag", "en": "Monday", "nl": "Maandag"},
    2: {"de": "Dienstag", "en": "Tuesday", "nl": "Dinsdag"},
    3: {"de": "Mittwoch", "en": "Wednesday", "nl": "Woensdag"},
    4: {"de": "Donnerstag", "en": "Thursday", "nl": "Donderdag"},
    5: {"de": "Freitag", "en": "Friday", "nl": "Vrijdag"},
    6: {"de": "Samstag", "en": "Saturday", "nl": "Zaterdag"},
    7: {"de": "Sonntag", "en": "Sunday", "nl": "Zondag"},
    8: {"de": "Werktags", "en": "Weekdays", "nl": "Werkdagen"},
    9: {"de": "Wochenende", "en": "Weekend", "nl": "Weekend"},
    10: {"de": "Kein Tag", "en": "No day", "nl": "Geen dag"},
}
WEEK_SCHEDULE_UNTIL_CANCELLED = {"de": "Bis aufgehoben", "en": "Until cancelled", "nl": "Tot annulering"}
WEEK_SCHEDULE_NO_ENTRIES = {"de": "Keine Einträge", "en": "No entries", "nl": "Geen vermeldingen"}
WEEK_SCHEDULE_MORE_ENTRIES = {"de": "weitere", "en": "more", "nl": "meer"}

WEEK_SCHEDULE_VALUES = {
    "preset": {
        0: {"de": "Abwesend", "en": "Away", "nl": "Afwezig"},
        1: {"de": "Niedrig", "en": "Low", "nl": "Laag"},
        2: {"de": "Mittel", "en": "Medium", "nl": "Midden"},
        3: {"de": "Hoch", "en": "High", "nl": "Hoog"},
    },
    "bypass": {
        0: {"de": "Automatisch", "en": "Automatic", "nl": "Automatisch"},
        1: {"de": "Ein", "en": "On", "nl": "Aan"},
        2: {"de": "Aus", "en": "Off", "nl": "Uit"},
    },
    "temperature_profile": {
        0: {"de": "Normal", "en": "Normal", "nl": "Normaal"},
        1: {"de": "Kühl", "en": "Cool", "nl": "Koel"},
        2: {"de": "Warm", "en": "Warm", "nl": "Warm"},
    },
    "comfocool": {
        0: {"de": "Aus", "en": "Off", "nl": "Uit"},
        1: {"de": "Ein", "en": "On", "nl": "Aan"},
    },
    "supply_only": {
        0: {"de": "Aus", "en": "Off", "nl": "Uit"},
        1: {"de": "Ein", "en": "On", "nl": "Aan"},
    },
    "exhaust_only": {
        0: {"de": "Aus", "en": "Off", "nl": "Uit"},
        1: {"de": "Ein", "en": "On", "nl": "Aan"},
    },
    "manual_mode": {
        0: {"de": "Automatisch", "en": "Automatic", "nl": "Automatisch"},
        1: {"de": "Manuell", "en": "Manual", "nl": "Handmatig"},
    },
}


COMFORT_CONTROL_STATE = {
    0: "disabled",
    1: "active",
    2: "overruling",
}


@dataclass
class ComfoconnectRequiredKeysMixin:
    """Mixin for required keys."""

    ccb_sensor: AioComfoConnectSensor


@dataclass
class ComfoconnectSensorEntityDescription(SensorEntityDescription, ComfoconnectRequiredKeysMixin):
    """Describes ComfoConnect sensor entity."""

    throttle: bool = False
    mapping: Callable = None


# The airflow sensors, which report in the airflow unit the unit is set to.
AIRFLOW_SENSORS = {SENSOR_FAN_SUPPLY_FLOW, SENSOR_FAN_EXHAUST_FLOW}
# The airflow units, as the library reports them, that aren't m³/h.
AIRFLOW_UNITS = {"lps": UnitOfVolumeFlowRate.LITERS_PER_SECOND}

SENSOR_TYPES = (
    ComfoconnectSensorEntityDescription(
        key=SENSOR_HUMIDITY_AFTER_PREHEATER,
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="outside_humidity_after_preheater",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_HUMIDITY_AFTER_PREHEATER),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_TEMPERATURE_EXTRACT,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="inside_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_TEMPERATURE_EXTRACT),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_HUMIDITY_EXTRACT,
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="inside_humidity",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_HUMIDITY_EXTRACT),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_RMOT,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="current_rmot",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_RMOT),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_TARGET_TEMPERATURE,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="target_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_TARGET_TEMPERATURE),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_TEMPERATURE_OUTDOOR,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="outside_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_TEMPERATURE_OUTDOOR),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_HUMIDITY_OUTDOOR,
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="outside_humidity",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_HUMIDITY_OUTDOOR),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_TEMPERATURE_SUPPLY,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="supply_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_TEMPERATURE_SUPPLY),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_HUMIDITY_SUPPLY,
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="supply_humidity",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_HUMIDITY_SUPPLY),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_FAN_SUPPLY_SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="supply_fan_speed",
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        ccb_sensor=SENSORS.get(SENSOR_FAN_SUPPLY_SPEED),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_FAN_SUPPLY_DUTY,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="supply_fan_duty",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_FAN_SUPPLY_DUTY),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_FAN_EXHAUST_SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="exhaust_fan_speed",
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        ccb_sensor=SENSORS.get(SENSOR_FAN_EXHAUST_SPEED),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_FAN_EXHAUST_DUTY,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="exhaust_fan_duty",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_FAN_EXHAUST_DUTY),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_TEMPERATURE_EXHAUST,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="exhaust_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_TEMPERATURE_EXHAUST),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_HUMIDITY_EXHAUST,
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="exhaust_humidity",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_HUMIDITY_EXHAUST),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_FAN_SUPPLY_FLOW,
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="supply_airflow",
        native_unit_of_measurement=UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_FAN_SUPPLY_FLOW),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_FAN_EXHAUST_FLOW,
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="exhaust_airflow",
        native_unit_of_measurement=UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_FAN_EXHAUST_FLOW),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_BYPASS_STATE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="bypass_state",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_BYPASS_STATE),
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_DAYS_TO_REPLACE_FILTER,
        device_class=SensorDeviceClass.DURATION,
        translation_key="days_to_replace_filter",
        native_unit_of_measurement=UnitOfTime.DAYS,
        ccb_sensor=SENSORS.get(SENSOR_DAYS_TO_REPLACE_FILTER),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_POWER_USAGE,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="ventilation_current_power_usage",
        native_unit_of_measurement=UnitOfPower.WATT,
        ccb_sensor=SENSORS.get(SENSOR_POWER_USAGE),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_POWER_USAGE_TOTAL,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="ventilation_total_energy_usage",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_POWER_USAGE_TOTAL),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_PREHEATER_POWER,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="preheater_current_power_usage",
        native_unit_of_measurement=UnitOfPower.WATT,
        ccb_sensor=SENSORS.get(SENSOR_PREHEATER_POWER),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_PREHEATER_POWER_TOTAL,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="preheater_total_energy_usage",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_PREHEATER_POWER_TOTAL),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_ANALOG_INPUT_1,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="analog_input_1",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        ccb_sensor=SENSORS.get(SENSOR_ANALOG_INPUT_1),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_ANALOG_INPUT_2,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="analog_input_2",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        ccb_sensor=SENSORS.get(SENSOR_ANALOG_INPUT_2),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_ANALOG_INPUT_3,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="analog_input_3",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        ccb_sensor=SENSORS.get(SENSOR_ANALOG_INPUT_3),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_ANALOG_INPUT_4,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="analog_input_4",
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        ccb_sensor=SENSORS.get(SENSOR_ANALOG_INPUT_4),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_AIRFLOW_CONSTRAINTS,
        translation_key="airflow_constraint",
        ccb_sensor=SENSORS.get(SENSOR_AIRFLOW_CONSTRAINTS),
        entity_category=EntityCategory.DIAGNOSTIC,
        mapping=lambda x: x[0] if x else "",
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_COMFOFOND_GHE_STATE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="comfofond_ghe_state",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_COMFOFOND_GHE_STATE),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_COMFOFOND_TEMP_GROUND,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="comfofond_ground_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_COMFOFOND_TEMP_GROUND),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_COMFOFOND_TEMP_OUTDOOR,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="comfofond_outdoor_air_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_COMFOFOND_TEMP_OUTDOOR),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_COMFOCOOL_CONDENSOR_TEMP,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="comfocool_condensor_temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_COMFOCOOL_CONDENSOR_TEMP),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_POWER_USAGE_TOTAL_YEAR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="ventilation_year_energy_usage",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_POWER_USAGE_TOTAL_YEAR),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_PREHEATER_POWER_TOTAL_YEAR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="preheater_year_energy_usage",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_PREHEATER_POWER_TOTAL_YEAR),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_AVOIDED_HEATING,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="avoided_heating_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        ccb_sensor=SENSORS.get(SENSOR_AVOIDED_HEATING),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_AVOIDED_HEATING_TOTAL_YEAR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="avoided_heating_year_energy",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_AVOIDED_HEATING_TOTAL_YEAR),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_AVOIDED_HEATING_TOTAL,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="avoided_heating_total_energy",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_AVOIDED_HEATING_TOTAL),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_AVOIDED_COOLING,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="avoided_cooling_power",
        native_unit_of_measurement=UnitOfPower.WATT,
        ccb_sensor=SENSORS.get(SENSOR_AVOIDED_COOLING),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_AVOIDED_COOLING_TOTAL_YEAR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="avoided_cooling_year_energy",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_AVOIDED_COOLING_TOTAL_YEAR),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_AVOIDED_COOLING_TOTAL,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        translation_key="avoided_cooling_total_energy",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        ccb_sensor=SENSORS.get(SENSOR_AVOIDED_COOLING_TOTAL),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        throttle=True,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_POSTHEATER_STATE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="postheater_state",
        native_unit_of_measurement=PERCENTAGE,
        ccb_sensor=SENSORS.get(SENSOR_POSTHEATER_STATE),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_POSTHEATER_TEMPERATURE_BEFORE,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        translation_key="temperature_before_postheater",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        ccb_sensor=SENSORS.get(SENSOR_POSTHEATER_TEMPERATURE_BEFORE),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    ComfoconnectSensorEntityDescription(
        key=SENSOR_COMFORTCONTROL_MODE,
        device_class=SensorDeviceClass.ENUM,
        options=list(COMFORT_CONTROL_STATE.values()),
        translation_key="sensor_based_ventilation_state",
        ccb_sensor=SENSORS.get(SENSOR_COMFORTCONTROL_MODE),
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
        # An enum sensor only accepts its options, so an unknown state is shown as unknown.
        mapping=COMFORT_CONTROL_STATE.get,
    ),
)

ADDITIONAL_SENSOR_UNITS = {
    "°C": UnitOfTemperature.CELSIUS,
    "%": PERCENTAGE,
    "s": UnitOfTime.SECONDS,
}
ADDITIONAL_SENSOR_DEVICE_CLASSES = {
    "°C": SensorDeviceClass.TEMPERATURE,
    "%": SensorDeviceClass.HUMIDITY,
    "s": SensorDeviceClass.DURATION,
}

SENSOR_TYPES += tuple(
    ComfoconnectSensorEntityDescription(
        key=sensor.id,
        name=sensor.name,
        translation_key=sensor_translation_key_from_name(sensor.name),
        native_unit_of_measurement=ADDITIONAL_SENSOR_UNITS.get(sensor.unit),
        device_class=ADDITIONAL_SENSOR_DEVICE_CLASSES.get(sensor.unit),
        state_class=SensorStateClass.MEASUREMENT if sensor.unit in ADDITIONAL_SENSOR_DEVICE_CLASSES else None,
        ccb_sensor=sensor,
        entity_registry_enabled_default=False,
        entity_category=EntityCategory.DIAGNOSTIC,
    )
    for sensor in ADDITIONAL_SENSORS
    if sensor.value_fn is not bool
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ComfoConnectConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the ComfoConnect sensors."""
    ccb = config_entry.runtime_data

    sensors = [
        (ComfoConnectAirflowSensor if description.key in AIRFLOW_SENSORS else ComfoConnectSensor)(
            ccb=ccb, config_entry=config_entry, description=description
        )
        for description in SENSOR_TYPES
    ]
    # A CO2 sensor is identified by its serial number, so one without a device yet gets no entity.
    sensors += [
        ComfoConnectCO2Sensor(ccb, config_entry, ccb.node_devices[node_id][2], sensor_id)
        for node_id, sensor_id in find_co2_sensors(ccb)
        if node_id in ccb.node_devices
    ]
    sensors += [ComfoConnectWeeklyScheduleSensor(ccb, key, subunit) for key, subunit in WEEK_SCHEDULES.items()]

    async_add_entities(sensors)


class ComfoConnectWeeklyScheduleSensor(ComfoConnectEntity, SensorEntity):
    """Expose one ComfoAir Q weekly schedule as a readable sensor state and attributes."""

    _attr_entity_registry_enabled_default = True
    _attr_should_poll = True

    def __init__(self, ccb: ComfoConnectBridge, key: str, subunit: int) -> None:
        """Initialize a schedule sensor for one schedule subunit."""
        super().__init__(ccb)
        self._subunit = subunit
        self._schedule_key = key
        self._attr_translation_key = f"weekly_schedule_{key}"
        self._attr_unique_id = f"{ccb.uuid}-weekly_schedule_{key}"
        self._attr_native_value: str | None = None
        self._attr_extra_state_attributes: dict[str, object] = {}
        self._schedule_available = True
        self._last_schedule_update = 0.0

    @property
    def available(self) -> bool:
        """Return whether the bridge and latest schedule read are available."""
        return self._ccb.is_available and self._schedule_available

    async def async_update(self) -> None:
        """Read all ten entries of this weekly schedule."""
        now = time.monotonic()
        if now - self._last_schedule_update < WEEK_SCHEDULE_UPDATE_INTERVAL.total_seconds():
            return
        self._last_schedule_update = now
        try:
            entries = await self._ccb.get_week_schedule(self._subunit)
        except AioComfoConnectError as err:
            self._schedule_available = False
            _LOGGER.debug("Could not read weekly schedule subunit %s: %s", self._subunit, err)
            return

        self._schedule_available = True
        language = self.hass.config.language.split("-")[0].split("_")[0]
        if language not in {"de", "en", "nl"}:
            language = "en"

        readable_entries = []
        for entry in entries:
            if not entry.enabled:
                continue

            start_minutes = entry.hour * 60 + entry.minute
            schedule_entry = {
                "day": WEEK_SCHEDULE_DAYS.get(entry.day, {}).get(language, f"Day {entry.day}"),
                "from": f"{entry.hour:02}:{entry.minute:02}",
                "value": WEEK_SCHEDULE_VALUES.get(self._schedule_key, {}).get(entry.value, {}).get(language, entry.value),
                "value_raw": entry.value,
                "duration_seconds": entry.duration,
            }
            if entry.duration < 0:
                schedule_entry["to"] = WEEK_SCHEDULE_UNTIL_CANCELLED[language]
            else:
                end_minutes = start_minutes + (entry.duration + 59) // 60
                schedule_entry["to"] = f"{end_minutes % (24 * 60) // 60:02}:{end_minutes % 60:02}"
                schedule_entry["ends_next_day"] = end_minutes >= 24 * 60
            readable_entries.append(schedule_entry)

        self._attr_extra_state_attributes = {
            "entries": readable_entries,
            "raw_entries": [asdict(entry) for entry in entries],
            "enabled_entries": len(readable_entries),
        }
        display_entries = [
            f"{item['day']} {item['from']}–{item['to']}: {item['value']}" + (" (+1)" if item.get("ends_next_day") else "")
            for item in readable_entries
        ]
        summary = "; ".join(display_entries) or WEEK_SCHEDULE_NO_ENTRIES[language]
        if len(summary) > 255:
            for count in range(len(display_entries) - 1, 0, -1):
                candidate = "; ".join(display_entries[:count]) + f"; +{len(display_entries) - count} {WEEK_SCHEDULE_MORE_ENTRIES[language]}"
                if len(candidate) <= 255:
                    summary = candidate
                    break
            else:
                summary = summary[:252] + "..."
        self._attr_native_value = summary


class ComfoConnectSensor(ComfoConnectEntity, SensorEntity):
    """Representation of a ComfoConnect sensor."""

    _attr_should_poll = False
    entity_description: ComfoconnectSensorEntityDescription

    def __init__(
        self,
        ccb: ComfoConnectBridge,
        config_entry: ComfoConnectConfigEntry,
        description: ComfoconnectSensorEntityDescription,
    ) -> None:
        """Initialize the ComfoConnect sensor."""
        super().__init__(ccb)
        self.entity_description = description
        self._attr_unique_id = f"{self._ccb.uuid}-{description.key}"
        self._debouncer: Debouncer | None = None

    async def async_added_to_hass(self) -> None:
        """Register for sensor updates."""
        await super().async_added_to_hass()
        _LOGGER.debug(
            "Registering for sensor %s (%d)",
            self.entity_id,
            self.entity_description.key,
        )

        # A throttled sensor writes its first update at once, then at most once per cooldown, and always ends with its latest value.
        if self.entity_description.throttle:
            self._debouncer = Debouncer(
                self.hass,
                _LOGGER,
                cooldown=MIN_TIME_BETWEEN_UPDATES.total_seconds(),
                immediate=True,
                function=self.async_write_ha_state,
            )
            self.async_on_remove(self._debouncer.async_shutdown)

        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_COMFOCONNECT_UPDATE_RECEIVED.format(self._ccb.uuid, self.entity_description.key),
                self._handle_update,
            )
        )
        await self._ccb.register_sensor(self.entity_description.ccb_sensor)

    @callback
    def _handle_update(self, value):
        """Handle update callbacks."""
        _LOGGER.debug(
            "Handle update for sensor %s (%d): %s",
            self.entity_id,
            self.entity_description.key,
            value,
        )

        if self.entity_description.mapping:
            self._attr_native_value = self.entity_description.mapping(value)
        else:
            self._attr_native_value = value
        if self._debouncer:
            self._debouncer.async_schedule_call()
        else:
            self.async_write_ha_state()


class ComfoConnectAirflowSensor(ComfoConnectSensor):
    """
    An airflow, in the airflow unit the ventilation unit is set to (m³/h or L/s).

    The unit reports the airflow in the unit it's set to, which it reports itself as a sensor. Home Assistant has no unit for
    kg/h, so that one shows as m³/h, which is also how the official app calculates with it.
    """

    _unit_known = False
    _pending_value = None

    async def async_added_to_hass(self) -> None:
        """Register for the airflow and for the airflow unit."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_COMFOCONNECT_UPDATE_RECEIVED.format(self._ccb.uuid, SENSOR_UNIT_AIRFLOW),
                self._handle_unit_update,
            )
        )
        await self._ccb.register_sensor(SENSORS[SENSOR_UNIT_AIRFLOW])

    @callback
    def _handle_update(self, value):
        """Handle an airflow, but only show it once we know its unit."""
        if not self._unit_known:
            self._pending_value = value
            return
        super()._handle_update(value)

    @callback
    def _handle_unit_update(self, value):
        """
        Handle the airflow unit, and show the airflow that waited for it.

        When the unit changes later, the new unit is shown with the next airflow, which is in that unit.
        """
        self._attr_native_unit_of_measurement = AIRFLOW_UNITS.get(value, UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR)
        self._unit_known = True
        if self._pending_value is not None:
            value, self._pending_value = self._pending_value, None
            super()._handle_update(value)


class ComfoConnectCO2Sensor(ComfoConnectSensor):
    """The CO2 level of a ComfoNet CO2 sensor, on the sensor's own device."""

    def __init__(self, ccb: ComfoConnectBridge, config_entry: ComfoConnectConfigEntry, serial_number: str, sensor_id: int) -> None:
        """Initialize the CO2 sensor with this serial number, that reports on this sensor id."""
        super().__init__(
            ccb,
            config_entry,
            ComfoconnectSensorEntityDescription(
                key=sensor_id,
                name=None,
                device_class=SensorDeviceClass.CO2,
                state_class=SensorStateClass.MEASUREMENT,
                native_unit_of_measurement=UnitOfRatio.PARTS_PER_MILLION,
                ccb_sensor=SENSORS[sensor_id],
            ),
        )
        # Follow the sensor, since its sensor id shifts when a sensor with a lower node id is removed.
        self._serial_number = serial_number
        self._attr_unique_id = f"{serial_number}-co2"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, serial_number)})

    @property
    def available(self) -> bool:
        """Available while the bridge has a session and the sensor is on the bus."""
        return super().available and self._ccb.is_on_bus(self._serial_number)
