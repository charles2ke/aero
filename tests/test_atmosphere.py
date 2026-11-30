import math

import pytest

from aero import atmosphere


def test_sea_level_conditions():
    assert atmosphere.temperature(0) == pytest.approx(288.15)
    assert atmosphere.pressure(0) == pytest.approx(101325.0)
    assert atmosphere.density(0) == pytest.approx(1.225, rel=1e-3)


def test_temperature_decreases_with_altitude_in_troposphere():
    t_ground = atmosphere.temperature(0)
    t_5000 = atmosphere.temperature(5000)
    t_11000 = atmosphere.temperature(11000)
    assert t_ground > t_5000 > t_11000
    assert t_11000 == pytest.approx(216.65)


def test_temperature_constant_in_lower_stratosphere():
    assert atmosphere.temperature(11000) == pytest.approx(216.65)
    assert atmosphere.temperature(15000) == pytest.approx(216.65)
    assert atmosphere.temperature(20000) == pytest.approx(216.65)


def test_pressure_decreases_monotonically():
    altitudes = [0, 1000, 5000, 11000, 15000, 20000]
    pressures = [atmosphere.pressure(a) for a in altitudes]
    assert pressures == sorted(pressures, reverse=True)


def test_pressure_known_value_at_11km():
    # Known ISA value at the tropopause is approximately 22632 Pa.
    assert atmosphere.pressure(11000) == pytest.approx(22632, rel=1e-3)


def test_density_known_value_at_11km():
    # Known ISA value at the tropopause is approximately 0.3639 kg/m^3.
    assert atmosphere.density(11000) == pytest.approx(0.3639, rel=1e-3)


def test_speed_of_sound_sea_level():
    assert atmosphere.speed_of_sound(0) == pytest.approx(340.3, rel=1e-3)


def test_negative_altitude_raises():
    with pytest.raises(ValueError):
        atmosphere.temperature(-100)
    with pytest.raises(ValueError):
        atmosphere.pressure(-100)


def test_altitude_above_model_limit_raises():
    for altitude in (atmosphere.MAX_ALTITUDE + 1, float("nan")):
        with pytest.raises(ValueError):
            atmosphere.temperature(altitude)
        with pytest.raises(ValueError):
            atmosphere.pressure(altitude)


@pytest.mark.parametrize(
    "altitude, temperature, pressure, density",
    [
        # Layer bases of the 1976 U.S. Standard Atmosphere (geopotential altitude).
        (20000, 216.65, 5474.889, 0.088035),
        (32000, 228.65, 868.0187, 0.013225),
        (47000, 270.65, 110.9063, 0.0014275),
        (51000, 270.65, 66.93887, 0.00086160),
        (71000, 214.65, 3.956420, 0.000064211),
        (84852, 186.946, 0.3734, 0.000006958),
    ],
)
def test_upper_layers_match_1976_standard_atmosphere(altitude, temperature, pressure, density):
    assert atmosphere.temperature(altitude) == pytest.approx(temperature, rel=1e-5)
    assert atmosphere.pressure(altitude) == pytest.approx(pressure, rel=1e-4)
    assert atmosphere.density(altitude) == pytest.approx(density, rel=1e-4)


def test_viscosity_matches_1976_standard_atmosphere():
    assert atmosphere.dynamic_viscosity(0) == pytest.approx(1.7894e-5, rel=1e-4)
    assert atmosphere.kinematic_viscosity(0) == pytest.approx(1.4607e-5, rel=1e-4)
    assert atmosphere.dynamic_viscosity(11000) == pytest.approx(1.4216e-5, rel=1e-4)


def test_viscosity_rejects_altitudes_outside_the_model():
    with pytest.raises(ValueError):
        atmosphere.dynamic_viscosity(-1)
    with pytest.raises(ValueError):
        atmosphere.kinematic_viscosity(atmosphere.MAX_ALTITUDE + 1)


def test_geometric_and_geopotential_altitude_conversions():
    # The model's 84,852 m geopotential ceiling is 86 km above sea level.
    assert atmosphere.geopotential_altitude(86000) == pytest.approx(84852, abs=0.1)
    assert atmosphere.density(atmosphere.geopotential_altitude(86000)) > 0
    assert atmosphere.geometric_altitude(84852) == pytest.approx(86000, abs=0.1)
    assert atmosphere.geopotential_altitude(0) == 0
    assert atmosphere.geometric_altitude(atmosphere.geopotential_altitude(12345.6)) == (
        pytest.approx(12345.6)
    )
    with pytest.raises(ValueError):
        atmosphere.geopotential_altitude(-atmosphere.EFFECTIVE_EARTH_RADIUS)
    with pytest.raises(ValueError):
        atmosphere.geometric_altitude(atmosphere.EFFECTIVE_EARTH_RADIUS)
