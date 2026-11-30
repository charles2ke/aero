"""Tests for aero.nasa connectivity to NASA program APIs.

All HTTP calls are mocked so the tests run offline and deterministically.
"""

import datetime
from unittest.mock import MagicMock, patch

import pytest

from aero import nasa


def _mock_response(json_data, status_code=200, ok=True, text=""):
    resp = MagicMock()
    resp.json.return_value = json_data
    resp.status_code = status_code
    resp.ok = ok
    resp.text = text
    return resp


def test_default_api_key_is_demo_key(monkeypatch):
    monkeypatch.delenv("NASA_API_KEY", raising=False)
    client = nasa.NASAClient()
    assert client.api_key == nasa.DEMO_KEY


def test_api_key_from_env(monkeypatch):
    monkeypatch.setenv("NASA_API_KEY", "abc123")
    client = nasa.NASAClient()
    assert client.api_key == "abc123"


def test_explicit_api_key_overrides_env(monkeypatch):
    monkeypatch.setenv("NASA_API_KEY", "abc123")
    client = nasa.NASAClient(api_key="explicit-key")
    assert client.api_key == "explicit-key"


def test_apod_latest_uses_science_nasa_without_api_key():
    session = MagicMock()
    session.get.return_value = _mock_response([{"title": "Latest"}, {"title": "Older"}])
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.apod()

    assert result == {"title": "Latest"}
    args, kwargs = session.get.call_args
    assert args[0] == nasa.NASA_APOD_API_URL
    assert kwargs["params"] == {"page": 1, "per_page": 1}


def test_apod_single_date_uses_yymmdd_path():
    session = MagicMock()
    session.get.return_value = _mock_response({"title": "A picture"})
    client = nasa.NASAClient(api_key="test-key", session=session)

    assert client.apod(date="2024-01-01") == {"title": "A picture"}
    args, kwargs = session.get.call_args
    assert args[0] == f"{nasa.NASA_APOD_API_URL}/240101"
    assert not kwargs["params"]

    client.apod(date=datetime.date(1995, 6, 16))
    args, _ = session.get.call_args
    assert args[0] == f"{nasa.NASA_APOD_API_URL}/950616"


def test_apod_date_range_uses_date_codes():
    session = MagicMock()
    session.get.return_value = _mock_response([{"title": "a"}, {"title": "b"}])
    client = nasa.NASAClient(session=session)

    result = client.apod(start_date="2026-09-01", end_date="2026-09-02")

    assert result == [{"title": "a"}, {"title": "b"}]
    args, kwargs = session.get.call_args
    assert args[0] == nasa.NASA_APOD_API_URL
    assert kwargs["params"] == {"date_from": "260901", "date_to": "260902"}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"date": "2024-01-01", "start_date": "2024-01-01"},
        {"end_date": "2024-01-01"},
        {"date": "01/01/2024"},
    ],
)
def test_apod_rejects_invalid_arguments(kwargs):
    client = nasa.NASAClient(session=MagicMock())

    with pytest.raises(ValueError):
        client.apod(**kwargs)


def test_apod_latest_with_no_entries_raises():
    session = MagicMock()
    session.get.return_value = _mock_response([])
    client = nasa.NASAClient(session=session)

    with pytest.raises(nasa.NASAAPIError):
        client.apod()


def test_mars_rover_photos_is_deprecated():
    session = MagicMock()
    session.get.return_value = _mock_response({"photos": []})
    client = nasa.NASAClient(api_key="test-key", session=session)

    with pytest.warns(DeprecationWarning, match="retired"):
        result = client.mars_rover_photos(rover="curiosity", sol=1000, camera="FHAZ")

    assert result == {"photos": []}
    args, kwargs = session.get.call_args
    assert args[0] == (
        f"{nasa.NASA_API_BASE_URL}/mars-photos/api/v1/rovers/curiosity/photos"
    )
    assert kwargs["params"]["sol"] == 1000
    assert kwargs["params"]["camera"] == "FHAZ"


def test_neo_feed():
    session = MagicMock()
    session.get.return_value = _mock_response({"near_earth_objects": {}})
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.neo_feed(start_date="2024-01-01", end_date="2024-01-02")

    assert result == {"near_earth_objects": {}}
    args, kwargs = session.get.call_args
    assert args[0] == f"{nasa.NASA_API_BASE_URL}/neo/rest/v1/feed"
    assert kwargs["params"]["start_date"] == "2024-01-01"
    assert kwargs["params"]["end_date"] == "2024-01-02"


def test_neo_lookup():
    session = MagicMock()
    session.get.return_value = _mock_response({"id": "3542519"})
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.neo_lookup("3542519")

    assert result == {"id": "3542519"}
    args, _ = session.get.call_args
    assert args[0] == f"{nasa.NASA_API_BASE_URL}/neo/rest/v1/neo/3542519"


def test_donki_notifications_uses_ccmc_without_api_key():
    session = MagicMock()
    session.get.return_value = _mock_response([{"messageType": "FLR"}])
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.donki_notifications(start_date="2024-01-01", end_date="2024-01-07")

    assert result == [{"messageType": "FLR"}]
    args, kwargs = session.get.call_args
    assert args[0] == "https://ccmc.gsfc.nasa.gov/DONKI-API/get/notifications"
    assert kwargs["params"] == {
        "type": "all",
        "startDate": "2024-01-01",
        "endDate": "2024-01-07",
    }


def test_epic_natural_images_with_date():
    session = MagicMock()
    session.get.return_value = _mock_response([{"identifier": "abc"}])
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.epic_natural_images(date="2024-01-01")

    assert result == [{"identifier": "abc"}]
    args, _ = session.get.call_args
    assert args[0] == f"{nasa.NASA_API_BASE_URL}/EPIC/api/natural/date/2024-01-01"


def test_epic_natural_images_without_date():
    session = MagicMock()
    session.get.return_value = _mock_response([])
    client = nasa.NASAClient(api_key="test-key", session=session)

    client.epic_natural_images()

    args, _ = session.get.call_args
    assert args[0] == f"{nasa.NASA_API_BASE_URL}/EPIC/api/natural"


def test_insight_weather():
    session = MagicMock()
    session.get.return_value = _mock_response({"sol_keys": []})
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.insight_weather()

    assert result == {"sol_keys": []}
    args, kwargs = session.get.call_args
    assert args[0] == f"{nasa.NASA_API_BASE_URL}/insight_weather/"
    assert kwargs["params"]["feedtype"] == "json"


def test_techport_projects_uses_techport_host_with_token(monkeypatch):
    monkeypatch.delenv("TECHPORT_API_TOKEN", raising=False)
    session = MagicMock()
    session.get.return_value = _mock_response({"projects": []})
    client = nasa.NASAClient(
        api_key="test-key", session=session, techport_token="tp-token"
    )

    result = client.techport_projects(updated_since="2024-01-01")

    assert result == {"projects": []}
    args, kwargs = session.get.call_args
    assert args[0] == f"{nasa.TECHPORT_API_BASE_URL}/projects"
    assert kwargs["params"] == {"updatedSince": "2024-01-01"}
    assert kwargs["headers"]["Authorization"] == "Bearer tp-token"


def test_techport_project_without_token(monkeypatch):
    monkeypatch.delenv("TECHPORT_API_TOKEN", raising=False)
    session = MagicMock()
    session.get.return_value = _mock_response({"project": {"id": 12345}})
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.techport_project(12345)

    assert result == {"project": {"id": 12345}}
    args, kwargs = session.get.call_args
    assert args[0] == f"{nasa.TECHPORT_API_BASE_URL}/projects/12345"
    assert "Authorization" not in kwargs["headers"]


def test_image_search():
    session = MagicMock()
    session.get.return_value = _mock_response({"collection": {"items": []}})
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.image_search("perseverance", media_type="image", page_size=5)

    assert result == {"collection": {"items": []}}
    args, kwargs = session.get.call_args
    assert args[0] == f"{nasa.NASA_IMAGE_LIBRARY_BASE_URL}/search"
    assert kwargs["params"] == {
        "q": "perseverance",
        "media_type": "image",
        "page_size": 5,
    }


def test_image_search_requires_a_parameter():
    with pytest.raises(ValueError):
        nasa.NASAClient(session=MagicMock()).image_search()


def test_eonet_events():
    session = MagicMock()
    session.get.return_value = _mock_response({"events": []})
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.eonet_events(limit=5, category="wildfires")

    assert result == {"events": []}
    args, kwargs = session.get.call_args
    assert args[0] == f"{nasa.EONET_BASE_URL}/events"
    assert kwargs["params"] == {"status": "open", "limit": 5, "category": "wildfires"}


def test_exoplanets():
    session = MagicMock()
    session.get.return_value = _mock_response([{"pl_name": "Kepler-22 b"}])
    client = nasa.NASAClient(api_key="test-key", session=session)

    result = client.exoplanets(query="select pl_name from ps")

    assert result == [{"pl_name": "Kepler-22 b"}]
    args, kwargs = session.get.call_args
    assert args[0] == nasa.EXOPLANET_ARCHIVE_BASE_URL
    assert kwargs["params"]["query"] == "select pl_name from ps"
    # The Exoplanet Archive does not require an API key.
    assert "api_key" not in kwargs["params"]


def test_error_response_raises():
    session = MagicMock()
    session.get.return_value = _mock_response(
        None, status_code=403, ok=False, text="Forbidden"
    )
    client = nasa.NASAClient(api_key="bad-key", session=session)

    with pytest.raises(nasa.NASAAPIError):
        client.apod()


def test_request_exception_raises_nasa_error():
    import requests

    session = MagicMock()
    session.get.side_effect = requests.ConnectionError("boom")
    client = nasa.NASAClient(api_key="test-key", session=session)

    with pytest.raises(nasa.NASAAPIError):
        client.apod()


def test_exoplanet_error_response_raises():
    session = MagicMock()
    session.get.return_value = _mock_response(
        None, status_code=500, ok=False, text="Internal Server Error"
    )
    client = nasa.NASAClient(api_key="test-key", session=session)

    with pytest.raises(nasa.NASAAPIError):
        client.exoplanets()
