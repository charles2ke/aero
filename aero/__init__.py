"""aero: a small library of common aerospace engineering calculations."""

__version__ = "0.1.0"

from . import (
    aerodynamics,
    atmosphere,
    esa,
    iss,
    isro,
    nasa,
    navigation,
    orbital,
    rocketry,
)

__all__ = [
    "aerodynamics",
    "atmosphere",
    "esa",
    "iss",
    "isro",
    "nasa",
    "navigation",
    "orbital",
    "rocketry",
    "__version__",
]
