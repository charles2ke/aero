"""Basic orbital mechanics helper functions.

All functions assume a two-body Keplerian orbit around a central body,
with distances in meters and the standard gravitational parameter
``mu = G * M`` in m^3/s^2.
"""

from __future__ import annotations

import math
from typing import Tuple

# Standard gravitational parameter of Earth, m^3/s^2.
EARTH_MU = 3.986004418e14
EARTH_RADIUS = 6378137.0  # m


def orbital_velocity(mu: float, radius: float, semi_major_axis: float) -> float:
    """Return orbital speed (m/s) via the vis-viva equation.

    ``radius`` is the current distance from the central body and
    ``semi_major_axis`` is the semi-major axis of the orbit. For a
    circular orbit, ``radius == semi_major_axis``.
    """
    if mu <= 0:
        raise ValueError("mu must be positive")
    if radius <= 0 or semi_major_axis <= 0:
        raise ValueError("radius and semi_major_axis must be positive")
    return math.sqrt(mu * (2.0 / radius - 1.0 / semi_major_axis))


def circular_orbital_velocity(mu: float, radius: float) -> float:
    """Return the speed (m/s) required for a circular orbit of given radius."""
    if mu <= 0:
        raise ValueError("mu must be positive")
    if radius <= 0:
        raise ValueError("radius must be positive")
    return math.sqrt(mu / radius)


def orbital_period(mu: float, semi_major_axis: float) -> float:
    """Return the orbital period (s) for a given semi-major axis (m)."""
    if mu <= 0:
        raise ValueError("mu must be positive")
    if semi_major_axis <= 0:
        raise ValueError("semi_major_axis must be positive")
    return 2.0 * math.pi * math.sqrt(semi_major_axis**3 / mu)


def escape_velocity(mu: float, radius: float) -> float:
    """Return the escape velocity (m/s) at a given radius (m)."""
    if mu <= 0:
        raise ValueError("mu must be positive")
    if radius <= 0:
        raise ValueError("radius must be positive")
    return math.sqrt(2.0 * mu / radius)


def _validate_transfer(mu: float, initial_radius: float, final_radius: float) -> None:
    if mu <= 0:
        raise ValueError("mu must be positive")
    if initial_radius <= 0 or final_radius <= 0:
        raise ValueError("initial_radius and final_radius must be positive")


def hohmann_delta_v(
    mu: float, initial_radius: float, final_radius: float
) -> Tuple[float, float]:
    """Return the two burns (m/s) of a Hohmann transfer between circular orbits.

    The transfer moves between coplanar circular orbits of radius
    ``initial_radius`` and ``final_radius`` (m) along half of an ellipse
    that touches both. The first burn enters that ellipse and the second
    circularizes the orbit. Both are returned as positive magnitudes,
    whether the transfer raises or lowers the orbit.
    """
    _validate_transfer(mu, initial_radius, final_radius)
    transfer_axis = (initial_radius + final_radius) / 2.0
    departure = orbital_velocity(mu, initial_radius, transfer_axis) - circular_orbital_velocity(
        mu, initial_radius
    )
    arrival = circular_orbital_velocity(mu, final_radius) - orbital_velocity(
        mu, final_radius, transfer_axis
    )
    return abs(departure), abs(arrival)


def hohmann_transfer_time(mu: float, initial_radius: float, final_radius: float) -> float:
    """Return the coast time (s) of a Hohmann transfer between circular orbits.

    This is half the period of the transfer ellipse, whose semi-major axis
    is the mean of ``initial_radius`` and ``final_radius`` (m).
    """
    _validate_transfer(mu, initial_radius, final_radius)
    return orbital_period(mu, (initial_radius + final_radius) / 2.0) / 2.0
