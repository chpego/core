"""Tests for the Balco 500 in the BLUETTI Modbus integration."""

from unittest.mock import patch

from bluetti_modbus_lib import AGGREGATE_SLAVE_ID, EXPANSION_PACK_FIRST_SLAVE_ID
from modbus_connection import ModbusTimeoutError
from modbus_connection.mock import MockModbusConnection
import pytest
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from homeassistant.components.bluetti_modbus import PLATFORMS
from homeassistant.components.bluetti_modbus.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from . import setup_integration
from .conftest import SERIAL


@pytest.mark.parametrize("platform", PLATFORMS)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_balco500_config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
    platform: Platform,
) -> None:
    """Only the entities a Balco 500 has readings for are created."""
    with patch("homeassistant.components.bluetti_modbus.PLATFORMS", [platform]):
        await setup_integration(hass, mock_balco500_config_entry)

    await snapshot_platform(
        hass, entity_registry, snapshot, mock_balco500_config_entry.entry_id
    )


async def test_device_info(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_balco500_config_entry: MockConfigEntry,
) -> None:
    """The device carries its own model, and no ARM version."""
    await setup_integration(hass, mock_balco500_config_entry)

    device_entry = device_registry.async_get_device_by_identifier(
        (DOMAIN, SERIAL), mock_balco500_config_entry.entry_id
    )
    assert device_entry is not None
    assert device_entry.name == "Balco 500"
    assert device_entry.model == "Balco 500"
    assert device_entry.model_id == "Balco500"
    assert (
        device_entry.sw_version == "DSP 50032.01.18, IoT 50013.02.15, BMS 50018.01.18"
    )


async def test_pack_units_are_not_read(
    hass: HomeAssistant,
    mock_modbus_connection: MockModbusConnection,
    mock_balco500_config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The pack summary and expansion packs are only read on a Balco 260."""
    for unit_id in (AGGREGATE_SLAVE_ID, EXPANSION_PACK_FIRST_SLAVE_ID):
        mock_modbus_connection.for_unit(unit_id).fail_requests(
            ModbusTimeoutError("timed out")
        )

    await setup_integration(hass, mock_balco500_config_entry)

    assert mock_balco500_config_entry.state is ConfigEntryState.LOADED
    assert "The battery pack summary is unavailable" not in caplog.text
    assert "Battery pack at unit" not in caplog.text
