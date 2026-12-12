"""Series 3000i (cloud type AC3033) and AC1715 (cloud type Nala) on the Air+ cloud.

States are the shadows reported by a real AC3033/74 and AC1715/70, with names,
serials and identifiers replaced by synthetic values.
"""
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components.fan import FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from custom_components.philips_airplus import airmatters as api
from custom_components.philips_airplus.airmatters_coordinator import AirCloudCoordinator
from custom_components.philips_airplus.airmatters_model import (
    allowed_writes, current_mode, filter_info, model_config, power_is_on)
from custom_components.philips_airplus.airmatters_mqtt import AirCloudMQTT
from custom_components.philips_airplus.const import *
from custom_components.philips_airplus.fan import PhilipsAirplusFan
from custom_components.philips_airplus.sensor import ALL_SENSOR_DESCRIPTIONS, PhilipsAirplusSensor
from custom_components.philips_airplus.switch import ALL_SWITCH_DESCRIPTIONS, PhilipsAirplusSwitch

KEY = 'a_' + 'TestMixedAlphabet0123456789ABCDEF'[:32].ljust(32, 'Z')
CONNECTION = api.CloudConnection('test-ats.iot.eu-central-1.amazonaws.com', '/mqtt?test=1',
                                 'client_test', 'test_purifier')

AC3033_STATE = {
    "ConnectType": "Online", "DeviceVersion": "4.1.1", "StatusType": "status",
    "aiPattern": "quiet", "aqil": 0, "aqit": 1, "cl": False, "ddp": "2", "err": 0,
    "fltsts0": 36, "fltsts1": 3456, "fltsts2": 65535, "fltt1": "A3", "fltt2": "none",
    "flttotal0": 720, "flttotal1": 4800, "flttotal2": 65535, "iaql": 1,
    "language": "EN", "mode": "AG", "modelid": "AC3033/74", "name": "Living room",
    "om": "1", "pm25": 1, "pwr": "1", "rddp": "2", "rssi": -44, "tvoc": 1,
    "type": "AC3033", "uaset": "A", "uil": "0",
}
NALA_STATE = {
    "ConnectType": "Online", "D01-03": "Master Bedroom", "D01-04": "Nala",
    "D01-05": "AC1715/70", "D03-02": "ON", "D03-03": False, "D03-04": 0, "D03-05": 0,
    "D03-11": "A", "D03-12": "Auto General", "D03-13": "1", "D03-32": 1, "D03-33": 1,
    "D03-42": "IAI", "D05-02": "A3", "D05-07": 720, "D05-08": 4800, "D05-13": 38,
    "D05-14": 972, "StatusType": "status", "rssi": -44,
}


def test_both_types_are_accepted_only_with_their_own_models():
    assert model_config("AC3033/74", "AC3033")["name"] == "Philips Series 3000i (AC3033/74)"
    assert model_config("AC1715/70", "Nala")["name"] == "Philips Series 1000i (AC1715/70)"
    assert model_config("AC1715/70", "AC3033") == {}
    assert model_config("AC3033/74", "Nala") == {}
    assert model_config("AC3033/74", "Unicorn") == {}


@pytest.mark.parametrize("state,changes,expected", [
    (AC3033_STATE, {}, "Auto"),
    (AC3033_STATE, {"mode": "S", "om": "s"}, "Sleep"),
    (AC3033_STATE, {"mode": "M", "om": "2"}, "Speed 2"),
    (AC3033_STATE, {"mode": "T", "om": "t"}, "Turbo"),
    (AC3033_STATE, {"mode": "M", "om": "3"}, None),
    (NALA_STATE, {}, "Auto"),
    (NALA_STATE, {"D03-12": "Turbo", "D03-13": "t"}, "Turbo"),
    (NALA_STATE, {"D03-12": "Gentle/Speed 1"}, "Speed 1"),
    (NALA_STATE, {"D03-12": "Something new"}, None),
], ids=["3000i-auto", "3000i-sleep", "3000i-speed2", "3000i-turbo", "3000i-unknown",
        "nala-auto", "nala-turbo", "nala-speed1", "nala-unknown"])
def test_current_mode_matches_every_register_of_a_preset(state, changes, expected):
    model, kind = (("AC3033/74", "AC3033") if state is AC3033_STATE else ("AC1715/70", "Nala"))
    assert current_mode(model_config(model, kind), {**state, **changes}) == expected


def test_power_uses_each_types_own_values():
    ac3033 = model_config("AC3033/74", "AC3033")
    nala = model_config("AC1715/70", "Nala")
    assert power_is_on(ac3033, AC3033_STATE) is True
    assert power_is_on(ac3033, {**AC3033_STATE, "pwr": "0"}) is False
    assert power_is_on(nala, NALA_STATE) is True
    assert power_is_on(nala, {**NALA_STATE, "D03-02": "OFF"}) is False
    assert power_is_on(nala, {}) is None


def test_filters_use_each_types_registers():
    ac3033 = model_config("AC3033/74", "AC3033")
    nala = model_config("AC1715/70", "Nala")
    assert filter_info(AC3033_STATE, ac3033["filters"]) == {
        "clean_hours_total": 720.0, "clean_hours_remaining": 36.0, "clean_percentage": 5.0,
        "replace_hours_total": 4800.0, "replace_hours_remaining": 3456.0,
        "replace_percentage": 72.0}
    info = filter_info(NALA_STATE, nala["filters"])
    assert info["clean_hours_remaining"] == 38.0 and info["replace_percentage"] == 20.2


def test_allowed_writes_keep_types_apart():
    ac3033 = allowed_writes(model_config("AC3033/74", "AC3033"))
    assert (str, "1") in ac3033["pwr"] and (int, 1) not in ac3033["pwr"]
    assert (bool, True) in ac3033["cl"] and (int, 1) not in ac3033["cl"]
    nala = allowed_writes(model_config("AC1715/70", "Nala"))
    assert nala["D03-02"] == {(str, "ON"), (str, "OFF")}
    assert (str, "Auto General") in nala["D03-12"]


@pytest.mark.asyncio
@pytest.mark.parametrize("desired", [
    {"pwr": 1}, {"pwr": "2"}, {"mode": "X"}, {"fltsts0": 720}, {"cl": 1}, {},
])
async def test_mqtt_refuses_writes_outside_the_profile(desired):
    client = Mock(); client.publish.return_value.rc = 0
    transport = AirCloudMQTT(CONNECTION, Mock(), Mock(), client_factory=Mock(return_value=client))
    transport.connected = True
    with pytest.raises(api.AirCloudError):
        await transport.update(desired, allowed_writes(model_config("AC3033/74", "AC3033")))
    client.publish.assert_not_called()
    await transport.close()


def entry(model, kind):
    return ConfigEntry(domain=DOMAIN, title="Purifier", version=1, minor_version=1,
        unique_id="airplus_cloud:test_purifier", source="user", options={},
        discovery_keys={}, subentries_data=[], data={CONF_AUTH_MODE: AUTH_MODE_AIRPLUS_CLOUD,
        CONF_USER_ID: "test_uid", CONF_SIGNING_KEY: KEY, CONF_DEVICE_ID: "test_purifier",
        CONF_DEVICE_UUID: "test_purifier", CONF_DEVICE_NAME: "Purifier",
        CONF_DEVICE_MODEL: model, CONF_DEVICE_TYPE: kind})


async def coordinator_for(tmp_path, model, kind, state):
    hass = HomeAssistant(str(tmp_path)); config = entry(model, kind)
    with patch("custom_components.philips_airplus.airmatters_coordinator.async_get_clientsession",
               return_value=Mock()):
        coordinator = AirCloudCoordinator(hass, config)
    coordinator._client.devices = AsyncMock(return_value=[{"device_id": "test_purifier",
        "device_info": {"name": "Purifier", "type": kind, "modelid": model, "is_online": True}}])
    coordinator._client.connection = AsyncMock(return_value=CONNECTION)
    transport = Mock(connected=True)
    transport.connect = AsyncMock(); transport.close = AsyncMock(); transport.update = AsyncMock()

    def factory(connection, on_state, on_disconnect, **_):
        async def read():
            on_state(state)
            return state
        transport.read = AsyncMock(side_effect=read)
        return transport
    patcher = patch("custom_components.philips_airplus.airmatters_coordinator.AirCloudMQTT",
                    side_effect=factory)
    patcher.start()
    coordinator.data = await coordinator._async_update_data()
    return coordinator, config, transport, patcher


@pytest.mark.asyncio
@pytest.mark.parametrize("model,kind,state,off,sleep,led", [
    ("AC3033/74", "AC3033", AC3033_STATE, {"pwr": "0"},
     {"pwr": "1", "mode": "S", "om": "s"}, {"aqil": 100}),
    ("AC1715/70", "Nala", NALA_STATE, {"D03-02": "OFF"},
     {"D03-02": "ON", "D03-12": "Sleep"}, {"D03-05": 100}),
], ids=["3000i", "nala"])
async def test_entities_read_and_write_with_the_verified_payloads(
        tmp_path, model, kind, state, off, sleep, led):
    coordinator, config, transport, patcher = await coordinator_for(tmp_path, model, kind, state)
    try:
        fan = PhilipsAirplusFan(coordinator, config)
        assert fan.available and fan.is_on and fan.preset_mode == "Auto"
        assert fan.preset_modes == ["Auto", "Sleep", "Speed 1", "Speed 2", "Turbo"]
        pm25 = PhilipsAirplusSensor(coordinator, config, ALL_SENSOR_DESCRIPTIONS["pm25"])
        assert pm25.native_value == 1
        switch = PhilipsAirplusSwitch(coordinator, config, ALL_SWITCH_DESCRIPTIONS["led"])
        assert switch.is_on is False
        with patch.object(coordinator, "async_request_refresh", AsyncMock()):
            await fan.async_turn_off()
            await fan.async_set_preset_mode("Sleep")
            await switch.async_turn_on()
        sent = [call.args[0] for call in transport.update.await_args_list]
        assert sent == [off, sleep, led]
    finally:
        patcher.stop()
        await coordinator.async_shutdown()


@pytest.mark.asyncio
async def test_3000i_child_lock_and_gas_index(tmp_path):
    coordinator, config, transport, patcher = await coordinator_for(
        tmp_path, "AC3033/74", "AC3033", AC3033_STATE)
    try:
        lock = PhilipsAirplusSwitch(coordinator, config, ALL_SWITCH_DESCRIPTIONS["child_lock"])
        assert lock.is_on is False
        with patch.object(coordinator, "async_request_refresh", AsyncMock()):
            await lock.async_turn_on()
        assert transport.update.call_args.args[0] == {"cl": True}
        gas = PhilipsAirplusSensor(coordinator, config, ALL_SENSOR_DESCRIPTIONS["gas_index"])
        assert gas.native_value == 1
    finally:
        patcher.stop()
        await coordinator.async_shutdown()


def flow_for(tmp_path):
    from custom_components.philips_airplus.config_flow import PhilipsAirplusConfigFlow
    flow = PhilipsAirplusConfigFlow(); flow.hass = HomeAssistant(str(tmp_path))
    flow.hass.config_entries = Mock()
    flow.hass.async_create_task = Mock(side_effect=lambda job: None)
    flow._auth_mode = AUTH_MODE_AIRPLUS_CLOUD
    flow._email, flow._vtoken, flow._cloud_key = "user@example.com", "vtoken", KEY
    return flow


RECORDS = [{"device_id": "dev_a", "device_info": {"name": "Living", "type": "AC3033",
            "modelid": "AC3033/74"}},
           {"device_id": "dev_b", "device_info": {"name": "Bedroom", "type": "Nala",
            "modelid": "AC1715/70"}}]


async def login(flow, records=RECORDS):
    with patch("custom_components.philips_airplus.config_flow.async_get_clientsession",
               return_value=Mock()), \
         patch("custom_components.philips_airplus.config_flow.AirCloudOTP.verify",
               AsyncMock(return_value="test_uid")), \
         patch("custom_components.philips_airplus.config_flow.AirCloudClient.devices",
               AsyncMock(return_value=records)):
        return await flow.async_step_email_otp({"otp_code": "123456"})


@pytest.mark.asyncio
async def test_one_login_adds_every_purifier(tmp_path):
    flow = flow_for(tmp_path)
    result = await login(flow)
    assert result["type"] == "create_entry" and result["title"] == "Living"
    assert result["data"][CONF_DEVICE_TYPE] == "AC3033"
    # The other purifier gets its own entry through an import flow, same login.
    init = flow.hass.config_entries.flow.async_init
    init.assert_called_once()
    assert init.call_args.kwargs["context"] == {"source": "import"}
    imported = init.call_args.kwargs["data"]
    assert imported[CONF_DEVICE_UUID] == "dev_b" and imported[CONF_DEVICE_TYPE] == "Nala"
    assert imported[CONF_USER_ID] == "test_uid" and imported[CONF_SIGNING_KEY] == KEY


@pytest.mark.asyncio
async def test_login_skips_purifiers_already_set_up(tmp_path):
    from custom_components.philips_airplus.config_flow import PhilipsAirplusConfigFlow
    flow = flow_for(tmp_path)
    done = Mock(unique_id=f"{AUTH_MODE_AIRPLUS_CLOUD}:dev_a")
    with patch.object(PhilipsAirplusConfigFlow, "_async_current_entries", return_value=[done]):
        result = await login(flow)
    assert result["type"] == "create_entry" and result["title"] == "Bedroom"
    flow.hass.config_entries.flow.async_init.assert_not_called()
    both = [done, Mock(unique_id=f"{AUTH_MODE_AIRPLUS_CLOUD}:dev_b")]
    with patch.object(PhilipsAirplusConfigFlow, "_async_current_entries", return_value=both):
        result = await login(flow_for(tmp_path))
    assert result["type"] == "abort" and result["reason"] == "all_configured"


@pytest.mark.asyncio
async def test_import_step_creates_entry_and_validates_data(tmp_path):
    flow = flow_for(tmp_path)
    data = {CONF_AUTH_MODE: AUTH_MODE_AIRPLUS_CLOUD, CONF_DEVICE_ID: "dev_b",
            CONF_DEVICE_UUID: "dev_b", CONF_DEVICE_NAME: "Bedroom", CONF_USER_ID: "test_uid",
            CONF_SIGNING_KEY: KEY, CONF_DEVICE_MODEL: "AC1715/70", CONF_DEVICE_TYPE: "Nala"}
    result = await flow.async_step_import(dict(data))
    assert result["type"] == "create_entry" and result["data"] == data
    bad = await flow_for(tmp_path).async_step_import({**data, CONF_SIGNING_KEY: ""})
    assert bad["type"] == "abort" and bad["reason"] == "invalid_device"
    odd = await flow_for(tmp_path).async_step_import({**data, CONF_DEVICE_TYPE: "Unicorn"})
    assert odd["type"] == "abort" and odd["reason"] == "unsupported_model"


@pytest.mark.asyncio
@pytest.mark.parametrize("model,kind,state,mode_changes,percentage,set_to,payload", [
    ("AC3033/74", "AC3033", AC3033_STATE, {"mode": "M", "om": "2"}, 66, 33,
     {"pwr": "1", "mode": "M", "om": "1"}),
    ("AC3033/74", "AC3033", AC3033_STATE, {"mode": "T", "om": "t"}, 100, 66,
     {"pwr": "1", "mode": "M", "om": "2"}),
    ("AC1715/70", "Nala", NALA_STATE, {"D03-12": "Sleep"}, 25, 100,
     {"D03-02": "ON", "D03-12": "Turbo"}),
    ("AC1715/70", "Nala", NALA_STATE, {"D03-12": "Speed 2"}, 75, 30,
     {"D03-02": "ON", "D03-12": "Gentle/Speed 1"}),
], ids=["3000i-speed2", "3000i-turbo", "nala-sleep", "nala-speed2"])
async def test_fan_speed_steps(tmp_path, model, kind, state, mode_changes, percentage,
                               set_to, payload):
    coordinator, config, transport, patcher = await coordinator_for(
        tmp_path, model, kind, {**state, **mode_changes})
    try:
        fan = PhilipsAirplusFan(coordinator, config)
        assert fan.supported_features & FanEntityFeature.SET_SPEED
        assert fan.speed_count == len(coordinator._model_config["speeds"])
        assert fan.percentage == percentage
        with patch.object(coordinator, "async_request_refresh", AsyncMock()):
            await fan.async_set_percentage(set_to)
            await fan.async_set_percentage(0)
        sent = [call.args[0] for call in transport.update.await_args_list]
        assert sent == [payload, {kind == "AC3033" and "pwr" or "D03-02":
                                  kind == "AC3033" and "0" or "OFF"}]
    finally:
        patcher.stop()
        await coordinator.async_shutdown()


@pytest.mark.asyncio
async def test_fan_speed_is_none_in_auto_and_zero_when_off(tmp_path):
    coordinator, config, _transport, patcher = await coordinator_for(
        tmp_path, "AC3033/74", "AC3033", AC3033_STATE)
    try:
        fan = PhilipsAirplusFan(coordinator, config)
        assert fan.preset_mode == "Auto" and fan.percentage is None
        assert fan.extra_state_attributes["speed_names"] == ["Speed 1", "Speed 2", "Turbo"]
        coordinator._device_state = {**AC3033_STATE, "pwr": "0"}
        assert fan.percentage == 0
    finally:
        patcher.stop()
        await coordinator.async_shutdown()
