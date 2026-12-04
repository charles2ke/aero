"""Tests for aero.tracking satellite tracking with the SGP4 propagator.

Reference values come from Vallado's SGP4 verification cases and from
Skyfield 1.55, an independent implementation, run on the same elements.
"""

import importlib.util
import sys
from datetime import datetime, timedelta, timezone

import pytest

from aero import tracking

needs_sgp4 = pytest.mark.skipif(
    importlib.util.find_spec("sgp4") is None, reason="needs the satellite extra"
)

UTC = timezone.utc

ISS_TLE = [
    "1 25544U 98067A   14020.93268519  .00009878  00000-0  18200-3 0  5082",
    "2 25544  51.6498 109.4756 0003572  55.9686 274.8005 15.49815350868473",
]

# The same elements as a CelesTrak JSON OMM record.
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

# A ground station the ISS passed over, and the time it was highest.
OBSERVER = (40.0, -75.0, 100.0)
WHEN = datetime(2014, 1, 21, 6, 28, tzinfo=UTC)


@needs_sgp4
@pytest.mark.parametrize(
    "minutes, position_km, velocity_km_s",
    [
        (0, (7022.46529266, -1400.08296755, 0.03995155), (1.893841015, 6.405893759, 4.534807250)),
        (
            360,
            (-7154.03120202, -3783.17682504, -3536.19412294),
            (4.741887409, -4.151817765, -2.093935425),
        ),
    ],
)
def test_state_vector_matches_vallado_verification(minutes, position_km, velocity_km_s):
    model = tracking.satrec(
        [
            "1 00005U 58002B   00179.78495062  .00000023  00000-0  28098-4 0  4753",
            "2 00005  34.2682 348.7242 1859667 331.7664  19.3264 10.82419157413667",
        ]
    )
    epoch = datetime(2000, 1, 1, tzinfo=UTC) + timedelta(days=178.78495062)

    position, velocity = tracking.state_vector(model, epoch + timedelta(minutes=minutes))

    assert position == pytest.approx([1000.0 * value for value in position_km], abs=0.01)
    assert velocity == pytest.approx([1000.0 * value for value in velocity_km_s], abs=1e-5)


@needs_sgp4
@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"EPOCH": "2014-01-20T22:23:04.000416Z"},
        {"NORAD_CAT_ID": 100123},
        {"NORAD_CAT_ID": 400000},
        {"MEAN_MOTION": "15.4981535", "NORAD_CAT_ID": "25544"},
    ],
)
def test_omm_records_match_the_tle(changes):
    expected = tracking.state_vector(ISS_TLE, WHEN)

    position, velocity = tracking.state_vector({**ISS_OMM, **changes}, WHEN)

    assert position == pytest.approx(expected[0], abs=1e-3)
    assert velocity == pytest.approx(expected[1], abs=1e-6)


@needs_sgp4
def test_tle_text_with_a_name_line():
    text = "ISS (ZARYA)\n" + "\n".join(ISS_TLE) + "\n"

    assert tracking.state_vector(text, WHEN) == tracking.state_vector(ISS_TLE, WHEN)


@needs_sgp4
@pytest.mark.parametrize(
    "elements, error, message",
    [
        ({**ISS_OMM, "EPHEMERIS_TYPE": 4}, ValueError, "SGP4-XP"),
        ({**ISS_OMM, "MEAN_ELEMENT_THEORY": "SGP4-XP"}, ValueError, "SGP4-XP"),
        ({**ISS_OMM, "MEAN_MOTION": None}, ValueError, "missing MEAN_MOTION"),
        ({**ISS_OMM, "EPOCH": "yesterday"}, ValueError, "EPOCH"),
        (["1 25544U", "2 25544"], ValueError, "69-character"),
        (42, TypeError, "elements"),
    ],
)
def test_satrec_rejects_unusable_elements(elements, error, message):
    with pytest.raises(error, match=message):
        tracking.satrec(elements)


@needs_sgp4
def test_subpoint_and_look_angles_match_skyfield():
    model = tracking.satrec(ISS_TLE)

    latitude, longitude, altitude = tracking.subpoint(model, WHEN)
    azimuth, elevation, distance, range_rate = tracking.look_angles(model, *OBSERVER, WHEN)

    # Skyfield's values. The small differences come from UT1 - UTC, which
    # aero.tracking ignores.
    assert latitude == pytest.approx(37.6158, abs=0.002)
    assert longitude == pytest.approx(-72.4211, abs=0.002)
    assert altitude == pytest.approx(417761.0, abs=20.0)
    assert azimuth == pytest.approx(138.949, abs=0.01)
    assert elevation == pytest.approx(47.827, abs=0.01)
    assert distance == pytest.approx(549997.0, abs=50.0)
    assert range_rate == pytest.approx(-80.13, abs=1.0)


@needs_sgp4
def test_naive_times_are_utc():
    naive = WHEN.replace(tzinfo=None)

    assert tracking.subpoint(ISS_TLE, naive) == tracking.subpoint(ISS_TLE, WHEN)


@needs_sgp4
def test_passes_match_skyfield_events():
    start = datetime(2014, 1, 21, tzinfo=UTC)

    found = tracking.passes(ISS_TLE, *OBSERVER, start=start, duration=12 * 3600.0, min_elevation=10.0)

    # Rise, culmination and set from Skyfield's find_events.
    expected = [
        ("06:24:47.92", "06:28:00.96", "06:31:15.18"),
        ("08:02:06.75", "08:04:55.25", "08:07:44.24"),
        ("09:41:19.84", "09:42:35.93", "09:43:52.27"),
        ("11:18:22.28", "11:20:27.85", "11:22:33.45"),
    ]
    assert len(found) == len(expected)
    for item, times in zip(found, expected):
        rise, peak, end = (datetime.fromisoformat(f"2014-01-21T{t}+00:00") for t in times)
        assert abs((item["rise_time"] - rise).total_seconds()) < 0.5
        assert abs((item["max_time"] - peak).total_seconds()) < 0.5
        assert abs((item["set_time"] - end).total_seconds()) < 0.5
        assert item["duration"] == pytest.approx((item["set_time"] - item["rise_time"]).total_seconds())
        assert 10.0 <= item["max_elevation"] <= 90.0
        assert 0.0 <= item["rise_azimuth"] < 360.0
    assert found[0]["max_elevation"] == pytest.approx(47.8, abs=0.1)


@needs_sgp4
def test_passes_cut_by_the_search_window():
    model = tracking.satrec(ISS_TLE)

    under_way = tracking.passes(
        model, *OBSERVER, start=datetime(2014, 1, 21, 6, 26, tzinfo=UTC), duration=600.0, min_elevation=10.0
    )
    unfinished = tracking.passes(
        model, *OBSERVER, start=datetime(2014, 1, 21, 6, 20, tzinfo=UTC), duration=360.0, min_elevation=10.0
    )

    assert under_way[0]["rise_time"] is None and under_way[0]["rise_azimuth"] is None
    assert under_way[0]["set_time"] is not None and under_way[0]["duration"] is None
    assert unfinished[0]["rise_time"] is not None
    assert unfinished[0]["set_time"] is None and unfinished[0]["duration"] is None


@needs_sgp4
def test_geostationary_satellite_never_sets():
    geo = {
        **ISS_OMM,
        "MEAN_MOTION": 1.00273791,
        "ECCENTRICITY": 0.0001,
        "INCLINATION": 0.05,
        "BSTAR": 0.0,
        "MEAN_MOTION_DOT": 0.0,
    }
    start = datetime(2014, 1, 21, tzinfo=UTC)
    _, longitude, _ = tracking.subpoint(geo, start)

    found = tracking.passes(geo, 0.0, longitude, 0.0, start=start, duration=86400.0)

    assert len(found) == 1
    assert found[0]["rise_time"] is None and found[0]["set_time"] is None
    assert found[0]["max_elevation"] > 85.0


@needs_sgp4
@pytest.mark.parametrize(
    "changes, message",
    [
        ({"duration": 0.0}, "duration"),
        ({"min_elevation": 90.0}, "min_elevation"),
        ({"latitude": 91.0}, "latitude"),
    ],
)
def test_passes_rejects_invalid_arguments(changes, message):
    arguments = {"latitude": 40.0, "longitude": -75.0, "start": WHEN, **changes}

    with pytest.raises(ValueError, match=message):
        tracking.passes(ISS_TLE, **arguments)


@needs_sgp4
def test_propagating_after_decay_raises():
    with pytest.raises(ValueError, match="decayed"):
        tracking.state_vector(ISS_TLE, datetime(2026, 12, 4, tzinfo=UTC))


def test_tracking_without_sgp4_explains_how_to_install_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "sgp4", None)

    with pytest.raises(ImportError, match=r"aero\[satellite\]"):
        tracking.satrec(ISS_TLE)


def test_doppler_corrections_for_an_approaching_satellite():
    frequency, range_rate = 437.8e6, -7000.0

    shift = tracking.doppler_shift(frequency, range_rate)
    transmit = tracking.uplink_frequency(frequency, range_rate)

    assert shift == pytest.approx(10222.4, abs=0.1)
    assert tracking.doppler_shift(frequency, -range_rate) == pytest.approx(-shift)
    assert tracking.downlink_frequency(frequency, range_rate) == pytest.approx(frequency + shift)
    # The satellite hears the corrected uplink on the nominal frequency.
    assert transmit < frequency
    assert transmit * (1.0 - range_rate / tracking.SPEED_OF_LIGHT) == pytest.approx(frequency)


def test_free_space_path_loss():
    near = tracking.free_space_path_loss(1000.0, 1e9)

    assert near == pytest.approx(92.448, abs=1e-3)
    assert tracking.free_space_path_loss(2000.0, 1e9) - near == pytest.approx(6.0206, abs=1e-4)


@pytest.mark.parametrize(
    "function, arguments",
    [
        (tracking.doppler_shift, (0.0, 100.0)),
        (tracking.uplink_frequency, (145.8e6, tracking.SPEED_OF_LIGHT)),
        (tracking.free_space_path_loss, (0.0, 1e9)),
        (tracking.free_space_path_loss, (1000.0, -1.0)),
    ],
)
def test_radio_functions_reject_impossible_values(function, arguments):
    with pytest.raises(ValueError):
        function(*arguments)
