# aero

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![Website](https://img.shields.io/badge/website-charles2ke.github.io%2Faero-5cc8ff.svg)](https://charles2ke.github.io/aero/)
[![Deploy website to GitHub Pages](https://github.com/charles2ke/aero/actions/workflows/pages.yml/badge.svg)](https://github.com/charles2ke/aero/actions/workflows/pages.yml)

A small, dependency-light Python library of common aerospace engineering
calculations — standard atmosphere, aerodynamics, orbital mechanics,
rocketry and great-circle navigation — plus read-only clients for public
space-agency data services (NASA, ESA, ISS and ISRO) and satellite data
(CelesTrak and SatNOGS), SGP4 satellite tracking, and an optional
[MCP server](#satellite-mcp-server) that lets AI assistants find, track
and listen to any catalogued satellite.

**Website: <https://charles2ke.github.io/aero/>** — interactive calculators,
a live data explorer, a searchable API reference and the latest changes at
each data source. Press <kbd>Ctrl</kbd> <kbd>K</kbd> (<kbd>⌘</kbd>
<kbd>K</kbd> on a Mac) or <kbd>/</kbd> to search, or link straight to a
search such as <https://charles2ke.github.io/aero/?q=delta_v>.

The calculation helpers are pure Python with type hints and use SI units,
except that `aero.navigation` and `aero.tracking` take latitudes,
longitudes and other angles in degrees (and `central_angle` returns
radians). The data-service clients
perform HTTP requests and return the provider's payload as-is, so their
values are in whatever units the service publishes. Everything is covered
by tests.

## Contents

- [What's new](#whats-new)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Modules](#modules)
  - [Calculation modules](#calculation-modules)
  - [Data-service clients](#data-service-clients)
- [Units and conventions](#units-and-conventions)
- [Project layout](#project-layout)
- [Connecting to NASA programs](#connecting-to-nasa-programs)
- [Connecting to European space programs](#connecting-to-european-space-programs)
- [Connecting to International Space Station programs](#connecting-to-international-space-station-programs)
- [Connecting to ISRO programs](#connecting-to-isro-programs)
- [Tracking any satellite](#tracking-any-satellite)
- [Satellite MCP server](#satellite-mcp-server)
- [Error handling](#error-handling)
- [Website](#website)
- [Running tests](#running-tests)
- [License](#license)

## What's new

### 4 December 2026

- **Satellite MCP server.** `aero-mcp` is a
  [Model Context Protocol](https://modelcontextprotocol.io/) server. It
  gives AI assistants such as Claude Desktop and GitHub Copilot in VS Code
  eight read-only tools to find any catalogued satellite, look up its
  catalogue record and orbit, work out where it is, predict when it passes
  over a ground station, list its radio transmitters, Doppler-correct
  their frequencies and find SatNOGS recordings of it. Install it with the
  `mcp` extra; see [Satellite MCP server](#satellite-mcp-server). The
  server never transmits: talking to a satellite takes a radio, an antenna
  and, on most frequencies, a licence.
- **Any satellite.** `aero.satellite.SatelliteClient` fetches orbital
  elements and catalogue records from CelesTrak, and satellites, radio
  transmitters, elements and ground-station observations from SatNOGS,
  without an API key.
- **Satellite tracking.** `aero.tracking` turns orbital elements into
  positions, look angles and pass predictions with the SGP4 propagator,
  which the `satellite` extra installs, and corrects radio frequencies for
  Doppler shift. Its tests compare it with the SGP4 verification cases
  from Vallado et al. (2006) and with positions and pass times computed by
  Skyfield.
- **Website.** New module cards, a satellite data explorer, a radio link
  calculator for Doppler shift and path loss, CelesTrak and SatNOGS on the
  sources board, and a section on connecting AI assistants to the MCP
  server.

### 29 November 2026

- **Standard atmosphere to 86 km.** `aero.atmosphere` now covers all seven
  layers of the 1976 U.S. Standard Atmosphere, up to 84,852 m geopotential
  altitude (86 km above sea level) instead of 20 km. It is identical to the
  ISA below 32 km, and results below 20 km match the previous model to
  within floating-point rounding.
- **Air viscosity and altitude conversions.** `dynamic_viscosity()` and
  `kinematic_viscosity()` use Sutherland's law (pass only the result of
  `dynamic_viscosity()` to
  `aerodynamics.reynolds_number()`), and `geopotential_altitude()` and
  `geometric_altitude()` convert to and from height above sea level.
- **Hohmann transfers.** `orbital.hohmann_delta_v()` returns both burns of
  a transfer between coplanar circular orbits, and
  `orbital.hohmann_transfer_time()` returns its coast time.
- **Website calculators.** The standard-atmosphere calculator now reaches
  84,852 m and shows viscosity and geometric altitude. A new Hohmann
  transfer calculator sits next to the circular-orbit one.
- **NASA DONKI moved.** NASA's Community Coordinated Modeling Center made
  `ccmc.gsfc.nasa.gov/DONKI-API` the official DONKI API on 30 September
  2026, and `api.nasa.gov/DONKI` requests have been reported to redirect to
  a news page. `NASAClient.donki_notifications()` now calls CCMC directly,
  without an API key; its parameters are unchanged.
- **ESA Gaia Archive closed until DR4.** ESA closed the Gaia Archive on
  25 November 2026 to prepare for Gaia DR4, which it publishes when the
  archive reopens on 2 December 2026 at 12:00 CET. Expect `gaia_query()` to
  fail until then; it keeps defaulting to `gaiadr3.gaia_source`.
- **Launch Library 2 User-Agent.** As The Space Devs ask, `ISROClient`
  now identifies itself with a `User-Agent` header such as
  `aero/0.1.0 (https://github.com/charles2ke/aero)`. Sessions you pass in
  keep their own headers.
- **Python 3.11 or newer.** Python 3.8, 3.9 and 3.10 have reached end of
  life. `requests` must now be 2.33 or newer: the previous minimum, 2.31,
  is affected by CVE-2024-35195, CVE-2024-47081 and CVE-2026-25645. The
  package declares its MIT licence as an SPDX expression (PEP 639), so
  building it needs setuptools 77 or newer.

### 12 November 2026

The data-service clients were checked against each provider's own
documentation and source repositories.

- **NASA APOD moved.** NASA Science now serves the Astronomy Picture of the
  Day at `science.nasa.gov/wp-json/wp/v2/apod-basic` without an API key,
  and the legacy `api.nasa.gov/planetary/apod` service goes offline on
  1 December 2026. `NASAClient.apod()` uses the new service; `url` is now
  the APOD post page and `hdurl` the image.
- **Three new keyless calls:** `NASAClient.eonet_events()` (EONET v3
  natural events), `NASAClient.image_search()` (NASA Image and Video
  Library) and `ESAClient.neocc_query()` (ADQL on the NEOCC TAP server at
  `dachs.neo.s2p.esa.int`).
- **TechPort moved** to `techport.nasa.gov/api`. `techport_projects()` now
  requires `updated_since`, and an optional TechPort token can be passed as
  `techport_token=` or set in `TECHPORT_API_TOKEN`.
- **Retired and archival NASA feeds.** NASA retired the Mars Rover Photos
  API, so `mars_rover_photos()` is deprecated in favour of
  `image_search()`. The InSight weather feed was last updated in 2021.
- **ESA NEOCC.** `neocc_risk_list()` uses NEOCC's automated download
  service.
- **ESA Gaia.** Gaia DR3 stays the default until ESA publishes Gaia DR4 on
  2 December 2026.
- **ESA Data Discovery Portal.** `open_data_search()` and
  `open_data_dataset()` are deprecated: data.esa.int documents no CKAN API.
- **ISS.** Open Notify serves plain HTTP only and is no longer maintained,
  so `current_location()` and `people_in_space()` now use `http://`, and
  "Where the ISS at?" (`satellite_position()`) is the recommended HTTPS
  source. Prefer CelesTrak's default JSON (OMM) format: the NORAD catalogue
  passed 99,999 in July 2026, and CelesTrak's TLE output omits six-digit
  catalogue numbers.
- **ISRO.** Launch data now comes from Launch Library 2.3.0, which allows
  up to 15 anonymous calls per hour per IP address. The ISRO catalogue API
  is a community project whose data was last updated in January 2025.

## Installation

Python 3.11 or newer is required. The only runtime dependency is
[`requests`](https://pypi.org/project/requests/) 2.33 or newer, used by the
data-service clients. Install straight from GitHub — the `aero` name on
PyPI belongs to an unrelated project:

```bash
pip install git+https://github.com/charles2ke/aero.git
```

Satellite tracking and the MCP server need optional extras. The
`satellite` extra adds the [`sgp4`](https://pypi.org/project/sgp4/)
propagator for `aero.tracking`; the `mcp` extra adds `sgp4` and the
[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) for
the `aero-mcp` server:

```bash
pip install "aero[satellite] @ git+https://github.com/charles2ke/aero.git"
pip install "aero[mcp] @ git+https://github.com/charles2ke/aero.git"
```

Or work from a clone:

```bash
git clone https://github.com/charles2ke/aero.git
cd aero
pip install -e .         # or: pip install -e ".[mcp]"
```

## Quick start

```python
from aero import atmosphere, aerodynamics, navigation, orbital, rocketry

# Standard atmosphere at 5000 m altitude
rho = atmosphere.density(5000)
a = atmosphere.speed_of_sound(5000)
mu = atmosphere.dynamic_viscosity(5000)

# Lift produced by a wing, and the Reynolds number of its 1.5 m chord
L = aerodynamics.lift(rho=rho, velocity=120.0, area=16.2, cl=0.4)
Re = aerodynamics.reynolds_number(rho, velocity=120.0, length=1.5, dynamic_viscosity=mu)

# The thin air near the top of the model, 86 km above sea level
rho_86km = atmosphere.density(atmosphere.geopotential_altitude(86_000))

# Circular low Earth orbit velocity at 400 km altitude
v = orbital.circular_orbital_velocity(orbital.EARTH_MU, orbital.EARTH_RADIUS + 400_000)

# Hohmann transfer from that orbit up to geostationary altitude
leo, geo = orbital.EARTH_RADIUS + 400_000, orbital.EARTH_RADIUS + 35_786_000
burn1, burn2 = orbital.hohmann_delta_v(orbital.EARTH_MU, leo, geo)
coast = orbital.hohmann_transfer_time(orbital.EARTH_MU, leo, geo)  # seconds

# Ideal delta-v of a stage with a 300 s specific impulse engine
ve = rocketry.exhaust_velocity(300.0)
dv = rocketry.delta_v(ve, initial_mass=5500.0, final_mass=1500.0)

# Liftoff thrust-to-weight ratio
twr = rocketry.thrust_to_weight_ratio(thrust_force=7_600_000.0, mass=549_054.0)

# Shortest path (great circle) from New York JFK to London Heathrow
distance = navigation.great_circle_distance(40.6413, -73.7781, 51.4700, -0.4543)
course = navigation.initial_bearing(40.6413, -73.7781, 51.4700, -0.4543)
route = navigation.shortest_path(40.6413, -73.7781, 51.4700, -0.4543, segments=8)
```

## Modules

### Calculation modules

| Module | What it provides |
| --- | --- |
| `aero.atmosphere` | 1976 U.S. Standard Atmosphere, identical to the ISA below 32 km: `temperature`, `pressure`, `density`, `speed_of_sound`, `dynamic_viscosity` and `kinematic_viscosity` up to 84,852 m geopotential altitude (86 km), plus `geopotential_altitude` and `geometric_altitude` conversions. |
| `aero.aerodynamics` | `dynamic_pressure`, `lift`, `drag`, `lift_to_drag_ratio`, `mach_number`, `reynolds_number`. |
| `aero.orbital` | `orbital_velocity` (vis-viva), `circular_orbital_velocity`, `orbital_period`, `escape_velocity`, Hohmann transfers (`hohmann_delta_v`, `hohmann_transfer_time`), plus `EARTH_MU` and `EARTH_RADIUS`. |
| `aero.rocketry` | Tsiolkovsky rocket equation (`delta_v`), `mass_ratio`, `propellant_mass`, `specific_impulse`/`exhaust_velocity`, `thrust`, `mass_flow_rate`, `burn_time`, `thrust_to_weight_ratio`, and multi-stage budgets (`stage_delta_v`, `total_delta_v`). |
| `aero.navigation` | Great-circle navigation over a spherical Earth: `central_angle`, `great_circle_distance`, `initial_bearing`, `final_bearing`, `destination_point`, `intermediate_point`, `shortest_path`. |
| `aero.tracking` | Satellite tracking with SGP4 (`satellite` extra): `satrec` builds a model from CelesTrak OMM or TLE elements, then `state_vector`, `subpoint`, `look_angles` and `passes`. The radio link helpers `doppler_shift`, `downlink_frequency`, `uplink_frequency` and `free_space_path_loss` need no extra. |

### Data-service clients

| Module | Client | Services covered |
| --- | --- | --- |
| `aero.nasa` | `NASAClient` | NASA Open APIs (NeoWs, EPIC), APOD from NASA Science, DONKI space weather from NASA CCMC, EONET natural events, the NASA Image and Video Library, TechPort, the Exoplanet Archive and the archival InSight Mars weather feed. Mars Rover Photos is deprecated. |
| `aero.esa` | `ESAClient` | Copernicus Data Space Ecosystem (Sentinel products), Gaia Archive (DR3), NEOCC near-Earth object risk list and TAP service. The ESA Data Discovery Portal methods are deprecated. |
| `aero.iss` | `ISSClient` | "Where the ISS at?" (state vectors, propagated positions, TLEs), CelesTrak elements for the ISS and the `stations` group, and Open Notify (people in space, basic ISS position; HTTP only). |
| `aero.isro` | `ISROClient` | Community ISRO API (spacecraft, launchers, customer satellites, centres), ISRO launch records from Launch Library 2.3.0, CelesTrak elements for ISRO spacecraft including NavIC (IRNSS). |
| `aero.satellite` | `SatelliteClient` | Any public satellite: CelesTrak GP orbital elements and SATCAT catalogue records, SatNOGS DB satellites, radio transmitters and elements, and SatNOGS Network ground-station observations. |

Only the `api.nasa.gov` endpoints use an API key (TechPort optionally
takes a token); every other service is read-only and needs no account.

### MCP server

| Module | What it provides |
| --- | --- |
| `aero.mcp_server` | The `aero-mcp` command (`main`), `create_server` and `SatelliteTools`, whose eight methods are the server's tools (`mcp` extra). See [Satellite MCP server](#satellite-mcp-server). |

## Units and conventions

- All calculations use **SI units**: metres, seconds, kilograms, kelvin,
  pascals, newtons.
- Altitudes are geopotential altitudes above mean sea level; the standard
  atmosphere is defined up to 84,852 m (86 km above sea level). Convert a
  height above sea level with `atmosphere.geopotential_altitude()`.
- Latitudes and longitudes are in **degrees** (latitude in `[-90, 90]`,
  longitude in `[-180, 360]`); bearings are degrees clockwise from true
  north in `[0, 360)`.
- `aero.tracking` works in meters, m/s, hertz and degrees, with observer
  positions as WGS 84 geodetic coordinates. Times are `datetime` objects;
  naive ones are taken as UTC. The MCP tools instead return kilometers,
  km/s, hertz and degrees, with ISO 8601 UTC times.
- Invalid inputs (for example a negative mass ratio or an out-of-range
  latitude) raise `ValueError`.

## Project layout

```
aero/       library modules (calculations, data-service clients, satellite
            tracking and the MCP server)
scripts/    maintenance scripts (the website's API reference generator)
tests/      pytest suite, with HTTP calls stubbed out
website/    static site: calculators, data explorer, API reference, search
```

## Connecting to NASA programs

`aero.nasa.NASAClient` provides connectivity to several NASA Open APIs.
Register a free API key at https://api.nasa.gov/ and set it via the
`NASA_API_KEY` environment variable (or pass `api_key=...` explicitly). If
no key is provided, NASA's rate-limited `DEMO_KEY` is used.

```python
from aero import nasa

client = nasa.NASAClient()  # uses NASA_API_KEY env var, or DEMO_KEY

client.apod()                                  # latest APOD (NASA Science, no key)
client.apod(start_date="2026-11-01")           # every entry from 1 Nov to today
client.neo_feed(start_date="2026-11-01", end_date="2026-11-07")
client.neo_lookup("2000433")                   # 433 Eros
client.donki_notifications(start_date="2026-11-01", end_date="2026-11-28")  # NASA CCMC, no key
client.epic_natural_images()
client.eonet_events(limit=5)                   # EONET natural events, no key
client.image_search(query="Artemis", media_type="image")  # no key
client.techport_projects(updated_since="2026-01-01")
client.exoplanets(query="select pl_name from ps")  # no key
client.insight_weather()                       # archival: last updated in 2021
```

The API key is only sent to `api.nasa.gov`. `mars_rover_photos()` is
deprecated because NASA retired that API; use `image_search()` for rover
imagery instead.

## Connecting to European space programs

`aero.esa.ESAClient` provides connectivity to public European Space
Agency (ESA) data services. None of these read-only endpoints require an
API key or account.

```python
from aero import esa

client = esa.ESAClient()

client.copernicus_products(                           # Copernicus Sentinel products
    collection="SENTINEL-2", top=5, orderby="ContentDate/Start desc"
)
client.gaia_query("select top 10 * from gaiadr3.gaia_source")  # Gaia Archive (DR3)
client.neocc_risk_list()                              # NEOCC risk list (text)
client.neocc_query("SELECT table_name FROM TAP_SCHEMA.tables")  # NEOCC TAP
```

`open_data_search()` and `open_data_dataset()` still exist but are
deprecated: data.esa.int is a metadata and DOI landing-page portal with no
documented CKAN API.

## Connecting to International Space Station programs

`aero.iss.ISSClient` provides connectivity to public International Space
Station data services. None of these read-only endpoints require an API key
or account.

```python
from aero import iss

client = iss.ISSClient()

client.satellite_position()                  # Where the ISS at?: ISS state vector
client.satellite_positions([1436029892])     # Where the ISS at?: up to 10 timestamps
client.tle()                                 # Where the ISS at?: latest ISS TLE
client.celestrak_elements()                  # CelesTrak: ISS elements (JSON/OMM)
client.station_elements()                    # CelesTrak: all "stations" group objects
client.people_in_space()                     # Open Notify: crew currently in orbit
client.current_location()                    # Open Notify: ISS ground track point
```

Open Notify only serves plain HTTP, is no longer maintained and updates
its crew list by hand, so prefer `satellite_position()` for positions.

## Connecting to ISRO programs

`aero.isro.ISROClient` provides connectivity to public Indian Space
Research Organisation (ISRO) data services. None of these read-only
endpoints require an API key or account.

```python
from aero import isro

client = isro.ISROClient()

client.spacecrafts()                     # ISRO API: spacecraft and satellites
client.launchers()                       # ISRO API: launch vehicles
client.customer_satellites()             # ISRO API: customer satellites launched
client.centres()                         # ISRO API: ISRO centres and units
client.launches(limit=10)                # Launch Library 2: past ISRO launches
client.launches(upcoming=True)           # Launch Library 2: upcoming ISRO launches
client.agency()                          # Launch Library 2: ISRO agency metadata
client.celestrak_elements(norad_id=41384)  # CelesTrak: elements for one spacecraft
client.navic_elements()                  # CelesTrak: NavIC (IRNSS) constellation
```

The ISRO catalogue endpoints come from
[isro/api](https://github.com/isro/api), a community project rather than an
official ISRO service. Launch Library 2 allows up to 15 anonymous calls per
hour per IP address. As The Space Devs ask, the client's own session sends
a descriptive `User-Agent` header (`isro.USER_AGENT`); a session you pass
in is used as is.

## Tracking any satellite

`aero.satellite.SatelliteClient` finds any satellite in the public
catalogue and fetches what you need to track it and listen to it. None of
these read-only endpoints require an API key or account.

```python
from aero import satellite

client = satellite.SatelliteClient()

client.elements(norad_id=25544)          # CelesTrak GP: ISS elements (JSON/OMM)
client.elements(name="NOAA")             # CelesTrak GP: every name containing NOAA
client.elements(intdes="1998-067")       # CelesTrak GP: every object from one launch
client.elements(group="amateur")         # CelesTrak GP: a CelesTrak group
client.satcat(norad_id=25544)            # CelesTrak SATCAT: catalogue record
client.satnogs_satellites(norad_id=25544)  # SatNOGS DB: names, status, operator
client.transmitters(norad_id=25544)      # SatNOGS DB: radio transmitters
client.satnogs_tle(norad_id=25544)       # SatNOGS DB: latest elements
client.observations(norad_id=25544, status="good")  # SatNOGS Network recordings
```

`aero.tracking` turns those elements into positions, look angles and pass
predictions with the SGP4 propagator (install the `satellite` extra), and
corrects radio frequencies for the satellite's motion:

```python
from aero import satellite, tracking

elements = satellite.SatelliteClient().elements(norad_id=25544)[0]
iss = tracking.satrec(elements)          # an OMM record or a two-line element set

lat, lon, alt = tracking.subpoint(iss)   # the point beneath the ISS now
az, el, rng, rate = tracking.look_angles(iss, 51.48, 0.0, 50.0)  # from London
for p in tracking.passes(iss, 51.48, 0.0, 50.0, min_elevation=10.0):
    print(p["rise_time"], round(p["max_elevation"]), p["set_time"])

tracking.downlink_frequency(437.8e6, rate)  # Hz to tune to for a 437.8 MHz downlink
tracking.uplink_frequency(145.99e6, rate)   # Hz to transmit on for a 145.99 MHz uplink
tracking.free_space_path_loss(rng, 437.8e6)  # dB
```

CelesTrak updates its elements every two hours and asks you to download
data only once per update. It answers clients that exceed its limits with
HTTP errors and may block addresses that keep retrying, so fetch elements
once and reuse them. Request the default JSON (OMM) format: objects
catalogued since July 2026 have six-digit catalogue numbers, which
CelesTrak does not publish as TLEs. Predictions get less accurate as
elements age, so use fresh elements to plan a pass. SatNOGS publishes its
data under the CC BY-SA 4.0 licence.

## Satellite MCP server

`aero-mcp` is a [Model Context Protocol](https://modelcontextprotocol.io/)
server that gives AI assistants tools to find, track and listen to any
catalogued satellite. Ask your assistant "When can I next see the ISS from
London?", "Which frequencies does the ISS transmit on?" or "Show me recent
SatNOGS recordings of the ISS" and it calls the tools below.

Every tool only reads data: the server never transmits. Talking to a
satellite takes a radio, an antenna and, on most frequencies, a licence;
the tools tell you when a satellite is in view and which frequencies to
use.

### Install and run

```bash
pip install "aero[mcp] @ git+https://github.com/charles2ke/aero.git"
aero-mcp                                          # stdio, for desktop MCP clients
aero-mcp --transport streamable-http --port 8000  # http://127.0.0.1:8000/mcp
```

`python -m aero.mcp_server` does the same as `aero-mcp`, and `--host`
changes the address the HTTP server listens on (default `127.0.0.1`). With
[uv](https://docs.astral.sh/uv/), an MCP client can download and start the
server without a separate install:
`uvx --from "aero[mcp] @ git+https://github.com/charles2ke/aero.git" aero-mcp`.

### Connect an AI assistant

**Claude Desktop:** open **Settings → Developer → Edit Config**, add the
server to `claude_desktop_config.json`, then quit and reopen Claude
Desktop.

```json
{
  "mcpServers": {
    "aero-satellites": {
      "command": "uvx",
      "args": ["--from", "aero[mcp] @ git+https://github.com/charles2ke/aero.git", "aero-mcp"]
    }
  }
}
```

**GitHub Copilot in VS Code:** add the server to `.mcp.json` at the root of
your workspace, or to `~/.copilot/mcp-config.json` to use it in every
workspace.

```json
{
  "mcpServers": {
    "aero-satellites": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "aero[mcp] @ git+https://github.com/charles2ke/aero.git", "aero-mcp"],
      "tools": ["*"]
    }
  }
}
```

VS Code's deprecated Local harness reads `.vscode/mcp.json` instead, which
lists servers under `servers` rather than `mcpServers`.

If you installed aero with pip, use `"command": "aero-mcp"` without
`args`. Desktop apps may not see your shell's `PATH`, so give the full
path (from `which uvx` or `which aero-mcp`) if the server does not start.
To use a server started with `--transport streamable-http`, point the
client at its URL instead, such as
`{"type": "http", "url": "http://127.0.0.1:8000/mcp", "tools": ["*"]}` in
VS Code.

### Tools

| Tool | What it does |
| --- | --- |
| `search_satellites` | Finds satellites by name, NORAD catalogue number or international designator in CelesTrak. |
| `satellite_info` | The CelesTrak catalogue record (type, status, owner, launch and decay dates, orbit) and the SatNOGS DB entry. |
| `orbital_elements` | The current elements and their age, and the orbit they describe: period, inclination, apogee, perigee and more. Falls back to SatNOGS DB for satellites CelesTrak does not carry. |
| `satellite_position` | Where the satellite is at a given time: the point beneath it, its altitude and speed, and optionally its azimuth, elevation, range and range rate from an observer. |
| `predict_passes` | Rise, highest point and set times, azimuths and maximum elevation over a ground station, up to 240 hours ahead. |
| `radio_transmitters` | Transmitters, transceivers and transponders from SatNOGS DB, with frequencies, mode, baud rate and service. |
| `doppler_frequencies` | Doppler-corrected receive and transmit frequencies and free-space path loss from a ground station, for the satellite's active SatNOGS transmitters or a frequency you give. |
| `satnogs_observations` | Recent recordings by SatNOGS ground stations, with links to their waterfalls, audio and decoded data. |

Every tool is marked read-only. Times are ISO 8601 in UTC, results give
kilometers, km/s, hertz and degrees, and observer altitudes are meters
above the WGS 84 ellipsoid. An unknown satellite, an invalid argument or
an unreachable service comes back to the assistant as a tool error it can
read and explain.

The server caches each satellite's orbital elements for two hours to stay
within CelesTrak's limits. Results carry a `notes` warning when the
elements are more than a week from the requested time. No API key or
account is needed.

The tools are plain methods of `SatelliteTools`, so they also work without
MCP, and `create_server()` serves a configured instance:

```python
from aero.mcp_server import SatelliteTools, create_server

tools = SatelliteTools()
tools.search_satellites("ISS")
tools.predict_passes(25544, latitude=51.48, longitude=0.0, hours=48)

server = create_server(SatelliteTools(cache_ttl=600))  # reuse elements for 10 minutes
server.run()                                           # serve over stdio
```

## Error handling

Each client raises its own `RuntimeError` subclass — `NASAAPIError`,
`ESAAPIError`, `ISSAPIError`, `ISROAPIError`, `SatelliteAPIError` — when a
request fails or the service returns a non-OK response. Every client also
accepts an injectable `requests.Session` and a `timeout` (seconds), which
is handy for retries, proxies, custom headers and testing.

```python
import requests
from aero import iss

client = iss.ISSClient(session=requests.Session(), timeout=10)

try:
    position = client.satellite_position()
except iss.ISSAPIError as exc:
    print(f"ISS service unavailable: {exc}")
```

`aero.tracking` raises `ValueError` for invalid arguments and when SGP4
cannot propagate the elements to the requested time, for example after the
satellite has decayed. Its SGP4 functions raise `ImportError`, with the
install command, when the `sgp4` package is missing.

## Website

The project website, <https://charles2ke.github.io/aero/>, is a static
site in [`website/`](website/) with no framework or third-party scripts:

- **Search** — press <kbd>Ctrl</kbd> <kbd>K</kbd> (<kbd>⌘</kbd>
  <kbd>K</kbd> on a Mac) or <kbd>/</kbd> to search every function,
  explorer endpoint, data-source update and section. Results jump straight
  to the matching entry. `?q=` links open a pre-filled search, for example
  <https://charles2ke.github.io/aero/?q=delta_v>.
- **Latest from the agencies** — a dated timeline of the data-source
  changes above, with countdowns to upcoming events such as Gaia DR4.
- **Calculators** reproduce the `atmosphere`, `aerodynamics`, `orbital`,
  `rocketry` and `navigation` formulas and the `tracking` radio link
  formulas implemented in the library.
- **Data explorer** — builds the exact request each `nasa`, `esa`, `iss`,
  `isro` and `satellite` client method sends, shows the equivalent Python
  snippet, and can send the request live from the browser. Services that
  block cross-origin calls can be retried once through a public CORS
  proxy; the proxy is never offered when the request carries your own API
  key.
- **Sources & status** — every host each client calls, what it needs and
  what to watch for.
- **AI assistants** — how to connect Claude Desktop, VS Code or another
  MCP client to `aero-mcp`, and what each of its tools does.
- **API reference** — every public function and client method, generated
  from the package's signatures and docstrings.
- One-click copy buttons on every code block, keyboard navigation, and
  animations that switch off for visitors who prefer reduced motion.

For search engines, the page ships a description, canonical URL, Open
Graph and Twitter cards, JSON-LD structured data (including a search
action), an [OpenSearch](website/opensearch.xml) description so browsers
can add the site as a search engine, and a [sitemap](website/sitemap.xml).
A project site cannot serve the domain's root `robots.txt`, so submit
`https://charles2ke.github.io/aero/sitemap.xml` in
[Google Search Console](https://search.google.com/search-console) and
[Bing Webmaster Tools](https://www.bing.com/webmasters) to get it indexed
sooner.

The API reference sits between markers in `website/index.html`. Regenerate
it after changing a public function or docstring:

```bash
python scripts/build_api_reference.py          # rewrite the reference
python scripts/build_api_reference.py --check  # exit 1 if it is stale
```

Open `website/index.html` directly, or serve the folder:

```bash
python -m http.server --directory website 8000
```

### Publishing to GitHub Pages

The website is published to GitHub Pages by the
[`Deploy website to GitHub Pages`](.github/workflows/pages.yml) workflow,
which runs on pushes to `main` that touch `website/` and can also be
triggered manually from the Actions tab. To enable it, set
**Settings → Pages → Build and deployment → Source** to **GitHub Actions**.
The published site is then available at
`https://charles2ke.github.io/aero/`.

## Running tests

```bash
pip install pytest
pytest
```

The library tests stub out HTTP calls, so no network access or API key is
needed to run them. The satellite tracking and MCP server tests are
skipped unless the extras are installed; from a clone, install them with:

```bash
pip install -e ".[mcp]" pytest
pytest
```

`tests/test_site_files.py` checks the sitemap, the OpenSearch description
and that the generated API reference matches the package. The website
tests use Playwright and are skipped unless it is installed:

```bash
pip install playwright
playwright install chromium
pytest tests/test_website.py
```

## License

Released under the [MIT License](LICENSE).
