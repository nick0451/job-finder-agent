"""Offline, deterministic distance checks for posting locations.

Postings only carry text like "Boulder, CO" or "Denver Metropolitan Area", so this module
resolves places to coordinates and measures straight-line distance from the user's home.
No geocoding service is called.

Data: US Census Bureau 2024 Gazetteer files (public domain) in data/geo/ -- every ZIP
(ZCTA) centroid and every US incorporated place/CDP. Download them once with
`python -m job_finder_agent.setup_geo`. Without them, distances are unknown and on-site
postings are matched by place name only.
"""
from __future__ import annotations

import re
from functools import lru_cache
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

GEO_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "geo"
ZCTA_FILE = GEO_DATA_DIR / "2024_Gaz_zcta_national.txt"
PLACES_FILE = GEO_DATA_DIR / "2024_Gaz_place_national.txt"

STATES = {
    "al": "alabama", "ak": "alaska", "az": "arizona", "ar": "arkansas", "ca": "california", "co": "colorado",
    "ct": "connecticut", "de": "delaware", "dc": "district of columbia", "fl": "florida", "ga": "georgia",
    "hi": "hawaii", "id": "idaho", "il": "illinois", "in": "indiana", "ia": "iowa", "ks": "kansas",
    "ky": "kentucky", "la": "louisiana", "me": "maine", "md": "maryland", "ma": "massachusetts",
    "mi": "michigan", "mn": "minnesota", "ms": "mississippi", "mo": "missouri", "mt": "montana",
    "ne": "nebraska", "nv": "nevada", "nh": "new hampshire", "nj": "new jersey", "nm": "new mexico",
    "ny": "new york", "nc": "north carolina", "nd": "north dakota", "oh": "ohio", "ok": "oklahoma",
    "or": "oregon", "pa": "pennsylvania", "pr": "puerto rico", "ri": "rhode island", "sc": "south carolina",
    "sd": "south dakota", "tn": "tennessee", "tx": "texas", "ut": "utah", "vt": "vermont", "va": "virginia",
    "wa": "washington", "wv": "west virginia", "wi": "wisconsin", "wy": "wyoming",
}
STATE_BY_NAME = {name: abbr for abbr, name in STATES.items()}

# Board shorthand for metro areas that don't start with a city name.
_ALIASES = {
    "nyc": "new york",
    "new york city": "new york",
    "san francisco bay": "san francisco",
    "bay": "san francisco",
    "twin cities": "minneapolis",
    "dfw": "dallas",
}


def _normalize(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9\s]", " ", (value or "").lower()).split())


def distance_miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * asin(sqrt(h))


# ---------------------------------------------------------------------------
# National lookup (Census Gazetteer)
# ---------------------------------------------------------------------------

# Census place names end with a legal descriptor ("Boulder city", "Abanda CDP"); strip it.
_PLACE_SUFFIX = re.compile(
    r"\s+(city and borough|consolidated government|metropolitan government|unified government|urban county|"
    r"city|town|township|village|borough|municipality|cdp|comunidad|zona urbana|plantation|corporation)$",
    re.IGNORECASE,
)
_METRO_WORDS = re.compile(r"^greater\s+|\s+(metropolitan area|metro area|metroplex|metro|area|region)$")


def _place_key(name: str) -> str:
    text = re.sub(r"\s*\(balance\)$", "", name.strip().lower())
    text = re.sub(r"\s*\([^)]*\)", "", text)
    return _normalize(_PLACE_SUFFIX.sub("", text))


@lru_cache(maxsize=1)
def _places():
    """(by (name, state), by name, towns for naming) -- loaded once per process."""
    by_state: dict[tuple[str, str], tuple[float, float]] = {}
    by_name: dict[str, list[tuple[str, tuple[float, float]]]] = {}
    towns: list[tuple[str, str, tuple[float, float]]] = []
    if not PLACES_FILE.exists():
        return by_state, by_name, towns
    with PLACES_FILE.open(encoding="utf-8") as handle:
        next(handle)
        for line in handle:
            parts = line.rstrip().split("\t")
            if len(parts) < 12:
                continue
            state, raw_name, lsad = parts[0].lower(), parts[3], parts[4]
            coords = (float(parts[10]), float(parts[11]))
            key = _place_key(raw_name)
            if not key or (key, state) in by_state:
                continue
            by_state[(key, state)] = coords
            by_name.setdefault(key, []).append((state, coords))
            if lsad != "57":  # skip census-designated places when naming a search location
                towns.append((_PLACE_SUFFIX.sub("", raw_name.strip()), state.upper(), coords))
    return by_state, by_name, towns


@lru_cache(maxsize=256)
def zip_coordinates(zip_code: str) -> tuple[float, float] | None:
    code = (zip_code or "").strip()
    if not re.fullmatch(r"\d{5}", code) or not ZCTA_FILE.exists():
        return None
    with ZCTA_FILE.open(encoding="utf-8") as handle:
        for line in handle:
            if line.startswith(code + "\t"):
                parts = line.rstrip().split("\t")
                return float(parts[5]), float(parts[6])
    return None


def nearest_town(coords: tuple[float, float]) -> str:
    """'City, ST' of the closest incorporated place, used as the search location for a ZIP."""
    towns = _places()[2]
    if not towns:
        return ""
    name, state, _ = min(towns, key=lambda town: distance_miles(coords, town[2]))
    return f"{name}, {state}"


def _split_location(location: str) -> list[str]:
    raw = re.sub(r"\([^)]*\)", " ", (location or "").lower())
    return [part for part in (_normalize(piece) for piece in raw.split(",")) if part]


def _state_in(parts: list[str]) -> str | None:
    for part in parts:
        if part in STATE_BY_NAME:
            return STATE_BY_NAME[part]
        first = part.split()[0]
        if first in STATES:
            return first
        for name, abbr in STATE_BY_NAME.items():
            if part.startswith(name + " "):
                return abbr
    return None


def _city_candidates(raw_city: str) -> list[str]:
    """'Greater Minneapolis-St. Paul Area' -> ['minneapolis st paul', 'minneapolis']."""
    first_segment = re.split(r"\s*[-/]\s*", raw_city.strip())[0]
    candidates = []
    for text in (raw_city, first_segment):
        city = _METRO_WORDS.sub("", _normalize(text)).strip()
        city = _METRO_WORDS.sub("", city).strip()
        city = _ALIASES.get(city, city)
        if city and city not in candidates:
            candidates.append(city)
    return candidates


@lru_cache(maxsize=4096)
def resolve_place(location: str, near: tuple[float, float] | None = None) -> tuple[str, tuple[float, float]] | None:
    """Resolve posting text like 'Irving, TX (hybrid)' or 'Greater Tulsa Area' to (label, coords).

    A name without a state that several states share ('Denver Metropolitan Area') resolves to
    the one nearest `near` (the user's home), or to nothing when `near` is not given.
    """
    raw = re.sub(r"\([^)]*\)", " ", (location or "").lower())
    pieces = [piece.strip() for piece in raw.split(",") if piece.strip()]
    if not pieces:
        return None
    by_state, by_name, _ = _places()
    state = _state_in([_normalize(piece) for piece in pieces[1:]])
    for city in _city_candidates(pieces[0]):
        if state:
            coords = by_state.get((city, state))
            if coords:
                return f"{city.title()}, {state.upper()}", coords
            continue
        matches = by_name.get(city, [])
        if len(matches) == 1 or (matches and near):
            found_state, coords = min(matches, key=lambda match: distance_miles(near, match[1])) if near else matches[0]
            return f"{city.title()}, {found_state.upper()}", coords
    return None


def mentions_us_state(location: str) -> bool:
    return _state_in(_split_location(location)[1:]) is not None


def posting_state(location: str) -> str | None:
    """Two-letter state named in a posting location, if any."""
    return _state_in(_split_location(location)[1:])


@lru_cache(maxsize=512)
def closest_point_in_state(state: str, coords: tuple[float, float]) -> float | None:
    """Miles from coords to the nearest known place in a state (a floor on any town's distance there)."""
    by_state = _places()[0]
    distances = [distance_miles(coords, point) for (name, st), point in by_state.items() if st == state]
    return min(distances) if distances else None


GAZETTEER_URL = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/{name}.zip"


def download_gazetteer() -> None:
    """Fetch the two Census Gazetteer files (~2.2 MB zipped, public domain) into data/geo/."""
    import io
    import urllib.request
    import zipfile

    GEO_DATA_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("2024_Gaz_zcta_national", "2024_Gaz_place_national"):
        target = GEO_DATA_DIR / f"{name}.txt"
        if target.exists():
            print(f"already present: {target.name}")
            continue
        url = GAZETTEER_URL.format(name=name)
        print(f"downloading {url}")
        with urllib.request.urlopen(url, timeout=60) as response:
            archive = zipfile.ZipFile(io.BytesIO(response.read()))
        member = f"{name}.txt"
        if member not in archive.namelist():
            raise RuntimeError(f"{url} did not contain {member}")
        target.write_bytes(archive.read(member))
        print(f"saved {target}")
    _places.cache_clear()
    zip_coordinates.cache_clear()
    resolve_place.cache_clear()

