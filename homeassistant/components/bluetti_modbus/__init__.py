"""Support for BLUETTI power stations over Modbus."""

from bluetti_modbus_lib import (
    AGGREGATE_SLAVE_ID,
    EXPANSION_PACK_FIRST_SLAVE_ID,
    MAX_BATTERY_PACKS,
)
from modbus_connection import ModbusError, ModbusTcpParams

from homeassistant.components.modbus import ModbusDeviceInUseError, async_get_unit
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr

from .const import (
    CONF_UNIT_ID,
    DOMAIN,
    SCAN_INTERVAL,
    SETTINGS_FIELDS,
    SETTINGS_SCAN_INTERVAL,
)
from .coordinator import (
    BluettiModbusConfigEntry,
    BluettiModbusDataUpdateCoordinator,
    BluettiModbusRuntimeData,
    is_unreachable,
)
from .device import (
    MODELS,
    bms_device,
    expansion_pack,
    identity_device,
    pack_summary,
    restricted_device,
)
from .entity import bluetti_modbus_device_info

PLATFORMS = [Platform.BINARY_SENSOR, Platform.NUMBER, Platform.SELECT, Platform.SENSOR]


async def async_setup_entry(
    hass: HomeAssistant, entry: BluettiModbusConfigEntry
) -> None:
    """Set up BLUETTI Modbus from a config entry."""
    params = ModbusTcpParams(host=entry.data[CONF_HOST], port=entry.data[CONF_PORT])
    try:
        unit = async_get_unit(hass, entry, params, entry.data[CONF_UNIT_ID])
    except ModbusDeviceInUseError as err:
        # The device is already in use over different link settings, which
        # one shared connection cannot honour.
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="link_settings_in_use",
        ) from err

    identity = identity_device(unit)
    try:
        await identity.async_update_with_retry()
    except ModbusError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key=(
                "device_unreachable" if is_unreachable(err) else "communication_error"
            ),
        ) from err
    model_id = identity.values["d_inverter_type"]
    if (model := MODELS.get(model_id)) is None:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="wrong_device",
        )

    summary = None
    packs = None
    if model.has_packs:
        summary = pack_summary(async_get_unit(hass, entry, params, AGGREGATE_SLAVE_ID))
        packs = {
            unit_id: expansion_pack(async_get_unit(hass, entry, params, unit_id))
            for unit_id in range(
                EXPANSION_PACK_FIRST_SLAVE_ID,
                EXPANSION_PACK_FIRST_SLAVE_ID + MAX_BATTERY_PACKS,
            )
        }

    coordinator = BluettiModbusDataUpdateCoordinator(
        hass,
        entry,
        restricted_device(unit, model),
        name="readings",
        update_interval=SCAN_INTERVAL,
        pack_summary=summary,
        packs=packs,
    )
    await coordinator.async_config_entry_first_refresh()
    settings_device = model.device_class(unit)
    # With the serial number, so settings only come from this entry's device.
    settings_device.restrict_fields(SETTINGS_FIELDS | {"d_serial"})
    settings = BluettiModbusDataUpdateCoordinator(
        hass,
        entry,
        settings_device,
        name="settings",
        update_interval=SETTINGS_SCAN_INTERVAL,
    )
    # Settings that can't be read leave only the numbers unavailable.
    await settings.async_refresh()

    # Firmware versions come from the first refresh's own values - device
    # identity, so they go on DeviceInfo rather than becoming sensors.
    values = coordinator.data
    sw_version = f"DSP {values['d_ver_dsp']}, IoT {values['d_iot_ver']}"
    # The Balco 500 has no ARM version.
    if "d_ver_arm" in values:
        sw_version = f"ARM {values['d_ver_arm']}, {sw_version}"
    # The built-in battery is a child device, which has no firmware of its own.
    bms = bms_device(unit, model)
    try:
        await bms.async_update_with_retry()
    except ModbusError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="battery_firmware_unreadable",
        ) from err
    if bms.values["b_ver_count"]:
        sw_version += f", BMS {bms.values['b_ver_1']}"

    # The first refresh only succeeds when this matches the entry's unique ID.
    serial = str(values["d_serial"])
    device_info = bluetti_modbus_device_info(
        serial,
        sw_version,
        host=entry.data[CONF_HOST],
        model=model.name,
        model_id=model_id,
    )
    # Registered up front: the built-in battery is a child of this device.
    device_entry = dr.async_get(hass).async_get_or_create_from_info(
        config_entry_id=entry.entry_id, device_info=device_info
    )
    entry.runtime_data = BluettiModbusRuntimeData(
        coordinator=coordinator,
        settings=settings,
        device_info=device_info,
        device_id=device_entry.id,
        serial=serial,
        fields=frozenset(model.device_class(unit).field_names()),
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(
    hass: HomeAssistant, entry: BluettiModbusConfigEntry
) -> None:
    """Unload a BLUETTI Modbus config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: BluettiModbusConfigEntry, device: dr.AnyDeviceEntry
) -> bool:
    """Allow removing a detached pack while another one blocks the cleanup."""
    if entry.state is not ConfigEntryState.LOADED:
        return False
    coordinator = entry.runtime_data.coordinator
    # Without the pack summary, which packs are attached is unknown.
    return (
        coordinator.last_update_success
        and "d_num_battery_packs" in coordinator.data
        and coordinator.is_detached_pack(device)
    )
