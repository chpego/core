"""The device objects shared by setup and the config flow."""

from dataclasses import dataclass

from bluetti_modbus_lib import (
    AGGREGATE_SUMMARY_FIELDS,
    Balco260,
    Balco500,
    aggregate_pack_summary_component,
    battery_pack_component,
)
from modbus_connection import ModbusUnit

from .const import EXCLUDED_FIELDS, SETTINGS_FIELDS

type BalcoDevice = Balco260 | Balco500


@dataclass(frozen=True, kw_only=True)
class BluettiModbusModel:
    """A supported power station model."""

    name: str
    device_class: type[BalcoDevice]
    # Whether the pack summary and the expansion packs are read.
    has_packs: bool


# By the inverter type the device reports over Modbus.
MODELS: dict[str, BluettiModbusModel] = {
    "Balco260": BluettiModbusModel(
        name="Balco 260", device_class=Balco260, has_packs=True
    ),
    "Balco500": BluettiModbusModel(
        name="Balco 500", device_class=Balco500, has_packs=False
    ),
}


def identity_device(unit: ModbusUnit) -> Balco260:
    """Return a device restricted to the inverter type and serial number.

    Every supported model serves both at the same addresses, so they can be
    read before the model is known.
    """
    device = Balco260(unit)
    device.restrict_fields({"d_inverter_type", "d_serial"})
    return device


def restricted_device(unit: ModbusUnit, model: BluettiModbusModel) -> BalcoDevice:
    """Return the power station with EXCLUDED_FIELDS left out of its read plan.

    The settings are read on their own poll. The pack summary is left out
    too: it reads 0 at the device's own unit ID.
    """
    device = model.device_class(unit)
    left_out = EXCLUDED_FIELDS | SETTINGS_FIELDS | AGGREGATE_SUMMARY_FIELDS
    device.restrict_fields(
        name for name in device.field_names() if name not in left_out
    )
    return device


def settings_device(unit: ModbusUnit, model: BluettiModbusModel) -> BalcoDevice:
    """Return the power station restricted to its settings."""
    device = model.device_class(unit)
    # With the serial number, so settings only come from this entry's device.
    device.restrict_fields(SETTINGS_FIELDS | {"d_serial"})
    return device


def bms_device(unit: ModbusUnit, model: BluettiModbusModel) -> BalcoDevice:
    """Return the power station restricted to its battery's BMS version.

    Read once at setup: it only goes into the device's software version.
    """
    device = model.device_class(unit)
    device.restrict_fields({"b_ver_count", "b_ver_1"})
    return device


def pack_summary(unit: ModbusUnit) -> Balco260:
    """Return the pack summary read at the aggregate unit ID, 250.

    It covers every battery pack attached, the built-in one included. The
    whole block is read, in one request, including the fields without an
    entity.
    """
    return aggregate_pack_summary_component(unit)


def expansion_pack(unit: ModbusUnit) -> Balco260:
    """Return a BC260 expansion pack, read at its own unit ID."""
    return battery_pack_component(unit)
