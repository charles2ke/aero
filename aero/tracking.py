"""Satellite tracking with the SGP4 orbit propagator.

This module turns published orbital elements into positions, look angles,
pass predictions and Doppler-corrected radio frequencies for any
satellite:

- :func:`satrec` builds an SGP4 model from a CelesTrak OMM record or a
  two-line element set (TLE). The other tracking functions accept either
  that model or the elements themselves.
- :func:`state_vector`, :func:`subpoint` and :func:`look_angles` give the
  satellite's TEME position and velocity, the point on the ground beneath
  it, and its azimuth, elevation, range and range rate from an observer.
- :func:`passes` predicts when a satellite rises, culminates and sets.
- :func:`doppler_shift`, :func:`downlink_frequency` and
  :func:`uplink_frequency` correct radio frequencies for the satellite's
  motion, and :func:`free_space_path_loss` sizes the radio link.

SGP4 comes from the optional ``sgp4`` package, installed with the
``satellite`` extra; the radio functions work without it. Distances are in
meters, speeds in meters per second, frequencies in hertz and angles in
degrees. Times are :class:`~datetime.datetime` objects; naive values are
taken as UTC. Observer positions are WGS 84 geodetic coordinates. Earth
orientation uses Greenwich mean sidereal time and ignores polar motion and
UT1 - UTC, which shifts low-orbit look angles by at most a few hundredths
of a degree, less than the typical error of the published elements.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

#: Speed of light in vacuum, m/s.
SPEED_OF_LIGHT = 299_792_458.0

#: WGS 84 equatorial radius, m.
WGS84_EQUATORIAL_RADIUS = 6378137.0

#: WGS 84 flattening.
WGS84_FLATTENING = 1.0 / 298.257223563

#: Earth's rotation rate used to turn TEME velocities into Earth-fixed ones, rad/s.
EARTH_ROTATION_RATE = 7.292115146706979e-5

_INSTALL_HINT = (
    'pip install "aero[satellite] @ git+https://github.com/charles2ke/aero.git"'
)
_E2 = WGS84_FLATTENING * (2.0 - WGS84_FLATTENING)
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_UNIX_EPOCH_JD = 2440587.5
# Largest catalogue number the sgp4 package can store (Alpha-5 "Z9999").
_MAX_SGP4_SATNUM = 339999
_OMM_ELEMENTS = (
    "EPOCH",
    "MEAN_MOTION",
    "ECCENTRICITY",
    "INCLINATION",
    "RA_OF_ASC_NODE",
    "ARG_OF_PERICENTER",
    "MEAN_ANOMALY",
    "BSTAR",
    "MEAN_MOTION_DOT",
    "MEAN_MOTION_DDOT",
)
# Time resolution of pass predictions, s.
_TIME_TOLERANCE = 0.1


def _sgp4():
    try:
        from sgp4 import api, omm
    except ImportError as exc:
        raise ImportError(
            f"Satellite tracking needs the sgp4 package. Install it with: {_INSTALL_HINT}"
        ) from exc
    return api, omm


# -- time and frames --------------------------------------------------------


def _utc(when: Optional[datetime], name: str = "when") -> datetime:
    if when is None:
        return datetime.now(timezone.utc)
    if not isinstance(when, datetime):
        raise TypeError(f"{name} must be a datetime")
    if when.utcoffset() is None:
        return when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc)


def _julian_date(when: datetime) -> Tuple[float, float]:
    """Split a UTC time into a whole Julian date (at midnight) and a day fraction."""
    delta = when - _UNIX_EPOCH
    fraction = (delta.seconds + delta.microseconds / 1e6) / 86400.0
    return _UNIX_EPOCH_JD + delta.days, fraction


def _gmst(jd: float, fraction: float) -> float:
    """Return Greenwich mean sidereal time (IAU 1982 model), in radians."""
    t = (jd - 2451545.0 + fraction) / 36525.0
    seconds = (
        -6.2e-6 * t**3
        + 0.093104 * t**2
        + (876600.0 * 3600.0 + 8640184.812866) * t
        + 67310.54841
    )
    return math.radians(seconds / 240.0) % (2.0 * math.pi)


def _geodetic_to_ecef(
    latitude: float, longitude: float, altitude: float
) -> Tuple[float, float, float]:
    phi = math.radians(latitude)
    lam = math.radians(longitude)
    sin_phi = math.sin(phi)
    n = WGS84_EQUATORIAL_RADIUS / math.sqrt(1.0 - _E2 * sin_phi**2)
    return (
        (n + altitude) * math.cos(phi) * math.cos(lam),
        (n + altitude) * math.cos(phi) * math.sin(lam),
        (n * (1.0 - _E2) + altitude) * sin_phi,
    )


def _ecef_to_geodetic(x: float, y: float, z: float) -> Tuple[float, float, float]:
    p = math.hypot(x, y)
    phi = math.atan2(z, p * (1.0 - _E2))
    for _ in range(20):
        sin_phi = math.sin(phi)
        n = WGS84_EQUATORIAL_RADIUS / math.sqrt(1.0 - _E2 * sin_phi**2)
        previous, phi = phi, math.atan2(z + _E2 * n * sin_phi, p)
        if abs(phi - previous) < 1e-12:
            break
    sin_phi = math.sin(phi)
    altitude = (
        p * math.cos(phi)
        + z * sin_phi
        - WGS84_EQUATORIAL_RADIUS * math.sqrt(1.0 - _E2 * sin_phi**2)
    )
    return math.degrees(phi), math.degrees(math.atan2(y, x)), altitude


def _validate_observer(latitude: float, longitude: float, altitude: float) -> None:
    if not -90.0 <= latitude <= 90.0:
        raise ValueError("latitude must be between -90 and 90 degrees")
    if not -180.0 <= longitude <= 360.0:
        raise ValueError("longitude must be between -180 and 360 degrees")
    if not math.isfinite(altitude):
        raise ValueError("altitude must be finite")


def _observer(latitude: float, longitude: float, altitude: float) -> Tuple[float, ...]:
    _validate_observer(latitude, longitude, altitude)
    phi = math.radians(latitude)
    lam = math.radians(longitude)
    return _geodetic_to_ecef(latitude, longitude, altitude) + (
        math.sin(phi),
        math.cos(phi),
        math.sin(lam),
        math.cos(lam),
    )


# -- elements ----------------------------------------------------------------


def _omm_epoch(value: Any) -> str:
    try:
        epoch = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"OMM EPOCH is not an ISO 8601 time: {value!r}") from exc
    if epoch.utcoffset() is not None:
        epoch = epoch.astimezone(timezone.utc).replace(tzinfo=None)
    return epoch.strftime("%Y-%m-%dT%H:%M:%S.%f")


def _satrec_from_omm(record: Mapping[str, Any]):
    api, omm = _sgp4()
    fields = {str(key).upper(): value for key, value in record.items()}
    missing = [key for key in _OMM_ELEMENTS if fields.get(key) in (None, "")]
    if missing:
        raise ValueError(f"OMM record is missing {', '.join(missing)}")
    theory = str(fields.get("MEAN_ELEMENT_THEORY") or "SGP4").strip().upper()
    if theory != "SGP4" or str(fields.get("EPHEMERIS_TYPE") or 0).strip() == "4":
        raise ValueError(
            "Only SGP4 elements can be propagated; SGP4-XP elements "
            "(EPHEMERIS_TYPE 4) need a different propagator"
        )
    fields["EPOCH"] = _omm_epoch(fields["EPOCH"])
    try:
        norad_id = int(fields.get("NORAD_CAT_ID") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("OMM NORAD_CAT_ID must be an integer") from exc
    # The catalogue number only labels the model, so one sgp4 cannot store is dropped.
    fields["NORAD_CAT_ID"] = norad_id if 0 <= norad_id <= _MAX_SGP4_SATNUM else 0
    defaults = {
        "CLASSIFICATION_TYPE": "U",
        "OBJECT_ID": "",
        "EPHEMERIS_TYPE": 0,
        "ELEMENT_SET_NO": 999,
        "REV_AT_EPOCH": 0,
    }
    for key, default in defaults.items():
        if fields.get(key) in (None, ""):
            fields[key] = default
    model = api.Satrec()
    try:
        omm.initialize(model, fields)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid OMM record: {exc}") from exc
    return model


def _satrec_from_tle(lines: Sequence[str]):
    api, _ = _sgp4()
    lines = [str(line).strip() for line in lines if line and str(line).strip()]
    if len(lines) == 3:
        lines = lines[1:]
    if (
        len(lines) != 2
        or not lines[0].startswith("1 ")
        or not lines[1].startswith("2 ")
        or min(len(line) for line in lines) < 69
    ):
        raise ValueError(
            "A TLE needs two 69-character lines starting with '1 ' and '2 ', "
            "optionally after a name line"
        )
    return api.Satrec.twoline2rv(lines[0], lines[1])


def satrec(elements: Union[Mapping[str, Any], str, Sequence[str]]) -> Any:
    """Return an SGP4 satellite model built from orbital elements.

    ``elements`` is a CelesTrak OMM record (a dict from the JSON GP format,
    as returned by :meth:`aero.satellite.SatelliteClient.elements`), a
    two-line element set given as one string with two or three lines (the
    optional first line is the name), or a sequence of those lines. Returns
    an :class:`sgp4.api.Satrec`, which every tracking function accepts.
    """
    if isinstance(elements, Mapping):
        return _satrec_from_omm(elements)
    if isinstance(elements, str):
        return _satrec_from_tle(elements.splitlines())
    if isinstance(elements, Sequence):
        return _satrec_from_tle(elements)
    raise TypeError("elements must be an OMM mapping, a TLE string or a sequence of TLE lines")


def _as_satrec(sat: Any):
    return sat if callable(getattr(sat, "sgp4", None)) else satrec(sat)


# -- propagation --------------------------------------------------------------


def _propagate(sat: Any, when: datetime):
    api, _ = _sgp4()
    jd, fraction = _julian_date(when)
    error, position, velocity = sat.sgp4(jd, fraction)
    if error:
        reason = api.SGP4_ERRORS.get(error, f"error code {error}")
        raise ValueError(
            f"SGP4 cannot propagate these elements to {when.isoformat()}: {reason}"
        )
    position = tuple(1000.0 * value for value in position)
    velocity = tuple(1000.0 * value for value in velocity)
    return position, velocity, _gmst(jd, fraction)


def _ecef_state(sat: Any, when: datetime):
    position, velocity, theta = _propagate(sat, when)
    cos_t, sin_t = math.cos(theta), math.sin(theta)
    x = cos_t * position[0] + sin_t * position[1]
    y = -sin_t * position[0] + cos_t * position[1]
    vx = cos_t * velocity[0] + sin_t * velocity[1] + EARTH_ROTATION_RATE * y
    vy = -sin_t * velocity[0] + cos_t * velocity[1] - EARTH_ROTATION_RATE * x
    return (x, y, position[2]), (vx, vy, velocity[2])


def _topocentric(sat: Any, observer: Tuple[float, ...], when: datetime):
    (x, y, z), (vx, vy, vz) = _ecef_state(sat, when)
    ox, oy, oz, sin_phi, cos_phi, sin_lam, cos_lam = observer
    dx, dy, dz = x - ox, y - oy, z - oz
    east = -sin_lam * dx + cos_lam * dy
    north = -sin_phi * cos_lam * dx - sin_phi * sin_lam * dy + cos_phi * dz
    up = cos_phi * cos_lam * dx + cos_phi * sin_lam * dy + sin_phi * dz
    distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    azimuth = math.degrees(math.atan2(east, north)) % 360.0
    if azimuth >= 360.0:
        azimuth = 0.0
    elevation = math.degrees(math.atan2(up, math.hypot(east, north)))
    range_rate = (dx * vx + dy * vy + dz * vz) / distance
    return azimuth, elevation, distance, range_rate


def state_vector(
    sat: Any, when: Optional[datetime] = None
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """Return the satellite's position (m) and velocity (m/s) at ``when``.

    Both vectors are in the TEME (true equator, mean equinox) frame that
    SGP4 works in. ``when`` defaults to now. Raises :class:`ValueError` if
    SGP4 cannot propagate the elements to that time, for example after the
    satellite has decayed.
    """
    model = _as_satrec(sat)
    position, velocity, _ = _propagate(model, _utc(when))
    return position, velocity


def subpoint(sat: Any, when: Optional[datetime] = None) -> Tuple[float, float, float]:
    """Return the satellite's geodetic latitude, longitude and altitude.

    Latitude and longitude are in degrees (longitude from -180 to 180) and
    the altitude above the WGS 84 ellipsoid is in meters. ``when`` defaults
    to now.
    """
    model = _as_satrec(sat)
    position, _ = _ecef_state(model, _utc(when))
    return _ecef_to_geodetic(*position)


def look_angles(
    sat: Any,
    latitude: float,
    longitude: float,
    altitude: float = 0.0,
    when: Optional[datetime] = None,
) -> Tuple[float, float, float, float]:
    """Return the azimuth, elevation, range and range rate seen by an observer.

    The observer stands at a geodetic ``latitude`` and ``longitude`` in
    degrees and an ``altitude`` in meters above the WGS 84 ellipsoid. Returns
    the azimuth in degrees clockwise from true north, the elevation in
    degrees above the horizon, the range in meters and the range rate in m/s
    (negative while the satellite approaches). ``when`` defaults to now.
    """
    observer = _observer(latitude, longitude, altitude)
    return _topocentric(_as_satrec(sat), observer, _utc(when))


# -- pass prediction ----------------------------------------------------------


def _crossing(f, low: float, high: float, low_is_up: bool) -> float:
    while high - low > _TIME_TOLERANCE:
        middle = 0.5 * (low + high)
        if (f(middle) >= 0.0) == low_is_up:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)


def _maximum(f, low: float, high: float) -> Tuple[float, float]:
    ratio = (math.sqrt(5.0) - 1.0) / 2.0
    left, right = high - ratio * (high - low), low + ratio * (high - low)
    f_left, f_right = f(left), f(right)
    while high - low > _TIME_TOLERANCE:
        if f_left >= f_right:
            high, right, f_right = right, left, f_left
            left = high - ratio * (high - low)
            f_left = f(left)
        else:
            low, left, f_left = left, right, f_right
            right = low + ratio * (high - low)
            f_right = f(right)
    middle = 0.5 * (low + high)
    return middle, f(middle)


def passes(
    sat: Any,
    latitude: float,
    longitude: float,
    altitude: float = 0.0,
    start: Optional[datetime] = None,
    duration: float = 86400.0,
    min_elevation: float = 0.0,
) -> List[Dict[str, Any]]:
    """Return the passes of a satellite over an observer.

    Searches ``duration`` seconds from ``start`` (default now) for times the
    satellite is at least ``min_elevation`` degrees above the horizon of the
    observer at ``latitude``, ``longitude`` (degrees) and ``altitude``
    (meters). Each pass is a dict with ``rise_time``, ``rise_azimuth``,
    ``max_time``, ``max_elevation``, ``max_azimuth``, ``set_time``,
    ``set_azimuth`` and ``duration`` (seconds). Times are timezone-aware
    UTC datetimes accurate to about 0.1 s. A pass already under way at
    ``start`` has no rise, and one still under way at the end has no set;
    those keys and ``duration`` are then ``None``.
    """
    observer = _observer(latitude, longitude, altitude)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration must be positive")
    if not -90.0 <= min_elevation < 90.0:
        raise ValueError("min_elevation must be between -90 and 90 degrees")
    model = _as_satrec(sat)
    start = _utc(start, "start")

    def look(seconds: float) -> Tuple[float, float, float, float]:
        return _topocentric(model, observer, start + timedelta(seconds=seconds))

    def height(seconds: float) -> float:
        return look(seconds)[1] - min_elevation

    if not model.no_kozai > 0:
        raise ValueError("elements must have a positive mean motion")
    period = 2.0 * math.pi / model.no_kozai * 60.0
    step = min(60.0, period / 100.0, duration)
    count = math.ceil(duration / step)
    times = [min(index * step, duration) for index in range(count + 1)]
    heights = [height(seconds) for seconds in times]

    events: List[Tuple[float, str]] = []
    for index in range(1, len(times)):
        before, after = heights[index - 1], heights[index]
        if (before >= 0.0) != (after >= 0.0):
            when = _crossing(height, times[index - 1], times[index], before >= 0.0)
            events.append((when, "set" if before >= 0.0 else "rise"))
    # A brief pass can rise and set between two samples that are both below
    # the horizon, so refine every sampled peak that stays below it.
    last = len(times) - 1
    for index, value in enumerate(heights):
        left = heights[index - 1] if index > 0 else -math.inf
        right = heights[index + 1] if index < last else -math.inf
        if value < 0.0 and value > left and value >= right:
            low, high = times[max(index - 1, 0)], times[min(index + 1, last)]
            peak, top = _maximum(height, low, high)
            if top >= 0.0:
                events.append((_crossing(height, low, peak, False), "rise"))
                events.append((_crossing(height, peak, high, True), "set"))
    events.sort()

    intervals: List[Tuple[Optional[float], Optional[float]]] = []
    up = heights[0] >= 0.0
    rise: Optional[float] = None
    for when, kind in events:
        if kind == "rise":
            up, rise = True, when
        elif up:
            intervals.append((rise, when))
            up, rise = False, None
    if up:
        intervals.append((rise, None))

    results = []
    for rise, set_ in intervals:
        low = 0.0 if rise is None else rise
        high = duration if set_ is None else set_
        samples = [(t, h) for t, h in zip(times, heights) if low < t < high]
        samples += [(low, height(low)), (high, height(high))]
        best = max(samples, key=lambda sample: sample[1])[0]
        peak, _ = _maximum(height, max(low, best - step), min(high, best + step))
        peak_azimuth, peak_elevation, _, _ = look(peak)
        results.append(
            {
                "rise_time": None if rise is None else start + timedelta(seconds=rise),
                "rise_azimuth": None if rise is None else look(rise)[0],
                "max_time": start + timedelta(seconds=peak),
                "max_elevation": peak_elevation,
                "max_azimuth": peak_azimuth,
                "set_time": None if set_ is None else start + timedelta(seconds=set_),
                "set_azimuth": None if set_ is None else look(set_)[0],
                "duration": None if rise is None or set_ is None else set_ - rise,
            }
        )
    return results


# -- radio --------------------------------------------------------------------


def _validate_radio(frequency: float, range_rate: float) -> None:
    if not math.isfinite(frequency) or frequency <= 0:
        raise ValueError("frequency must be positive")
    if not math.isfinite(range_rate) or abs(range_rate) >= SPEED_OF_LIGHT:
        raise ValueError("range_rate must be slower than light")


def doppler_shift(frequency: float, range_rate: float) -> float:
    """Return the Doppler shift (Hz) of a signal at ``frequency`` (Hz).

    ``range_rate`` is how fast the distance between the satellite and the
    ground station changes, in m/s: negative while the satellite approaches,
    when the shift is positive. Uses the first-order relation
    ``-frequency * range_rate / c``.
    """
    _validate_radio(frequency, range_rate)
    return -frequency * range_rate / SPEED_OF_LIGHT


def downlink_frequency(frequency: float, range_rate: float) -> float:
    """Return the frequency (Hz) to receive a satellite transmitting on ``frequency``.

    ``range_rate`` is in m/s, negative while the satellite approaches.
    """
    return frequency + doppler_shift(frequency, range_rate)


def uplink_frequency(frequency: float, range_rate: float) -> float:
    """Return the frequency (Hz) to transmit on so the satellite receives ``frequency``.

    ``range_rate`` is in m/s, negative while the satellite approaches.
    """
    _validate_radio(frequency, range_rate)
    return frequency / (1.0 - range_rate / SPEED_OF_LIGHT)


def free_space_path_loss(distance: float, frequency: float) -> float:
    """Return the free-space path loss (dB) over ``distance`` (m) at ``frequency`` (Hz).

    This is the spreading loss between isotropic antennas,
    ``20 log10(4 pi d f / c)``, before atmospheric and other losses.
    """
    if not math.isfinite(distance) or distance <= 0:
        raise ValueError("distance must be positive")
    if not math.isfinite(frequency) or frequency <= 0:
        raise ValueError("frequency must be positive")
    return 20.0 * math.log10(4.0 * math.pi * distance * frequency / SPEED_OF_LIGHT)
