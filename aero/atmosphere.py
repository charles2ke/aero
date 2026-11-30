"""Standard atmosphere model from sea level to 86 km.

Implements the seven layers of the 1976 U.S. Standard Atmosphere from sea
level to 84,852 m geopotential altitude (86 km geometric altitude). Below
32 km it is identical to the International Standard Atmosphere (ISA).
Within each layer the temperature varies linearly with geopotential
altitude, and the air is a perfect gas in hydrostatic equilibrium.

Altitudes are geopotential altitudes in meters; use
:func:`geopotential_altitude` to convert a geometric (height-above-sea-level)
altitude first. :func:`dynamic_viscosity` and :func:`kinematic_viscosity`
use Sutherland's law, for example to compute Reynolds numbers with
:func:`aero.aerodynamics.reynolds_number`.

The molecular weight of air is held constant. Between 80 and 86 km the 1976
standard applies a small correction to the kinetic temperature for the
changing molecular weight of air; like many published tables, this model
returns the uncorrected (molecular-scale) temperature.
"""

from __future__ import annotations

import math
from typing import Tuple

# Sea-level reference conditions.
T0 = 288.15  # Temperature at sea level, K
P0 = 101325.0  # Pressure at sea level, Pa
RHO0 = 1.225  # Density at sea level, kg/m^3

# Physical constants.
G0 = 9.80665  # Standard gravity, m/s^2
R = 287.05287  # Specific gas constant for air, J/(kg*K)
GAMMA = 1.4  # Ratio of specific heats for air
EFFECTIVE_EARTH_RADIUS = 6356766.0  # Earth radius for geopotential altitude conversions, m

# Sutherland's law for the dynamic viscosity of air.
SUTHERLAND_BETA = 1.458e-6  # kg/(m*s*K^0.5)
SUTHERLAND_CONSTANT = 110.4  # K

# Layer boundaries and lapse rates.
TROPOPAUSE_ALTITUDE = 11000.0  # m
TROPOPAUSE_TEMPERATURE = 216.65  # K
LAPSE_RATE_TROPOSPHERE = -0.0065  # K/m
STRATOSPHERE_LIMIT_ALTITUDE = 20000.0  # m, top of the isothermal layer above the tropopause
# Top of the model, 86 km above sea level: about 84,852 m geopotential altitude.
MAX_ALTITUDE = EFFECTIVE_EARTH_RADIUS * 86000.0 / (EFFECTIVE_EARTH_RADIUS + 86000.0)

#: ``(base geopotential altitude in m, lapse rate in K/m)`` of each layer.
LAYERS = (
    (0.0, LAPSE_RATE_TROPOSPHERE),
    (TROPOPAUSE_ALTITUDE, 0.0),
    (STRATOSPHERE_LIMIT_ALTITUDE, 0.001),
    (32000.0, 0.0028),
    (47000.0, 0.0),
    (51000.0, -0.0028),
    (71000.0, -0.002),
)


def _within_layer(
    base: float, lapse: float, base_temperature: float, base_pressure: float, altitude: float
) -> Tuple[float, float]:
    """Return ``(temperature, pressure)`` at ``altitude`` inside one layer."""
    if lapse == 0.0:
        return base_temperature, base_pressure * math.exp(
            -G0 * (altitude - base) / (R * base_temperature)
        )
    temp = base_temperature + lapse * (altitude - base)
    return temp, base_pressure * (temp / base_temperature) ** (-G0 / (lapse * R))


def _layer_bases() -> Tuple[Tuple[float, float, float, float], ...]:
    """Return ``(base, lapse, temperature, pressure)`` at the base of each layer."""
    bases = []
    temp, pres = T0, P0
    for index, (base, lapse) in enumerate(LAYERS):
        bases.append((base, lapse, temp, pres))
        top = LAYERS[index + 1][0] if index + 1 < len(LAYERS) else MAX_ALTITUDE
        temp, pres = _within_layer(base, lapse, temp, pres, top)
    return tuple(bases)


_LAYER_BASES = _layer_bases()


def _state(altitude: float) -> Tuple[float, float]:
    """Return ``(temperature, pressure)`` at a geopotential altitude (m)."""
    if altitude < 0:
        raise ValueError("altitude must be non-negative")
    # Written as "not <=" so that NaN is rejected too.
    if not altitude <= MAX_ALTITUDE:
        raise ValueError(f"altitude must be <= {MAX_ALTITUDE:.0f} m for this model")
    for base, lapse, base_temperature, base_pressure in reversed(_LAYER_BASES):
        if altitude >= base:
            break
    return _within_layer(base, lapse, base_temperature, base_pressure, altitude)


def temperature(altitude: float) -> float:
    """Return the standard temperature (K) at the given geopotential altitude (m)."""
    return _state(altitude)[0]


def pressure(altitude: float) -> float:
    """Return the standard pressure (Pa) at the given geopotential altitude (m)."""
    return _state(altitude)[1]


def density(altitude: float) -> float:
    """Return the standard density (kg/m^3) at the given geopotential altitude (m)."""
    temp, pres = _state(altitude)
    return pres / (R * temp)


def speed_of_sound(altitude: float) -> float:
    """Return the local speed of sound (m/s) at the given altitude (m)."""
    return math.sqrt(GAMMA * R * temperature(altitude))


def dynamic_viscosity(altitude: float) -> float:
    """Return the dynamic viscosity of air (Pa*s) at the given altitude (m).

    Uses Sutherland's law, ``mu = beta * T**1.5 / (T + S)``, with the
    1976 U.S. Standard Atmosphere constants :data:`SUTHERLAND_BETA` and
    :data:`SUTHERLAND_CONSTANT`.
    """
    temp = temperature(altitude)
    return SUTHERLAND_BETA * temp**1.5 / (temp + SUTHERLAND_CONSTANT)


def kinematic_viscosity(altitude: float) -> float:
    """Return the kinematic viscosity of air (m^2/s) at the given altitude (m)."""
    return dynamic_viscosity(altitude) / density(altitude)


def geopotential_altitude(altitude: float) -> float:
    """Return the geopotential altitude (m) of a geometric altitude (m).

    Geometric altitude is the height above mean sea level; geopotential
    altitude, which this module's functions take, corrects it for gravity
    weakening with height. They differ by about 1.3 km at 86 km.
    """
    if not altitude > -EFFECTIVE_EARTH_RADIUS:
        raise ValueError("altitude must be greater than -EFFECTIVE_EARTH_RADIUS")
    return EFFECTIVE_EARTH_RADIUS * altitude / (EFFECTIVE_EARTH_RADIUS + altitude)


def geometric_altitude(altitude: float) -> float:
    """Return the geometric altitude (m) of a geopotential altitude (m)."""
    if not altitude < EFFECTIVE_EARTH_RADIUS:
        raise ValueError("altitude must be less than EFFECTIVE_EARTH_RADIUS")
    return EFFECTIVE_EARTH_RADIUS * altitude / (EFFECTIVE_EARTH_RADIUS - altitude)
