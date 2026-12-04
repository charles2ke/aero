"""Connectivity to public satellite catalogue, orbit and radio data services.

This module provides a lightweight client, :class:`SatelliteClient`, for
finding any catalogued satellite and fetching what you need to track it
and listen to it:

- **CelesTrak GP** — current orbital elements for every public object in
  the satellite catalogue, ready for the SGP4 propagator in
  :mod:`aero.tracking`, via https://celestrak.org/NORAD/elements/gp.php.
  CelesTrak updates GP data every two hours and answers clients that
  exceed its usage limits with HTTP errors, so cache results rather than
  polling. Objects catalogued since 11 July 2026 have six-digit catalogue
  numbers, which the two-line element (TLE) format cannot hold, so prefer
  the default JSON format.
- **CelesTrak SATCAT** — catalogue records with each object's type,
  operational status, owner, launch and decay dates and orbit, via
  https://celestrak.org/satcat/records.php.
- **SatNOGS DB** — the Libre Space Foundation's crowd-sourced database of
  satellites and their radio transmitters (frequencies, modes and baud
  rates), with orbital elements for newly launched satellites that are
  not yet in the public catalogue, via https://db.satnogs.org/api/.
- **SatNOGS Network** — observations recorded by the SatNOGS network of
  volunteer ground stations, with links to their waterfalls, audio and
  decoded data, via https://network.satnogs.org/api/.

All of these services offer read-only access without requiring an API key
or account, so :class:`SatelliteClient` needs no credentials. SatNOGS
publishes its data under the CC BY-SA 4.0 licence.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional, Union

import requests

from . import __version__

#: URL for the CelesTrak general perturbations (GP) orbital element service.
CELESTRAK_GP_URL = "https://celestrak.org/NORAD/elements/gp.php"

#: URL for the CelesTrak satellite catalogue (SATCAT) record service.
CELESTRAK_SATCAT_URL = "https://celestrak.org/satcat/records.php"

#: Base URL for the SatNOGS DB API (satellites, transmitters, elements).
SATNOGS_DB_BASE_URL = "https://db.satnogs.org/api"

#: Base URL for the SatNOGS Network API (ground station observations).
SATNOGS_NETWORK_BASE_URL = "https://network.satnogs.org/api"

#: Default HTTP request timeout, in seconds.
DEFAULT_TIMEOUT = 30

#: ``User-Agent`` header sent by sessions the client creates, so the data
#: services can identify the client.
USER_AGENT = f"aero/{__version__} (https://github.com/charles2ke/aero)"

_JSON_FORMATS = ("json", "json-pretty")


class SatelliteAPIError(RuntimeError):
    """Raised when a satellite data service request fails or errors out."""


def _selector(
    norad_id: Optional[int],
    intdes: Optional[str],
    group: Optional[str],
    name: Optional[str],
) -> Dict[str, Any]:
    chosen = {
        key: value
        for key, value in (
            ("CATNR", norad_id),
            ("INTDES", intdes),
            ("GROUP", group),
            ("NAME", name),
        )
        if value is not None
    }
    if len(chosen) != 1:
        raise ValueError("Provide exactly one of norad_id, intdes, group or name")
    return chosen


def _no_data(text: str) -> bool:
    # CelesTrak answers a query that matches nothing with a short message
    # such as "No GP data found", sometimes with HTTP status 404.
    text = text.strip().rstrip(".")
    return len(text) <= 80 and text.startswith("No ") and text.endswith(" found")


def _timestamp(value: Union[str, datetime]) -> str:
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return str(value)


class SatelliteClient:
    """Client providing connectivity to satellite catalogue, orbit and radio data.

    Parameters
    ----------
    session:
        Optional :class:`requests.Session` to use for HTTP requests. A new
        session sending :data:`USER_AGENT` is created if not provided; a
        session you pass in is used as is.
    timeout:
        Request timeout, in seconds.
    """

    def __init__(
        self,
        session: Optional[requests.Session] = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if session is None:
            session = requests.Session()
            session.headers["User-Agent"] = USER_AGENT
        self.session = session
        self.timeout = timeout

    # -- internal helpers -------------------------------------------------

    def _request(self, url: str, params: Optional[dict]) -> Any:
        try:
            return self.session.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            raise SatelliteAPIError(f"Request to {url} failed: {exc}") from exc

    def _check(self, url: str, response: Any) -> None:
        if not response.ok:
            raise SatelliteAPIError(
                f"Satellite data service request to {url} failed with status "
                f"{response.status_code}: {response.text}"
            )

    def _json(self, url: str, response: Any) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise SatelliteAPIError(
                f"Satellite data service at {url} returned invalid JSON: "
                f"{response.text[:200]}"
            ) from exc

    def _get(self, url: str, params: Optional[dict] = None) -> Any:
        response = self._request(url, params)
        self._check(url, response)
        return self._json(url, response)

    def _get_celestrak(self, url: str, params: dict, fmt: str) -> Any:
        response = self._request(url, params)
        if _no_data(response.text):
            return [] if fmt in _JSON_FORMATS else ""
        self._check(url, response)
        if fmt in _JSON_FORMATS:
            return self._json(url, response)
        return response.text

    # -- CelesTrak -----------------------------------------------------------

    def elements(
        self,
        norad_id: Optional[int] = None,
        intdes: Optional[str] = None,
        group: Optional[str] = None,
        name: Optional[str] = None,
        fmt: str = "json",
    ) -> Any:
        """Return current orbital elements from CelesTrak's GP service.

        Choose objects with exactly one of a ``norad_id`` (catalogue
        number), an international designator ``intdes`` (``"1998-067A"`` for
        one object or ``"1998-067"`` for a whole launch), a CelesTrak
        ``group`` (such as ``"stations"``, ``"amateur"`` or ``"active"``) or
        a ``name`` fragment. ``fmt`` selects the CelesTrak format:
        ``"json"`` (a list of OMM records, recommended) or a text format such
        as ``"csv"``, ``"xml"`` or ``"tle"`` (returned as a string). TLE
        output omits objects with catalogue numbers above 99999. A query
        that matches nothing returns an empty list (or an empty string).
        """
        params = _selector(norad_id, intdes, group, name)
        fmt = fmt.lower()
        params["FORMAT"] = fmt
        return self._get_celestrak(CELESTRAK_GP_URL, params, fmt)

    def satcat(
        self,
        norad_id: Optional[int] = None,
        intdes: Optional[str] = None,
        group: Optional[str] = None,
        name: Optional[str] = None,
        payloads: bool = False,
        on_orbit: bool = False,
        active: bool = False,
        max_results: Optional[int] = None,
        fmt: str = "json",
    ) -> Any:
        """Return satellite catalogue (SATCAT) records from CelesTrak.

        Choose objects with exactly one of ``norad_id``, ``intdes``,
        ``group`` or ``name``, as for :meth:`elements`. Keep only
        ``payloads`` (no rocket bodies or debris), objects still
        ``on_orbit`` or ``active`` satellites, and cap the number of
        records with ``max_results``. Each JSON record gives the object's
        name, international designator, catalogue number, type (``PAY``,
        ``R/B``, ``DEB`` or ``UNK``), operational status code (``+`` for
        operational), owner, launch and decay dates, period (minutes),
        inclination (degrees), apogee and perigee (km). A query that
        matches nothing returns an empty list.
        """
        params = _selector(norad_id, intdes, group, name)
        for key, flag in (("PAYLOADS", payloads), ("ONORBIT", on_orbit), ("ACTIVE", active)):
            if flag:
                params[key] = 1
        if max_results is not None:
            params["MAX"] = max_results
        fmt = fmt.lower()
        params["FORMAT"] = fmt
        return self._get_celestrak(CELESTRAK_SATCAT_URL, params, fmt)

    # -- SatNOGS DB ----------------------------------------------------------

    def satnogs_satellites(self, norad_id: Optional[int] = None) -> Any:
        """Return satellites from SatNOGS DB, optionally only ``norad_id``.

        Each entry includes the SatNOGS satellite identifier (``sat_id``),
        name and other names, status, operator and website. SatNOGS changed
        its satellite status values in 2026, so treat ``status`` as
        descriptive text rather than a fixed set.
        """
        params: dict = {"format": "json"}
        if norad_id is not None:
            params["norad_cat_id"] = norad_id
        return self._get(f"{SATNOGS_DB_BASE_URL}/satellites/", params)

    def transmitters(
        self, norad_id: Optional[int] = None, alive: Optional[bool] = None
    ) -> Any:
        """Return radio transmitters from SatNOGS DB, optionally for one ``norad_id``.

        Each transmitter has a ``description``, ``type``, ``status`` (such
        as ``"active"``), uplink and downlink frequency limits in hertz
        (``uplink_low``, ``uplink_high``, ``downlink_low`` and
        ``downlink_high``, each ``None`` when unused), ``mode``, ``baud``,
        ``invert`` (whether a transponder inverts its passband) and
        ``service``. Set ``alive`` to keep only transmitters that are (or
        are not) believed to be working.
        """
        params: dict = {"format": "json"}
        if norad_id is not None:
            params["satellite__norad_cat_id"] = norad_id
        if alive is not None:
            params["alive"] = "true" if alive else "false"
        return self._get(f"{SATNOGS_DB_BASE_URL}/transmitters/", params)

    def satnogs_tle(self, norad_id: Optional[int] = None) -> Any:
        """Return the latest two-line elements in SatNOGS DB, optionally for one ``norad_id``.

        Each entry has the name line ``tle0``, the element lines ``tle1``
        and ``tle2``, the ``tle_source`` and when it was ``updated``.
        SatNOGS carries elements for newly launched satellites that are not
        yet in the public catalogue, often under temporary catalogue
        numbers.
        """
        params: dict = {"format": "json"}
        if norad_id is not None:
            params["norad_cat_id"] = norad_id
        return self._get(f"{SATNOGS_DB_BASE_URL}/tle/", params)

    # -- SatNOGS Network -----------------------------------------------------

    def observations(
        self,
        norad_id: Optional[int] = None,
        status: Optional[str] = None,
        ground_station: Optional[int] = None,
        start: Optional[Union[str, datetime]] = None,
        end: Optional[Union[str, datetime]] = None,
    ) -> Any:
        """Return observations from the SatNOGS Network.

        Filter by satellite ``norad_id``, observation ``status`` (such as
        ``"good"``), ``ground_station`` identifier and time: ``start`` keeps
        observations that start on or after it and ``end`` those that end
        on or before it (ISO 8601 strings or datetimes; naive datetimes are
        taken as UTC). Returns the first page of results, up to 25
        observations, each with its ground station, times, transmitter,
        frequency and links to the waterfall, audio and decoded data. The
        unfiltered listing also includes scheduled observations that have
        not happened yet.
        """
        params: dict = {"format": "json"}
        if norad_id is not None:
            params["satellite__norad_cat_id"] = norad_id
        if status is not None:
            params["status"] = status
        if ground_station is not None:
            params["ground_station"] = ground_station
        if start is not None:
            params["start"] = _timestamp(start)
        if end is not None:
            params["end"] = _timestamp(end)
        return self._get(f"{SATNOGS_NETWORK_BASE_URL}/observations/", params)
