"""Model Context Protocol (MCP) server for finding, tracking and listening to satellites.

Run ``aero-mcp`` (or ``python -m aero.mcp_server``) to give an AI assistant
that speaks the Model Context Protocol, such as Claude Desktop or GitHub
Copilot in VS Code, tools to:

- find any catalogued satellite by name, catalogue number or international
  designator, and look up its catalogue record and orbit;
- work out where it is and how it looks from a ground station;
- predict when it passes overhead;
- list its radio transmitters and the Doppler-corrected frequencies to
  receive and transmit on; and
- find recordings of it made by the SatNOGS network of ground stations.

Data comes from CelesTrak and SatNOGS through
:class:`aero.satellite.SatelliteClient`, and positions from the SGP4
propagator through :mod:`aero.tracking`. Every tool only reads data: the
server never transmits. Talking to a satellite takes a radio, an antenna
and, on most frequencies, a licence; the tools tell you when a satellite is
in view and which frequencies to use.

:class:`SatelliteTools` holds the tools as plain methods, so they also work
without MCP. :func:`create_server` registers them with the MCP Python SDK,
which comes with the ``mcp`` extra:
``pip install "aero[mcp] @ git+https://github.com/charles2ke/aero.git"``.
"""

from __future__ import annotations

import argparse
import inspect
import math
import re
import threading
import time as _time
import typing
from concurrent.futures import Future
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Dict, List, Optional, Sequence, Tuple

from . import __version__, tracking
from .satellite import SatelliteAPIError, SatelliteClient

#: Name the server reports to MCP clients.
SERVER_NAME = "aero-satellites"

#: Guidance the server gives MCP clients when they connect.
INSTRUCTIONS = (
    "Tools for finding, tracking and listening to any catalogued satellite. "
    "Start with search_satellites to find a satellite's NORAD catalogue "
    "number, then pass it to the other tools. Orbital elements and the "
    "satellite catalogue come from CelesTrak; radio transmitters and ground "
    "station observations come from SatNOGS (CC BY-SA 4.0); positions come "
    "from the SGP4 propagator. Times are ISO 8601 in UTC. Results give "
    "distances in kilometers, frequencies in hertz and angles in degrees; "
    "observer altitudes are in meters. Every tool only reads data and none "
    "transmits. Transmitting to a satellite needs a radio, an antenna and a "
    "licence for the frequency used."
)

#: Default number of seconds to reuse a satellite's orbital elements.
DEFAULT_CACHE_TTL = 7200.0

_INSTALL_HINT = 'pip install "aero[mcp] @ git+https://github.com/charles2ke/aero.git"'
_INTDES = re.compile(r"^\d{4}-\d{3}[A-Z]{0,3}$")
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_MAX_HOURS = 240.0
# Days between the element epoch and a requested time before results carry a note.
_STALE_DAYS = 7.0

# Tool names and titles, in the order MCP clients list them.
_TOOLS = (
    ("search_satellites", "Search satellites"),
    ("satellite_info", "Satellite catalogue record"),
    ("orbital_elements", "Orbital elements"),
    ("satellite_position", "Satellite position"),
    ("predict_passes", "Predict passes"),
    ("radio_transmitters", "Radio transmitters"),
    ("doppler_frequencies", "Doppler-corrected frequencies"),
    ("satnogs_observations", "SatNOGS observations"),
)

# Descriptions of the tool parameters, shown to the AI assistant.
_PARAMETERS = {
    "query": (
        "Satellite name or part of one (such as 'ISS' or 'NOAA 19'), NORAD "
        "catalogue number (such as '25544') or international designator "
        "(such as '1998-067A', or '2024-149' for a whole launch)."
    ),
    "limit": "Maximum number of results to return.",
    "norad_id": (
        "NORAD catalogue number of the satellite, such as 25544 for the ISS. "
        "Find it with search_satellites."
    ),
    "time": "UTC time as ISO 8601, such as '2026-12-04T18:30:00Z'. Defaults to now.",
    "start": "UTC time to start searching from, as ISO 8601. Defaults to now.",
    "observer_latitude": (
        "Observer's geodetic latitude in degrees, north positive. Give it with "
        "observer_longitude to get look angles."
    ),
    "observer_longitude": "Observer's longitude in degrees, east positive.",
    "observer_altitude": "Observer's height above the WGS 84 ellipsoid, in meters.",
    "latitude": "Ground station's geodetic latitude in degrees, north positive.",
    "longitude": "Ground station's longitude in degrees, east positive.",
    "altitude": "Ground station's height above the WGS 84 ellipsoid, in meters.",
    "hours": "How many hours ahead to search, up to 240.",
    "min_elevation": "Lowest elevation above the horizon, in degrees, that counts as a pass.",
    "max_passes": "Maximum number of passes to return.",
    "active_only": "List only the transmitters SatNOGS marks as active.",
    "frequency_hz": (
        "A frequency in hertz to correct, instead of the satellite's active "
        "SatNOGS transmitters."
    ),
    "status": (
        "SatNOGS observation status to filter on, such as 'good' or 'bad', "
        "or 'all' for any status."
    ),
}

# CelesTrak SATCAT object types and operational status codes.
_OBJECT_TYPES = {"PAY": "payload", "R/B": "rocket body", "DEB": "debris", "UNK": "unknown"}
_OPERATIONAL_STATUS = {
    "+": "operational",
    "-": "nonoperational",
    "P": "partially operational",
    "B": "backup or standby",
    "S": "spare",
    "X": "extended mission",
    "D": "decayed or deorbited",
    "?": "unknown",
}


# -- conversions ----------------------------------------------------------------


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _integer(value: Any) -> Optional[int]:
    number = _number(value)
    return int(number) if number is not None and number.is_integer() else None


def _round(value: Optional[float], digits: int) -> Optional[float]:
    return None if value is None else round(value, digits)


def _iso(when: Optional[datetime]) -> Optional[str]:
    if when is None:
        return None
    when = when.astimezone(timezone.utc) + timedelta(microseconds=500_000)
    return when.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_time(value: Any, name: str) -> datetime:
    if value is None or str(value).strip().lower() in ("", "now"):
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(
                f"{name} must be an ISO 8601 time such as 2026-12-04T18:30:00Z"
            ) from None
    if parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _norad(value: Any) -> int:
    number = _integer(value) if not isinstance(value, str) else None
    if isinstance(value, str) and value.strip().isdecimal():
        number = int(value.strip())
    if number is None or not 0 < number <= 999_999_999:
        raise ValueError("norad_id must be a NORAD catalogue number such as 25544")
    return number


def _bounded(value: Any, name: str, low: float, high: float) -> float:
    number = _number(value)
    if number is None or not low <= number <= high:
        raise ValueError(f"{name} must be between {low:g} and {high:g}")
    return number


def _count(value: Any, name: str, high: int) -> int:
    number = _integer(value)
    if number is None or not 1 <= number <= high:
        raise ValueError(f"{name} must be a whole number from 1 to {high}")
    return number


def _observer(latitude: Any, longitude: Any, altitude: Any) -> Tuple[float, float, float]:
    # Checked before any request, so a bad location costs no network traffic.
    return (
        _bounded(latitude, "latitude", -90.0, 90.0),
        _bounded(longitude, "longitude", -180.0, 360.0),
        _bounded(altitude, "altitude", -1000.0, 100000.0),
    )


def _records(value: Any, source: str) -> List[Dict[str, Any]]:
    if not isinstance(value, list):
        raise SatelliteAPIError(f"{source} returned an unexpected response")
    return [item for item in value if isinstance(item, dict)]


def _epoch(model: Any) -> datetime:
    days = model.jdsatepoch - 2440587.5 + model.jdsatepochF
    return _UNIX_EPOCH + timedelta(days=days)


def _age_notes(model: Any, *times: datetime) -> List[str]:
    epoch = _epoch(model)
    gap = max(abs((when - epoch).total_seconds()) for when in times) / 86400.0
    if gap <= _STALE_DAYS:
        return []
    return [
        f"The orbital elements are {gap:.0f} days from this time and SGP4 "
        "predictions lose accuracy as that gap grows, so treat these results "
        "as approximate."
    ]


def _gp_entry(record: Dict[str, Any]) -> Dict[str, Any]:
    return {"source": "CelesTrak", "name": record.get("OBJECT_NAME"), "elements": record}


def _gp_summary(record: Dict[str, Any]) -> Dict[str, Any]:
    mean_motion = _number(record.get("MEAN_MOTION"))
    try:
        epoch: Optional[str] = _iso(_parse_time(record.get("EPOCH"), "EPOCH"))
    except ValueError:
        epoch = None
    return {
        "norad_id": _integer(record.get("NORAD_CAT_ID")),
        "name": record.get("OBJECT_NAME"),
        "international_designator": record.get("OBJECT_ID"),
        "epoch": epoch,
        "period_minutes": _round(1440.0 / mean_motion, 2) if mean_motion else None,
        "inclination_deg": _round(_number(record.get("INCLINATION")), 3),
    }


def _satcat_summary(record: Dict[str, Any]) -> Dict[str, Any]:
    kind = str(record.get("OBJECT_TYPE") or "").strip()
    status = str(record.get("OPS_STATUS_CODE") or "").strip()
    return {
        "name": record.get("OBJECT_NAME"),
        "international_designator": record.get("OBJECT_ID"),
        "object_type": _OBJECT_TYPES.get(kind, kind or None),
        "operational_status": _OPERATIONAL_STATUS.get(status, status or None),
        "owner": record.get("OWNER") or None,
        "launch_date": record.get("LAUNCH_DATE") or None,
        "launch_site": record.get("LAUNCH_SITE") or None,
        "decay_date": record.get("DECAY_DATE") or None,
        "period_minutes": _number(record.get("PERIOD")),
        "inclination_deg": _number(record.get("INCLINATION")),
        "apogee_km": _number(record.get("APOGEE")),
        "perigee_km": _number(record.get("PERIGEE")),
        "radar_cross_section_m2": _number(record.get("RCS")),
    }


def _is_active(transmitter: Dict[str, Any]) -> bool:
    status = transmitter.get("status")
    if status is not None:
        return str(status).lower() == "active"
    return bool(transmitter.get("alive"))


def _transmitter_summary(transmitter: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "description": transmitter.get("description"),
        "type": transmitter.get("type"),
        "status": transmitter.get("status"),
        "mode": transmitter.get("mode"),
        "baud": _number(transmitter.get("baud")),
        "service": transmitter.get("service"),
        "invert": transmitter.get("invert"),
        "uplink_low_hz": _integer(transmitter.get("uplink_low")),
        "uplink_high_hz": _integer(transmitter.get("uplink_high")),
        "downlink_low_hz": _integer(transmitter.get("downlink_low")),
        "downlink_high_hz": _integer(transmitter.get("downlink_high")),
        "uuid": transmitter.get("uuid"),
    }


def _observation_summary(observation: Dict[str, Any]) -> Dict[str, Any]:
    identifier = observation.get("id")
    decoded = observation.get("demoddata") or []
    return {
        "id": identifier,
        "url": (
            f"https://network.satnogs.org/observations/{identifier}/"
            if identifier is not None
            else None
        ),
        "start": observation.get("start"),
        "end": observation.get("end"),
        "status": observation.get("status"),
        "ground_station": observation.get("ground_station"),
        "station_name": observation.get("station_name"),
        "transmitter": observation.get("transmitter_description"),
        "mode": observation.get("transmitter_mode"),
        "frequency_hz": _integer(
            observation.get("observation_frequency")
            or observation.get("transmitter_downlink_low")
        ),
        "max_elevation_deg": _number(observation.get("max_altitude")),
        "waterfall": observation.get("waterfall"),
        "audio": observation.get("payload"),
        "archive_url": observation.get("archive_url"),
        "decoded_data_count": len(decoded) if isinstance(decoded, list) else None,
    }


def _tle_name(line: Any) -> Optional[str]:
    if not line:
        return None
    text = str(line).strip()
    return text[2:].strip() if text.startswith("0 ") else text


# -- tools --------------------------------------------------------------------


class SatelliteTools:
    """Satellite tools for AI assistants, served over MCP by :func:`create_server`.

    Each public method is one tool. It takes JSON-friendly arguments and
    returns a JSON-friendly dict: times are ISO 8601 UTC strings, distances
    kilometers, speeds km/s, frequencies hertz and angles degrees. Invalid
    arguments raise :class:`ValueError` and failed requests raise
    :class:`~aero.satellite.SatelliteAPIError`.

    Parameters
    ----------
    client:
        :class:`~aero.satellite.SatelliteClient` to fetch data with; a new
        one is created if not provided.
    cache_ttl:
        Seconds to reuse a satellite's orbital elements before fetching
        them again. CelesTrak updates them every two hours.
    """

    def __init__(
        self,
        client: Optional[SatelliteClient] = None,
        cache_ttl: float = DEFAULT_CACHE_TTL,
    ) -> None:
        self.client = client if client is not None else SatelliteClient()
        self.cache_ttl = cache_ttl
        self._cache: Dict[int, Tuple[float, Dict[str, Any]]] = {}
        self._search_cache: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}
        self._in_flight: Dict[int, Future[Dict[str, Any]]] = {}
        self._lock = threading.Lock()

    # -- orbital elements, cached because CelesTrak limits repeat downloads --

    def _remember(self, norad_id: int, entry: Dict[str, Any]) -> None:
        with self._lock:
            self._cache[norad_id] = (_time.monotonic(), entry)

    def _fetch_elements(self, norad_id: int) -> Dict[str, Any]:
        celestrak_error: Optional[SatelliteAPIError] = None
        try:
            records = _records(self.client.elements(norad_id=norad_id), "CelesTrak")
        except SatelliteAPIError as exc:
            records, celestrak_error = [], exc
        if records:
            return _gp_entry(records[0])
        # SatNOGS DB carries new satellites before the public catalogue does.
        try:
            tles = _records(self.client.satnogs_tle(norad_id=norad_id), "SatNOGS DB")
        except SatelliteAPIError as exc:
            if celestrak_error is not None:
                raise SatelliteAPIError(f"{celestrak_error}; {exc}") from exc
            raise
        for tle in tles:
            if tle.get("tle1") and tle.get("tle2"):
                return {
                    "source": "SatNOGS DB",
                    "name": _tle_name(tle.get("tle0")),
                    "elements": [str(tle["tle1"]), str(tle["tle2"])],
                }
        if celestrak_error is not None:
            raise celestrak_error
        raise ValueError(
            f"No orbital elements were found for NORAD catalogue number {norad_id}; "
            "it may have decayed, be classified or not be catalogued yet"
        )

    def _elements(self, norad_id: Any) -> Tuple[int, Dict[str, Any]]:
        norad_id = _norad(norad_id)
        with self._lock:
            cached = self._cache.get(norad_id)
            if cached is not None and _time.monotonic() - cached[0] < self.cache_ttl:
                return norad_id, cached[1]
            future = self._in_flight.get(norad_id)
            if future is None:
                future = Future()
                self._in_flight[norad_id] = future
                fetch = True
            else:
                fetch = False
        if not fetch:
            return norad_id, future.result()
        try:
            entry = self._fetch_elements(norad_id)
        except BaseException as exc:
            with self._lock:
                del self._in_flight[norad_id]
            future.set_exception(exc)
            raise
        with self._lock:
            self._cache[norad_id] = (_time.monotonic(), entry)
            del self._in_flight[norad_id]
        future.set_result(entry)
        return norad_id, entry

    def _model(self, norad_id: Any) -> Tuple[int, Dict[str, Any], Any]:
        norad_id, entry = self._elements(norad_id)
        return norad_id, entry, tracking.satrec(entry["elements"])

    # -- tools ------------------------------------------------------------------

    def search_satellites(self, query: str, limit: int = 10) -> Dict[str, Any]:
        """Find satellites with current orbital elements by name, catalogue number or designator.

        Searches CelesTrak for a NORAD catalogue number (such as ``25544``),
        an international designator (such as ``1998-067A``, or ``2024-149``
        for everything from one launch) or part of a name (such as ``ISS`` or
        ``NOAA``). Returns each match's NORAD catalogue number, name,
        international designator, element epoch, period and inclination.
        Satellites that have decayed are not listed.
        """
        text = str(query).strip()
        if not text:
            raise ValueError("query must not be empty")
        limit = _count(limit, "limit", 100)
        if text.isdecimal():
            selector = ("norad_id", str(int(text)))
            selector_args = {"norad_id": int(text)}
        elif _INTDES.match(text.upper()):
            selector = ("intdes", text.upper())
            selector_args = {"intdes": text.upper()}
        else:
            selector = ("name", text.casefold())
            selector_args = {"name": text}
        with self._lock:
            cached = self._search_cache.get(selector)
            if cached is not None and _time.monotonic() - cached[0] < self.cache_ttl:
                records = cached[1]
            else:
                records = None
                if selector[0] == "norad_id":
                    element_cache = self._cache.get(int(selector[1]))
                    if (
                        element_cache is not None
                        and _time.monotonic() - element_cache[0] < self.cache_ttl
                        and element_cache[1].get("source") == "CelesTrak"
                        and isinstance(element_cache[1].get("elements"), dict)
                    ):
                        records = [element_cache[1]["elements"]]
        if records is None:
            records = _records(self.client.elements(**selector_args), "CelesTrak")
        with self._lock:
            cached_at = _time.monotonic()
            self._search_cache[selector] = (cached_at, records)
            for record in records:
                norad_id = _integer(record.get("NORAD_CAT_ID"))
                if norad_id is not None:
                    self._cache[norad_id] = (cached_at, _gp_entry(record))
        notes = []
        if not records:
            notes.append(
                "CelesTrak has no current elements matching this query. Try part of "
                "the name, a NORAD catalogue number or an international designator; "
                "satellite_info and orbital_elements also check SatNOGS DB, which "
                "lists some new satellites before the public catalogue does."
            )
        return {
            "query": text,
            "count": len(records),
            "truncated": len(records) > limit,
            "satellites": [_gp_summary(record) for record in records[:limit]],
            "source": "CelesTrak",
            "notes": notes,
        }

    def satellite_info(self, norad_id: int) -> Dict[str, Any]:
        """Look up a satellite's catalogue record and its SatNOGS DB entry.

        Returns the CelesTrak satellite catalogue (SATCAT) record, with the
        object type, operational status, owner, launch date and site, decay
        date, period, inclination, apogee, perigee and radar cross-section,
        and the SatNOGS DB entry, with other names, status, operator and
        website. A part is ``null`` when that source has no record, and
        ``warnings`` names any source that could not be reached.
        """
        norad_id = _norad(norad_id)
        warnings: List[str] = []
        catalogue = satnogs = None
        try:
            records = _records(self.client.satcat(norad_id=norad_id), "CelesTrak SATCAT")
            catalogue = _satcat_summary(records[0]) if records else None
        except SatelliteAPIError as exc:
            warnings.append(f"CelesTrak SATCAT: {exc}")
        try:
            entries = _records(self.client.satnogs_satellites(norad_id=norad_id), "SatNOGS DB")
            satnogs = entries[0] if entries else None
        except SatelliteAPIError as exc:
            warnings.append(f"SatNOGS DB: {exc}")
        if catalogue is None and satnogs is None:
            if warnings:
                raise SatelliteAPIError("; ".join(warnings))
            raise ValueError(
                f"No satellite with NORAD catalogue number {norad_id} was found "
                "in the CelesTrak catalogue or SatNOGS DB"
            )
        return {
            "norad_id": norad_id,
            "catalogue": catalogue,
            "satnogs": satnogs,
            "warnings": warnings,
        }

    def orbital_elements(self, norad_id: int) -> Dict[str, Any]:
        """Return a satellite's current orbital elements and the orbit they describe.

        Fetches the latest elements from CelesTrak, or from SatNOGS DB for
        satellites CelesTrak does not carry, and gives their epoch and age
        in days, the period, mean motion, inclination, eccentricity, right
        ascension of the ascending node, argument of perigee, mean anomaly,
        drag term (B*), semi-major axis and the apogee and perigee
        altitudes, along with the raw elements. Prediction errors grow as
        the elements age.
        """
        norad_id, entry, model = self._model(norad_id)
        epoch = _epoch(model)
        radius = model.radiusearthkm
        age = (datetime.now(timezone.utc) - epoch).total_seconds() / 86400.0
        return {
            "norad_id": norad_id,
            "name": entry["name"],
            "source": entry["source"],
            "epoch": _iso(epoch),
            "age_days": round(age, 2),
            "period_minutes": round(2.0 * math.pi / model.no_kozai, 3),
            "mean_motion_rev_per_day": round(model.no_kozai * 1440.0 / (2.0 * math.pi), 8),
            "inclination_deg": round(math.degrees(model.inclo), 4),
            "eccentricity": round(model.ecco, 7),
            "raan_deg": round(math.degrees(model.nodeo), 4),
            "argument_of_perigee_deg": round(math.degrees(model.argpo), 4),
            "mean_anomaly_deg": round(math.degrees(model.mo), 4),
            "bstar": model.bstar,
            "semi_major_axis_km": round(model.a * radius, 1),
            "apogee_altitude_km": round(model.alta * radius, 1),
            "perigee_altitude_km": round(model.altp * radius, 1),
            "elements": entry["elements"],
        }

    def satellite_position(
        self,
        norad_id: int,
        time: Optional[str] = None,
        observer_latitude: Optional[float] = None,
        observer_longitude: Optional[float] = None,
        observer_altitude: float = 0.0,
    ) -> Dict[str, Any]:
        """Return where a satellite is: the point beneath it, its altitude and speed.

        Gives the geodetic latitude and longitude of the point directly
        below the satellite, its altitude above the WGS 84 ellipsoid and its
        inertial speed at ``time`` (default now). With an observer's
        latitude and longitude it also gives the azimuth, elevation, range
        and range rate from there and whether the satellite is above the
        horizon. ``notes`` warns when the elements are more than a week
        from ``time``.
        """
        if (observer_latitude is None) != (observer_longitude is None):
            raise ValueError("Give both observer_latitude and observer_longitude, or neither")
        observer = None
        if observer_latitude is not None:
            observer = _observer(observer_latitude, observer_longitude, observer_altitude)
        when = _parse_time(time, "time")
        norad_id, entry, model = self._model(norad_id)
        latitude, longitude, altitude = tracking.subpoint(model, when)
        _, velocity = tracking.state_vector(model, when)
        result: Dict[str, Any] = {
            "norad_id": norad_id,
            "name": entry["name"],
            "time": _iso(when),
            "latitude_deg": round(latitude, 4),
            "longitude_deg": round(longitude, 4),
            "altitude_km": round(altitude / 1000.0, 2),
            "speed_km_s": round(math.sqrt(sum(v * v for v in velocity)) / 1000.0, 3),
            "elements_epoch": _iso(_epoch(model)),
            "elements_source": entry["source"],
            "notes": _age_notes(model, when),
        }
        if observer is not None:
            azimuth, elevation, distance, rate = tracking.look_angles(model, *observer, when)
            result["observer"] = {
                "latitude_deg": observer[0],
                "longitude_deg": observer[1],
                "altitude_m": observer[2],
                "azimuth_deg": round(azimuth, 2),
                "elevation_deg": round(elevation, 2),
                "range_km": round(distance / 1000.0, 2),
                "range_rate_km_s": round(rate / 1000.0, 4),
                "above_horizon": elevation > 0.0,
            }
        return result

    def predict_passes(
        self,
        norad_id: int,
        latitude: float,
        longitude: float,
        altitude: float = 0.0,
        hours: float = 24.0,
        min_elevation: float = 10.0,
        start: Optional[str] = None,
        max_passes: int = 20,
    ) -> Dict[str, Any]:
        """Predict when a satellite passes over a ground station.

        Searches ``hours`` ahead (up to 240) from ``start`` (default now)
        for passes that climb at least ``min_elevation`` degrees above the
        horizon, and gives each pass's rise, highest point and set times in
        UTC with their azimuths, the maximum elevation and the duration in
        seconds. A pass already under way at the start has no rise time and
        one still under way at the end has no set time. Times are computed
        to about 0.1 s; how well they match reality depends on the age of
        the elements, and ``notes`` warns when they are more than a week
        from the search window.
        """
        latitude, longitude, altitude = _observer(latitude, longitude, altitude)
        hours = _bounded(hours, "hours", 0.0, _MAX_HOURS)
        if hours <= 0.0:
            raise ValueError("hours must be positive")
        max_passes = _count(max_passes, "max_passes", 100)
        min_elevation = _bounded(min_elevation, "min_elevation", -90.0, 89.0)
        begin = _parse_time(start, "start")
        finish = begin + timedelta(hours=hours)
        norad_id, entry, model = self._model(norad_id)
        found = tracking.passes(
            model, latitude, longitude, altitude, begin, hours * 3600.0, min_elevation
        )
        passes = [
            {
                "rise_time": _iso(item["rise_time"]),
                "rise_azimuth_deg": _round(item["rise_azimuth"], 1),
                "max_time": _iso(item["max_time"]),
                "max_elevation_deg": round(item["max_elevation"], 1),
                "max_azimuth_deg": round(item["max_azimuth"], 1),
                "set_time": _iso(item["set_time"]),
                "set_azimuth_deg": _round(item["set_azimuth"], 1),
                "duration_s": _round(item["duration"], 0),
            }
            for item in found[:max_passes]
        ]
        return {
            "norad_id": norad_id,
            "name": entry["name"],
            "observer": {"latitude_deg": latitude, "longitude_deg": longitude, "altitude_m": altitude},
            "start": _iso(begin),
            "end": _iso(finish),
            "min_elevation_deg": min_elevation,
            "count": len(found),
            "truncated": len(found) > max_passes,
            "passes": passes,
            "elements_epoch": _iso(_epoch(model)),
            "elements_source": entry["source"],
            "notes": _age_notes(model, begin, finish),
        }

    def radio_transmitters(self, norad_id: int, active_only: bool = True) -> Dict[str, Any]:
        """List a satellite's radio transmitters, transceivers and transponders from SatNOGS DB.

        Each entry gives the description, type, status, mode (such as FM,
        CW or BPSK), baud rate, service (such as Amateur) and the uplink and
        downlink frequencies in hertz; a transponder covers a range of each.
        ``active_only`` keeps only the transmitters SatNOGS lists as active.
        Use doppler_frequencies to correct the frequencies for the
        satellite's motion.
        """
        norad_id = _norad(norad_id)
        items = _records(self.client.transmitters(norad_id=norad_id), "SatNOGS DB")
        if active_only:
            items = [item for item in items if _is_active(item)]
        return {
            "norad_id": norad_id,
            "count": len(items),
            "transmitters": [_transmitter_summary(item) for item in items],
            "source": "SatNOGS DB (CC BY-SA 4.0)",
        }

    def doppler_frequencies(
        self,
        norad_id: int,
        latitude: float,
        longitude: float,
        altitude: float = 0.0,
        time: Optional[str] = None,
        frequency_hz: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Work out Doppler-corrected frequencies for listening to and transmitting to a satellite.

        At ``time`` (default now) it finds the satellite's azimuth,
        elevation, range and range rate from the ground station, then, for
        ``frequency_hz`` or each active SatNOGS transmitter: the frequency to
        tune a receiver to for the downlink, the frequency to transmit on so
        the satellite receives the uplink, the Doppler shift and the
        free-space path loss. Frequencies are in hertz. Transmitting needs a
        licence for the frequency used; this tool only calculates.
        """
        latitude, longitude, altitude = _observer(latitude, longitude, altitude)
        frequency = None
        if frequency_hz is not None:
            frequency = _number(frequency_hz)
            if frequency is None or frequency <= 0.0:
                raise ValueError("frequency_hz must be positive")
        when = _parse_time(time, "time")
        norad_id, entry, model = self._model(norad_id)
        azimuth, elevation, distance, rate = tracking.look_angles(
            model, latitude, longitude, altitude, when
        )
        if frequency is not None:
            channels = [{"description": "Requested frequency", "downlink_low": frequency, "uplink_low": frequency}]
        else:
            channels = [
                item
                for item in _records(self.client.transmitters(norad_id=norad_id), "SatNOGS DB")
                if _is_active(item)
            ]
        frequencies = []
        for channel in channels:
            item: Dict[str, Any] = {
                "description": channel.get("description"),
                "mode": channel.get("mode"),
            }
            for edge in ("low", "high"):
                downlink = _number(channel.get(f"downlink_{edge}"))
                if downlink and downlink > 0.0:
                    item[f"downlink_{edge}_hz"] = round(downlink)
                    item[f"receive_{edge}_hz"] = round(tracking.downlink_frequency(downlink, rate))
                    item[f"doppler_{edge}_hz"] = round(tracking.doppler_shift(downlink, rate))
                    item[f"path_loss_{edge}_db"] = round(
                        tracking.free_space_path_loss(distance, downlink), 1
                    )
                uplink = _number(channel.get(f"uplink_{edge}"))
                if uplink and uplink > 0.0:
                    item[f"uplink_{edge}_hz"] = round(uplink)
                    item[f"transmit_{edge}_hz"] = round(tracking.uplink_frequency(uplink, rate))
            if len(item) > 2:
                frequencies.append(item)
        notes = _age_notes(model, when)
        if elevation <= 0.0:
            notes.append(
                "The satellite is below the horizon at this time; use predict_passes "
                "to find when it is in view."
            )
        if not frequencies:
            notes.append(
                "SatNOGS lists no active transmitters with frequencies for this "
                "satellite; pass frequency_hz to correct a frequency you know."
            )
        return {
            "norad_id": norad_id,
            "name": entry["name"],
            "time": _iso(when),
            "observer": {"latitude_deg": latitude, "longitude_deg": longitude, "altitude_m": altitude},
            "azimuth_deg": round(azimuth, 2),
            "elevation_deg": round(elevation, 2),
            "range_km": round(distance / 1000.0, 2),
            "range_rate_km_s": round(rate / 1000.0, 4),
            "above_horizon": elevation > 0.0,
            "frequencies": frequencies,
            "notes": notes,
        }

    def satnogs_observations(
        self, norad_id: int, status: str = "good", limit: int = 10
    ) -> Dict[str, Any]:
        """Find recordings of a satellite made by SatNOGS ground stations.

        Lists recent observations from the SatNOGS Network of volunteer
        ground stations, each with the station, start and end times,
        transmitter, frequency, status and links to the observation page,
        waterfall, audio and archive, and how many decoded data frames it
        holds. ``status`` filters on how the observation was rated, such as
        ``good`` (the default) or ``bad``; ``all`` lists every completed
        observation. Returns at most 25.
        """
        norad_id = _norad(norad_id)
        limit = _count(limit, "limit", 25)
        status = (status or "all").strip().lower()
        if status == "all":
            # The unfiltered listing includes scheduled future observations.
            found = self.client.observations(norad_id=norad_id, end=datetime.now(timezone.utc))
        else:
            found = self.client.observations(norad_id=norad_id, status=status)
        items = _records(found, "SatNOGS Network")[:limit]
        return {
            "norad_id": norad_id,
            "count": len(items),
            "observations": [_observation_summary(item) for item in items],
            "source": "SatNOGS Network (CC BY-SA 4.0)",
        }


# -- MCP server ---------------------------------------------------------------


def _tool_function(method: Any, tool_error: Any, field: Any) -> Any:
    """Wrap a tool method so the SDK sees described parameters and readable errors."""
    hints = typing.get_type_hints(method)
    signature = inspect.signature(method)
    parameters = [
        parameter.replace(
            annotation=Annotated[
                hints[parameter.name], field(description=_PARAMETERS[parameter.name])
            ]
        )
        for parameter in signature.parameters.values()
    ]

    def call(**arguments: Any) -> Any:
        try:
            return method(**arguments)
        except (ValueError, ImportError, SatelliteAPIError) as exc:
            # The SDK hides other exceptions' messages from the model.
            raise tool_error(str(exc)) from exc

    call.__name__ = method.__name__
    call.__qualname__ = method.__qualname__
    call.__doc__ = inspect.getdoc(method)
    # The SDK sends a built-in dict as the structured result itself, but
    # wraps a typing.Dict in {"result": ...}.
    call.__signature__ = signature.replace(  # type: ignore[attr-defined]
        parameters=parameters, return_annotation=dict[str, Any]
    )
    return call


def create_server(tools: Optional[SatelliteTools] = None) -> Any:
    """Return an MCP server (an ``mcp.server.MCPServer``) that serves the satellite tools.

    Registers each :class:`SatelliteTools` method as a read-only tool. Pass
    ``tools`` to serve a configured instance, for example one with its own
    :class:`~aero.satellite.SatelliteClient`. Needs the ``mcp`` extra.
    """
    try:
        from mcp.server import MCPServer
        from mcp.server.mcpserver.exceptions import ToolError
        from mcp.types import ToolAnnotations
        from pydantic import Field
    except ImportError as exc:
        raise ImportError(
            f"The MCP server needs the mcp package. Install it with: {_INSTALL_HINT}"
        ) from exc
    if tools is None:
        tools = SatelliteTools()
    server = MCPServer(
        name=SERVER_NAME,
        title="aero satellite tools",
        instructions=INSTRUCTIONS,
        website_url="https://charles2ke.github.io/aero/",
        version=__version__,
    )
    for name, title in _TOOLS:
        method = getattr(tools, name)
        server.add_tool(
            _tool_function(method, ToolError, Field),
            name=name,
            title=title,
            description=inspect.getdoc(method),
            annotations=ToolAnnotations(title=title, read_only_hint=True, open_world_hint=True),
            structured_output=True,
        )
    return server


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Run the satellite MCP server; this is the ``aero-mcp`` command.

    Serves over standard input and output by default, which is how desktop
    MCP clients start local servers. ``--transport streamable-http`` serves
    over HTTP instead, at ``http://<host>:<port>/mcp``.
    """
    parser = argparse.ArgumentParser(
        prog="aero-mcp",
        description="MCP server for finding, tracking and listening to satellites.",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="how MCP clients connect (default: stdio)",
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="address for streamable-http (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=8000, help="port for streamable-http (default: 8000)"
    )
    parser.add_argument("--version", action="version", version=f"aero {__version__}")
    args = parser.parse_args(argv)
    server = create_server()
    if args.transport == "stdio":
        server.run()
    else:
        server.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
