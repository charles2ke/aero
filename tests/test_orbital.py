import math

import pytest

from aero import orbital


def test_circular_orbital_velocity_low_earth_orbit():
    radius = orbital.EARTH_RADIUS + 400000.0  # 400 km altitude, like the ISS
    v = orbital.circular_orbital_velocity(orbital.EARTH_MU, radius)
    # ISS orbital speed is approximately 7.66 km/s.
    assert v == pytest.approx(7660, rel=1e-2)


def test_orbital_velocity_matches_circular_case():
    radius = orbital.EARTH_RADIUS + 400000.0
    v_vis_viva = orbital.orbital_velocity(orbital.EARTH_MU, radius, radius)
    v_circular = orbital.circular_orbital_velocity(orbital.EARTH_MU, radius)
    assert v_vis_viva == pytest.approx(v_circular)


def test_orbital_period_matches_known_value():
    # Geostationary orbit period should be one sidereal day (~86164 s).
    geo_radius = 42164000.0
    period = orbital.orbital_period(orbital.EARTH_MU, geo_radius)
    assert period == pytest.approx(86164, rel=1e-3)


def test_escape_velocity_earth_surface():
    v_esc = orbital.escape_velocity(orbital.EARTH_MU, orbital.EARTH_RADIUS)
    assert v_esc == pytest.approx(11186, rel=1e-3)


def test_escape_velocity_is_sqrt2_times_circular_velocity():
    radius = orbital.EARTH_RADIUS + 400000.0
    v_circular = orbital.circular_orbital_velocity(orbital.EARTH_MU, radius)
    v_esc = orbital.escape_velocity(orbital.EARTH_MU, radius)
    assert v_esc == pytest.approx(v_circular * math.sqrt(2))


@pytest.mark.parametrize("radius", [0, -1])
def test_non_positive_radius_raises(radius):
    with pytest.raises(ValueError):
        orbital.circular_orbital_velocity(orbital.EARTH_MU, radius)
    with pytest.raises(ValueError):
        orbital.escape_velocity(orbital.EARTH_MU, radius)


def test_hohmann_transfer_to_geostationary_altitude():
    # 400 km to 35,786 km altitude above a 6,371 km mean Earth radius.
    initial, final = 6771000.0, 42157000.0
    burn1, burn2 = orbital.hohmann_delta_v(orbital.EARTH_MU, initial, final)
    assert burn1 == pytest.approx(2399, abs=1)
    assert burn2 == pytest.approx(1457, abs=1)


def test_hohmann_transfer_time_is_half_the_transfer_orbit():
    seconds = orbital.hohmann_transfer_time(orbital.EARTH_MU, 6571000.0, 42157000.0)
    assert seconds == pytest.approx(18923.6, abs=0.1)


def test_hohmann_lowering_an_orbit_reverses_the_burns():
    low, high = orbital.EARTH_RADIUS + 400000.0, 42164000.0
    raise_burns = orbital.hohmann_delta_v(orbital.EARTH_MU, low, high)
    lower_burns = orbital.hohmann_delta_v(orbital.EARTH_MU, high, low)
    assert lower_burns == pytest.approx(raise_burns[::-1])
    assert all(burn > 0 for burn in lower_burns)


def test_hohmann_between_equal_orbits_needs_no_burns():
    radius = orbital.EARTH_RADIUS + 400000.0
    assert orbital.hohmann_delta_v(orbital.EARTH_MU, radius, radius) == pytest.approx(
        (0.0, 0.0), abs=1e-9
    )


@pytest.mark.parametrize(
    "mu, initial, final",
    [(0, 7e6, 4e7), (orbital.EARTH_MU, 0, 4e7), (orbital.EARTH_MU, 7e6, -1)],
)
def test_hohmann_rejects_invalid_inputs(mu, initial, final):
    with pytest.raises(ValueError):
        orbital.hohmann_delta_v(mu, initial, final)
    with pytest.raises(ValueError):
        orbital.hohmann_transfer_time(mu, initial, final)
