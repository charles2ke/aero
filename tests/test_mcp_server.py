"""Tests for aero.mcp_server, the satellite tools served over MCP.

The data client is mocked so the tests run offline and deterministically.
"""

import importlib.util
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, call

import pytest

from aero import mcp_server, tracking
from aero.satellite import SatelliteAPIError, SatelliteClient

needs_sgp4 = pytest.mark.skipif(
    importlib.util.find_spec("sgp4") is None, reason="needs the satellite extra"
)
needs_mcp = pytest.mark.skipif(
    importlib.util.find_spec("mcp") is None or importlib.util.find_spec("sgp4") is None,
    reason="needs the mcp extra",
)

ROOT = Path(__file__).resolve().parents[1]

ISS_TLE = [
    "1 25544U 98067A   14020.93268519  .00009878  00000-0  18200-3 0  5082",
    "2 25544  51.6498 109.4756 0003572  55.9686 274.8005 15.49815350868473",
]

ISS_OMM = {
    "OBJECT_NAME": "ISS (ZARYA)",
    "OBJECT_ID": "1998-067A",
    "EPOCH": "2014-01-20T22:23:04.000416",
    "MEAN_MOTION": 15.4981535,
    "ECCENTRICITY": 0.0003572,
    "INCLINATION": 51.6498,
    "RA_OF_ASC_NODE": 109.4756,
    "ARG_OF_PERICENTER": 55.9686,
    "MEAN_ANOMALY": 274.8005,
    "EPHEMERIS_TYPE": 0,
    "CLASSIFICATION_TYPE": "U",
    "NORAD_CAT_ID": 25544,
    "ELEMENT_SET_NO": 508,
    "REV_AT_EPOCH": 86847,
    "BSTAR": 0.000182,
    "MEAN_MOTION_DOT": 0.00009878,
    "MEAN_MOTION_DDOT": 0,
}

SATCAT = {
    "OBJECT_NAME": "ISS (ZARYA)",
    "OBJECT_ID": "1998-067A",
    "NORAD_CAT_ID": 25544,
    "OBJECT_TYPE": "PAY",
    "OPS_STATUS_CODE": "+",
    "OWNER": "ISS",
    "LAUNCH_DATE": "1998-11-20",
    "LAUNCH_SITE": "TYMSC",
    "DECAY_DATE": "",
    "PERIOD": "92.95",
    "INCLINATION": "51.63",
    "APOGEE": 422,
    "PERIGEE": 416,
    "RCS": None,
    "DATA_STATUS_CODE": "",
    "ORBIT_CENTER": "EA",
    "ORBIT_TYPE": "ORB",
}

SATNOGS_ENTRY = {"sat_id": "XSKZ-5603-1870-9019-3066", "norad_cat_id": 25544, "name": "ISS"}

TRANSMITTERS = [
    {
        "uuid": "a",
        "description": "Mode V/U FM",
        "type": "Transceiver",
        "status": "active",
        "alive": True,
        "uplink_low": 145990000,
        "uplink_high": None,
        "downlink_low": 437800000,
        "downlink_high": None,
        "mode": "FM",
        "baud": None,
        "invert": False,
        "service": "Amateur",
    },
    {
        "uuid": "b",
        "description": "APRS digipeater",
        "type": "Transceiver",
        "status": "inactive",
        "alive": False,
        "uplink_low": 145825000,
        "uplink_high": None,
        "downlink_low": 145825000,
        "downlink_high": None,
        "mode": "AFSK",
        "baud": 1200,
        "invert": False,
        "service": "Amateur",
    },
]

OBSERVATION = {
    "id": 123456,
    "start": "2026-12-01T10:00:00Z",
    "end": "2026-12-01T10:10:00Z",
    "ground_station": 7,
    "station_name": "Example station",
    "status": "good",
    "transmitter_description": "Mode V/U FM",
    "transmitter_mode": "FM",
    "observation_frequency": 437800000,
    "max_altitude": 45.0,
    "waterfall": "https://example.org/waterfall.png",
    "payload": "https://example.org/audio.ogg",
    "archive_url": None,
    "demoddata": [{"payload_demod": "https://example.org/frame-1"}],
}

# A ground station the ISS passed over, and the time it was highest.
OBSERVER = {"latitude": 40.0, "longitude": -75.0, "altitude": 100.0}
WHEN = "2014-01-21T06:28:00Z"


def _client():
    client = MagicMock(spec=SatelliteClient)
    client.elements.return_value = [ISS_OMM]
    client.satnogs_tle.return_value = []
    client.satcat.return_value = [SATCAT]
    client.satnogs_satellites.return_value = [SATNOGS_ENTRY]
    client.transmitters.return_value = TRANSMITTERS
    client.observations.return_value = [OBSERVATION, {**OBSERVATION, "id": 123457}]
    return client


def _session(server, action):
    import anyio
    from mcp import Client

    async def run():
        async with Client(server) as client:
            return await action(client)

    return anyio.run(run)


@pytest.mark.parametrize(
    "query, selector",
    [
        ("ISS", {"name": "ISS"}),
        ("25544", {"norad_id": 25544}),
        ("1998-067a", {"intdes": "1998-067A"}),
        ("2024-149", {"intdes": "2024-149"}),
    ],
)
def test_search_by_name_number_or_designator(query, selector):
    client = _client()

    result = mcp_server.SatelliteTools(client).search_satellites(query)

    client.elements.assert_called_once_with(**selector)
    assert result["count"] == 1
    assert result["satellites"] == [
        {
            "norad_id": 25544,
            "name": "ISS (ZARYA)",
            "international_designator": "1998-067A",
            "epoch": "2014-01-20T22:23:04Z",
            "period_minutes": 92.91,
            "inclination_deg": 51.65,
        }
    ]


def test_search_limits_results_and_explains_empty_ones():
    client = _client()
    client.elements.return_value = [{**ISS_OMM, "NORAD_CAT_ID": number} for number in (1, 2, 3)]
    tools = mcp_server.SatelliteTools(client)

    limited = tools.search_satellites("ISS", limit=2)
    client.elements.return_value = []
    empty = tools.search_satellites("NO SUCH SATELLITE")

    assert limited["count"] == 3 and limited["truncated"] is True
    assert [item["norad_id"] for item in limited["satellites"]] == [1, 2]
    assert empty["count"] == 0 and empty["satellites"] == []
    assert "SatNOGS" in empty["notes"][0]


def test_search_caches_complete_results_by_normalized_selector():
    client = _client()
    client.elements.return_value = [
        {**ISS_OMM, "NORAD_CAT_ID": number} for number in (1, 2, 3)
    ]
    tools = mcp_server.SatelliteTools(client)

    limited = tools.search_satellites(" ISS ", limit=1)
    complete = tools.search_satellites("iss", limit=3)

    client.elements.assert_called_once_with(name="ISS")
    assert limited["count"] == 3 and len(limited["satellites"]) == 1
    assert complete["count"] == 3 and len(complete["satellites"]) == 3


def test_search_caches_empty_results():
    client = _client()
    client.elements.return_value = []
    tools = mcp_server.SatelliteTools(client)

    first = tools.search_satellites("NO SUCH SATELLITE")
    client.elements.return_value = [ISS_OMM]
    second = tools.search_satellites("NO SUCH SATELLITE")

    client.elements.assert_called_once_with(name="NO SUCH SATELLITE")
    assert first["count"] == second["count"] == 0


def test_numeric_search_reuses_cached_celestrak_elements():
    client = _client()
    tools = mcp_server.SatelliteTools(client)

    tools.search_satellites("ISS")
    numeric = tools.search_satellites("025544")

    client.elements.assert_called_once_with(name="ISS")
    assert numeric["count"] == 1
    assert numeric["satellites"][0]["norad_id"] == 25544


@needs_sgp4
def test_found_elements_are_reused():
    client = _client()
    tools = mcp_server.SatelliteTools(client)

    tools.search_satellites("ISS")
    tools.orbital_elements(25544)
    tools.satellite_position(25544, time=WHEN)

    assert client.elements.call_count == 1


@needs_sgp4
def test_elements_are_fetched_again_after_the_cache_expires():
    client = _client()
    tools = mcp_server.SatelliteTools(client, cache_ttl=0.0)

    tools.orbital_elements(25544)
    tools.orbital_elements(25544)

    assert client.elements.call_count == 2


def test_concurrent_element_lookups_share_a_fetch():
    client = _client()
    entered_fetch = threading.Event()
    release_fetch = threading.Event()

    def fetch(**kwargs):
        entered_fetch.set()
        release_fetch.wait()
        return [ISS_OMM]

    client.elements.side_effect = fetch
    tools = mcp_server.SatelliteTools(client)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(tools._elements, 25544)
        assert entered_fetch.wait(timeout=2)
        second_started = threading.Event()

        def lookup():
            second_started.set()
            return tools._elements(25544)

        second = pool.submit(lookup)
        try:
            assert second_started.wait(timeout=2)
            time.sleep(0.05)
            assert client.elements.call_count == 1
        finally:
            release_fetch.set()
        assert first.result(timeout=2)[1]["elements"] == second.result(timeout=2)[1]["elements"]

    assert client.elements.call_count == 1


def test_satellite_info_combines_catalogue_and_satnogs():
    result = mcp_server.SatelliteTools(_client()).satellite_info(25544)

    assert result["catalogue"] == {
        "name": "ISS (ZARYA)",
        "international_designator": "1998-067A",
        "object_type": "payload",
        "operational_status": "operational",
        "owner": "ISS",
        "launch_date": "1998-11-20",
        "launch_site": "TYMSC",
        "decay_date": None,
        "period_minutes": 92.95,
        "inclination_deg": 51.63,
        "apogee_km": 422.0,
        "perigee_km": 416.0,
        "radar_cross_section_m2": None,
    }
    assert result["satnogs"] == SATNOGS_ENTRY
    assert result["warnings"] == []


def test_satellite_info_when_sources_fail_or_know_nothing():
    client = _client()
    client.satnogs_satellites.side_effect = SatelliteAPIError("SatNOGS DB is down")
    tools = mcp_server.SatelliteTools(client)

    partial = tools.satellite_info(25544)
    client.satcat.side_effect = SatelliteAPIError("CelesTrak is down")
    with pytest.raises(SatelliteAPIError, match="CelesTrak is down; SatNOGS DB: SatNOGS DB is down"):
        tools.satellite_info(25544)
    client.satcat.side_effect = None
    client.satcat.return_value = []
    client.satnogs_satellites.side_effect = None
    client.satnogs_satellites.return_value = []
    with pytest.raises(ValueError, match="No satellite"):
        tools.satellite_info(25544)

    assert partial["catalogue"]["name"] == "ISS (ZARYA)"
    assert partial["satnogs"] is None
    assert partial["warnings"] == ["SatNOGS DB: SatNOGS DB is down"]


@needs_sgp4
def test_orbital_elements_describe_the_orbit():
    result = mcp_server.SatelliteTools(_client()).orbital_elements(25544)

    assert result["source"] == "CelesTrak"
    assert result["epoch"] == "2014-01-20T22:23:04Z"
    assert result["elements"] == ISS_OMM
    assert result["period_minutes"] == pytest.approx(92.914, abs=1e-3)
    assert result["inclination_deg"] == 51.6498
    assert result["eccentricity"] == 0.0003572
    assert result["perigee_altitude_km"] == pytest.approx(415.3, abs=0.1)
    assert result["apogee_altitude_km"] == pytest.approx(420.2, abs=0.1)


@needs_sgp4
@pytest.mark.parametrize("celestrak", [[], SatelliteAPIError("CelesTrak is down")])
def test_elements_fall_back_to_satnogs(celestrak):
    client = _client()
    if isinstance(celestrak, Exception):
        client.elements.side_effect = celestrak
    else:
        client.elements.return_value = celestrak
    client.satnogs_tle.return_value = [
        {"tle0": "0 ISS (ZARYA)", "tle1": ISS_TLE[0], "tle2": ISS_TLE[1]}
    ]

    result = mcp_server.SatelliteTools(client).orbital_elements(25544)

    client.satnogs_tle.assert_called_once_with(norad_id=25544)
    assert result["source"] == "SatNOGS DB"
    assert result["name"] == "ISS (ZARYA)"
    assert result["elements"] == ISS_TLE


def test_missing_elements():
    client = _client()
    client.elements.return_value = []
    tools = mcp_server.SatelliteTools(client)

    with pytest.raises(ValueError, match="No orbital elements"):
        tools.orbital_elements(99999)
    client.elements.side_effect = SatelliteAPIError("CelesTrak is down")
    client.satnogs_tle.side_effect = SatelliteAPIError("SatNOGS DB is down")
    with pytest.raises(SatelliteAPIError, match="CelesTrak is down; SatNOGS DB is down"):
        tools.orbital_elements(99999)


@needs_sgp4
def test_satellite_position_from_a_ground_station():
    result = mcp_server.SatelliteTools(_client()).satellite_position(
        25544, time=WHEN, observer_latitude=40.0, observer_longitude=-75.0, observer_altitude=100.0
    )

    assert result["time"] == WHEN
    assert result["latitude_deg"] == pytest.approx(37.6158, abs=0.002)
    assert result["longitude_deg"] == pytest.approx(-72.4211, abs=0.002)
    assert result["altitude_km"] == pytest.approx(417.76, abs=0.02)
    assert result["speed_km_s"] == pytest.approx(7.667, abs=0.001)
    assert result["observer"]["azimuth_deg"] == pytest.approx(138.95, abs=0.01)
    assert result["observer"]["elevation_deg"] == pytest.approx(47.83, abs=0.01)
    assert result["observer"]["above_horizon"] is True
    assert result["notes"] == []


@needs_sgp4
def test_results_far_from_the_element_epoch_carry_a_note():
    result = mcp_server.SatelliteTools(_client()).satellite_position(
        25544, time="2014-03-01T00:00:00Z"
    )

    assert "39 days" in result["notes"][0]


@pytest.mark.parametrize(
    "tool, arguments, message",
    [
        ("search_satellites", {"query": " "}, "query"),
        ("orbital_elements", {"norad_id": 0}, "norad_id"),
        ("satellite_position", {"norad_id": 25544, "observer_latitude": 40.0}, "both"),
        (
            "satellite_position",
            {"norad_id": 25544, "observer_latitude": 95.0, "observer_longitude": 0.0},
            "latitude",
        ),
        ("satellite_position", {"norad_id": 25544, "time": "tomorrow"}, "ISO 8601"),
        ("predict_passes", {"norad_id": 25544, **OBSERVER, "hours": 0}, "hours must be positive"),
        ("predict_passes", {"norad_id": 25544, **OBSERVER, "hours": 241}, "hours"),
        ("predict_passes", {"norad_id": 25544, **OBSERVER, "max_passes": 0}, "max_passes"),
        ("predict_passes", {"norad_id": 25544, **OBSERVER, "altitude": 400000.0}, "altitude"),
        ("doppler_frequencies", {"norad_id": 25544, **OBSERVER, "frequency_hz": 0}, "frequency_hz"),
        ("satnogs_observations", {"norad_id": 25544, "limit": 26}, "limit"),
    ],
)
def test_invalid_arguments_are_rejected_before_any_request(tool, arguments, message):
    client = _client()

    with pytest.raises(ValueError, match=message):
        getattr(mcp_server.SatelliteTools(client), tool)(**arguments)
    assert client.mock_calls == []


@needs_sgp4
def test_predict_passes_over_a_ground_station():
    result = mcp_server.SatelliteTools(_client()).predict_passes(
        25544, **OBSERVER, start="2014-01-21T00:00:00Z", hours=12, max_passes=2
    )

    first = result["passes"][0]
    assert result["count"] == 4 and result["truncated"] is True and len(result["passes"]) == 2
    assert result["end"] == "2014-01-21T12:00:00Z"
    # Skyfield finds 06:24:47.92, 06:28:00.96 and 06:31:15.18.
    assert (first["rise_time"], first["max_time"], first["set_time"]) == (
        "2014-01-21T06:24:48Z",
        "2014-01-21T06:28:01Z",
        "2014-01-21T06:31:15Z",
    )
    assert first["max_elevation_deg"] == pytest.approx(47.8, abs=0.1)
    assert first["duration_s"] == pytest.approx(387.0, abs=1.0)
    assert result["notes"] == []


def test_radio_transmitters():
    tools = mcp_server.SatelliteTools(_client())

    active = tools.radio_transmitters(25544)
    every = tools.radio_transmitters(25544, active_only=False)

    assert active["count"] == 1 and every["count"] == 2
    assert active["transmitters"][0]["downlink_low_hz"] == 437800000
    assert active["transmitters"][0]["uplink_low_hz"] == 145990000
    assert active["source"] == "SatNOGS DB (CC BY-SA 4.0)"


@needs_sgp4
def test_doppler_frequencies_for_active_transmitters():
    result = mcp_server.SatelliteTools(_client()).doppler_frequencies(25544, **OBSERVER, time=WHEN)

    (channel,) = result["frequencies"]
    expected_shift = -437.8e6 * result["range_rate_km_s"] * 1000.0 / tracking.SPEED_OF_LIGHT
    assert result["range_rate_km_s"] < 0.0
    assert channel["doppler_low_hz"] == pytest.approx(expected_shift, abs=1.0)
    assert channel["receive_low_hz"] == channel["downlink_low_hz"] + channel["doppler_low_hz"]
    assert channel["transmit_low_hz"] < channel["uplink_low_hz"]
    assert channel["path_loss_low_db"] == pytest.approx(
        tracking.free_space_path_loss(result["range_km"] * 1000.0, 437.8e6), abs=0.1
    )
    assert result["above_horizon"] is True and result["notes"] == []


@needs_sgp4
def test_doppler_for_a_given_frequency_below_the_horizon():
    client = _client()

    result = mcp_server.SatelliteTools(client).doppler_frequencies(
        25544, **OBSERVER, time="2014-01-21T07:00:00Z", frequency_hz=145.8e6
    )

    client.transmitters.assert_not_called()
    assert result["frequencies"][0]["description"] == "Requested frequency"
    assert result["above_horizon"] is False
    assert "below the horizon" in result["notes"][0]


@needs_sgp4
def test_doppler_without_active_transmitters_explains_what_to_do():
    client = _client()
    client.transmitters.return_value = [TRANSMITTERS[1]]

    result = mcp_server.SatelliteTools(client).doppler_frequencies(25544, **OBSERVER, time=WHEN)

    assert result["frequencies"] == []
    assert "frequency_hz" in result["notes"][0]


def test_satnogs_observations():
    client = _client()
    tools = mcp_server.SatelliteTools(client)

    good = tools.satnogs_observations(25544, limit=1)
    every = tools.satnogs_observations(25544, status="all")

    first, second = client.observations.call_args_list
    assert first == call(norad_id=25544, status="good")
    assert isinstance(second.kwargs["end"], datetime) and "status" not in second.kwargs
    assert good["count"] == 1 and every["count"] == 2
    assert good["observations"][0] == {
        "id": 123456,
        "url": "https://network.satnogs.org/observations/123456/",
        "start": "2026-12-01T10:00:00Z",
        "end": "2026-12-01T10:10:00Z",
        "status": "good",
        "ground_station": 7,
        "station_name": "Example station",
        "transmitter": "Mode V/U FM",
        "mode": "FM",
        "frequency_hz": 437800000,
        "max_elevation_deg": 45.0,
        "waterfall": "https://example.org/waterfall.png",
        "audio": "https://example.org/audio.ogg",
        "archive_url": None,
        "decoded_data_count": 1,
    }


@needs_mcp
def test_server_lists_read_only_tools_with_described_parameters():
    server = mcp_server.create_server(mcp_server.SatelliteTools(_client()))

    tools = _session(server, lambda client: client.list_tools()).tools

    assert [tool.name for tool in tools] == [
        "search_satellites",
        "satellite_info",
        "orbital_elements",
        "satellite_position",
        "predict_passes",
        "radio_transmitters",
        "doppler_frequencies",
        "satnogs_observations",
    ]
    for tool in tools:
        assert tool.title and tool.description
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.open_world_hint is True
        properties = tool.input_schema["properties"]
        assert properties and all(item.get("description") for item in properties.values())
        assert tool.output_schema["type"] == "object"


@needs_mcp
def test_tool_call_returns_the_result_as_structured_content():
    tools = mcp_server.SatelliteTools(_client())
    server = mcp_server.create_server(tools)
    arguments = {"norad_id": 25544, **OBSERVER, "start": "2014-01-21T00:00:00Z", "hours": 12}

    result = _session(server, lambda client: client.call_tool("predict_passes", arguments))

    assert result.is_error is False
    assert result.structured_content == tools.predict_passes(**arguments)


@needs_mcp
@pytest.mark.parametrize(
    "arguments, failure, message",
    [
        ({"norad_id": 25544, "latitude": 95.0, "longitude": 0.0}, None, "latitude must be between"),
        ({"norad_id": 25544, "latitude": 40.0, "longitude": -75.0}, "CelesTrak is down", "CelesTrak is down"),
    ],
)
def test_tool_errors_reach_the_assistant(arguments, failure, message):
    client = _client()
    if failure:
        client.elements.side_effect = SatelliteAPIError(failure)
    server = mcp_server.create_server(mcp_server.SatelliteTools(client))

    result = _session(server, lambda session: session.call_tool("predict_passes", arguments))

    assert result.is_error is True
    assert message in result.content[0].text


@needs_mcp
def test_python_m_serves_over_stdio(tmp_path):
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=sys.executable, args=["-m", "aero.mcp_server"], cwd=ROOT)
    errors = tmp_path / "stderr.txt"

    async def run():
        with errors.open("w") as errlog:
            async with stdio_client(params, errlog=errlog) as (read, write):
                async with ClientSession(read, write) as session:
                    return await session.initialize(), await session.list_tools()

    initialized, listed = anyio.run(run)

    assert initialized.server_info.name == mcp_server.SERVER_NAME
    assert len(listed.tools) == 8
    assert "Warning" not in errors.read_text()


@pytest.mark.parametrize(
    "argv, expected",
    [
        ([], call()),
        (
            ["--transport", "streamable-http", "--host", "0.0.0.0", "--port", "9000"],
            call(transport="streamable-http", host="0.0.0.0", port=9000),
        ),
    ],
)
def test_main_runs_the_chosen_transport(monkeypatch, argv, expected):
    server = MagicMock()
    monkeypatch.setattr(mcp_server, "create_server", lambda: server)

    mcp_server.main(argv)

    assert server.run.call_args == expected


def test_package_imports_without_the_optional_extras():
    code = (
        "import sys\n"
        "for name in ('mcp', 'pydantic', 'sgp4'):\n"
        "    sys.modules[name] = None\n"
        "import aero, aero.mcp_server\n"
        "try:\n"
        "    aero.mcp_server.create_server()\n"
        "except ImportError as exc:\n"
        "    print(exc)\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=ROOT
    )

    assert "aero[mcp]" in result.stdout
