"""Tests for aero.satellite connectivity to satellite catalogue, orbit and radio data.

All HTTP calls are mocked so the tests run offline and deterministically.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
import requests

from aero import __version__, satellite


def _mock_response(json_data=None, status_code=200, ok=True, text=""):
    resp = MagicMock()
    resp.json.return_value = json_data
    resp.status_code = status_code
    resp.ok = ok
    resp.text = text
    return resp


def _client(response):
    session = MagicMock()
    session.get.return_value = response
    return satellite.SatelliteClient(session=session), session


def test_own_session_sends_descriptive_user_agent():
    client = satellite.SatelliteClient()

    assert client.session.headers["User-Agent"] == (
        f"aero/{__version__} (https://github.com/charles2ke/aero)"
    )


def test_injected_session_keeps_its_user_agent():
    session = requests.Session()
    session.headers["User-Agent"] = "my-app/2.0"

    client = satellite.SatelliteClient(session=session)

    assert client.session is session
    assert session.headers["User-Agent"] == "my-app/2.0"


@pytest.mark.parametrize(
    "selector, param",
    [
        ({"norad_id": 25544}, {"CATNR": 25544}),
        ({"intdes": "1998-067A"}, {"INTDES": "1998-067A"}),
        ({"group": "amateur"}, {"GROUP": "amateur"}),
        ({"name": "NOAA 19"}, {"NAME": "NOAA 19"}),
    ],
)
def test_elements_selects_objects(selector, param):
    client, session = _client(_mock_response([{"OBJECT_NAME": "ISS (ZARYA)"}], text="[...]"))

    result = client.elements(**selector)

    assert result == [{"OBJECT_NAME": "ISS (ZARYA)"}]
    args, kwargs = session.get.call_args
    assert args[0] == satellite.CELESTRAK_GP_URL
    assert kwargs["params"] == {**param, "FORMAT": "json"}
    assert kwargs["timeout"] == satellite.DEFAULT_TIMEOUT


@pytest.mark.parametrize("selector", [{}, {"norad_id": 25544, "name": "ISS"}])
def test_elements_needs_exactly_one_selector(selector):
    client, session = _client(_mock_response([]))

    with pytest.raises(ValueError, match="exactly one"):
        client.elements(**selector)
    session.get.assert_not_called()


def test_elements_in_a_text_format():
    client, session = _client(_mock_response(text="ISS (ZARYA)\n1 25544U ...\n2 25544 ...\n"))

    result = client.elements(group="stations", fmt="TLE")

    assert result.startswith("ISS (ZARYA)")
    assert session.get.call_args.kwargs["params"] == {"GROUP": "stations", "FORMAT": "tle"}


@pytest.mark.parametrize("fmt, empty", [("json", []), ("tle", "")])
def test_query_matching_nothing_returns_empty_result(fmt, empty):
    client, _ = _client(_mock_response(status_code=404, ok=False, text="No GP data found"))

    assert client.elements(name="NO SUCH SATELLITE", fmt=fmt) == empty


def test_satcat_filters():
    client, session = _client(_mock_response([], text="[]"))

    client.satcat(name="STARLINK", payloads=True, on_orbit=True, active=True, max_results=5)

    args, kwargs = session.get.call_args
    assert args[0] == satellite.CELESTRAK_SATCAT_URL
    assert kwargs["params"] == {
        "NAME": "STARLINK",
        "PAYLOADS": 1,
        "ONORBIT": 1,
        "ACTIVE": 1,
        "MAX": 5,
        "FORMAT": "json",
    }


@pytest.mark.parametrize(
    "method, kwargs, path, params",
    [
        ("satnogs_satellites", {"norad_id": 25544}, "/satellites/", {"norad_cat_id": 25544}),
        (
            "transmitters",
            {"norad_id": 25544, "alive": True},
            "/transmitters/",
            {"satellite__norad_cat_id": 25544, "alive": "true"},
        ),
        ("transmitters", {"alive": False}, "/transmitters/", {"alive": "false"}),
        ("satnogs_tle", {"norad_id": 25544}, "/tle/", {"norad_cat_id": 25544}),
    ],
)
def test_satnogs_db_requests(method, kwargs, path, params):
    client, session = _client(_mock_response([{"name": "ISS"}]))

    assert getattr(client, method)(**kwargs) == [{"name": "ISS"}]
    args, call_kwargs = session.get.call_args
    assert args[0] == satellite.SATNOGS_DB_BASE_URL + path
    assert call_kwargs["params"] == {"format": "json", **params}


def test_observations_filters_and_times():
    client, session = _client(_mock_response([]))
    plus_two = timezone(timedelta(hours=2))

    client.observations(
        norad_id=25544,
        status="good",
        ground_station=2,
        start=datetime(2026, 12, 1),
        end=datetime(2026, 12, 2, 2, 30, tzinfo=plus_two),
    )

    args, kwargs = session.get.call_args
    assert args[0] == f"{satellite.SATNOGS_NETWORK_BASE_URL}/observations/"
    assert kwargs["params"] == {
        "format": "json",
        "satellite__norad_cat_id": 25544,
        "status": "good",
        "ground_station": 2,
        "start": "2026-12-01T00:00:00Z",
        "end": "2026-12-02T00:30:00Z",
    }


def test_error_response_raises():
    client, _ = _client(_mock_response(status_code=403, ok=False, text="Access denied"))

    with pytest.raises(satellite.SatelliteAPIError, match="status 403: Access denied"):
        client.elements(norad_id=25544)


def test_invalid_json_raises():
    response = _mock_response(text="<html>maintenance</html>")
    response.json.side_effect = ValueError("Expecting value")
    client, _ = _client(response)

    with pytest.raises(satellite.SatelliteAPIError, match="invalid JSON"):
        client.transmitters(norad_id=25544)


def test_request_exception_raises_satellite_error():
    session = MagicMock()
    session.get.side_effect = requests.ConnectionError("unreachable")
    client = satellite.SatelliteClient(session=session)

    with pytest.raises(satellite.SatelliteAPIError, match="unreachable"):
        client.observations(norad_id=25544)
