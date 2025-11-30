from __future__ import annotations

import logging
import os
import time
import csv
import json
from dataclasses import dataclass
from typing import Optional, Tuple, Dict, Any
import re

import requests
import pandas as pd

# Configure logging
logger = logging.getLogger(__name__)

try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except Exception:
    # dotenv is optional; fall back to environment only
    pass

HERE_API_KEY = os.getenv("HERE_API_KEY")
HERE_APP_ID = os.getenv("HERE_APP_ID")  # not strictly needed for API key auth

GEOCODE_URL = "https://geocode.search.hereapi.com/v1/geocode"
ROUTER_URL = "https://router.hereapi.com/v8/routes"
TRANSIT_URL = "https://transit.router.hereapi.com/v8/routes"

# Simple on-disk caches
CACHE_DIR = os.path.join(os.path.dirname(__file__), "cache")
GEOCODE_CACHE = os.path.join(CACHE_DIR, "geocode.json")
DURATION_CACHE = os.path.join(CACHE_DIR, "duration.json")
REPORTS_DIR = os.path.join(os.path.dirname(__file__), "reports")

os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(REPORTS_DIR, exist_ok=True)


def _load_json(path: str) -> dict:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _save_json(path: str, data: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


_GEOCODE = _load_json(GEOCODE_CACHE)
_DURATION = _load_json(DURATION_CACHE)
# Drop any stale None entries from duration cache
_DURATION = {k: v for k, v in _DURATION.items() if v is not None}

# Allow forcing fresh routing by environment flag
_REFRESH_DURATION = str(os.getenv("TRAVELTIME_REFRESH", "0")).strip().lower() in {"1", "true", "yes", "y"}


@dataclass
class LatLng:
    lat: float
    lng: float


def geocode(address: str, country_bias: Optional[str] = None) -> Optional[LatLng]:
    # Treat empty or placeholder strings as missing
    if address is None:
        return None
    if isinstance(address, float) and pd.isna(address):
        return None
    if isinstance(address, str):
        s = address.strip().lower()
        if s == "" or s in {"nan", "n/a", "na", "none", "null", "-", "—"}:
            return None
    
    # Plausibility guard: if a country bias is provided for DE, avoid wildly off results
    def _plausible_for_bias(lat: float, lng: float, bias: Optional[str]) -> bool:
        if not bias:
            return True
        b = bias.upper()
        if b in {"DE", "DEU"}:
            # Rough Western/Central Europe box to reject Thailand/US etc.
            return 45.0 <= lat <= 60.0 and -10.0 <= lng <= 30.0
        return True
    
    key = f"{address}|{country_bias or ''}"
    if key in _GEOCODE:
        try:
            lat, lng = _GEOCODE[key]
            # Validate cached entry against plausibility check
            if _plausible_for_bias(lat, lng, country_bias):
                return LatLng(float(lat), float(lng))
            # If cached entry is invalid, remove it and proceed to geocode again
            del _GEOCODE[key]
            _save_json(GEOCODE_CACHE, _GEOCODE)
        except Exception:
            pass

    def _try(q: str, use_bias: bool) -> Optional[LatLng]:
        params = {"q": q, "apiKey": HERE_API_KEY}
        if use_bias and country_bias:
            # HERE docs prefer 3-letter codes; bias is optional, so we keep it best-effort
            params["in"] = f"countryCode:{country_bias}"
        for attempt in range(3):
            resp = requests.get(GEOCODE_URL, params=params, timeout=20)
            if resp.status_code == 429:
                time.sleep(1.2 * (attempt + 1))
                continue
            if resp.status_code != 200:
                return None
            data = resp.json()
            items = data.get("items", [])
            if not items:
                return None
            pos = items[0].get("position")
            if not pos:
                return None
            lat, lng = pos.get("lat"), pos.get("lng")
            if lat is None or lng is None:
                return None
            return LatLng(float(lat), float(lng))
        return None

    # 1) Try with bias
    result = _try(address, use_bias=True)
    # 2) Without bias
    if not result:
        result = _try(address, use_bias=False)
    # 3) ASCII-normalized retry (helps with umlauts)
    if not result:
        try:
            import unicodedata

            ascii_addr = (
                unicodedata.normalize("NFKD", address).encode("ascii", "ignore").decode("ascii")
            )
            if ascii_addr and ascii_addr != address:
                result = _try(ascii_addr, use_bias=False)
        except Exception:
            pass

    if not result:
        return None

    if not _plausible_for_bias(result.lat, result.lng, country_bias):
        return None

    _GEOCODE[key] = [result.lat, result.lng]
    _save_json(GEOCODE_CACHE, _GEOCODE)
    return result


def _route_duration_minutes(origin: LatLng, dest: LatLng, mode: str, departure_time: Optional[str] = None, status: Optional[dict] = None) -> Optional[int]:
    assert mode in ("car", "publicTransport")
    
    # Handle same or very close origin/destination (within ~500m)
    # Haversine approximation: 0.005 deg ≈ 500m at mid-latitudes
    if abs(origin.lat - dest.lat) < 0.005 and abs(origin.lng - dest.lng) < 0.005:
        if status is not None:
            status[f"{mode}_same_location"] = True
        # Return 0 minutes for walking distance
        return 0
    
    cache_key = f"{origin.lat},{origin.lng}->{dest.lat},{dest.lng}:{mode}:{departure_time or 'now'}"
    if not _REFRESH_DURATION and cache_key in _DURATION and _DURATION[cache_key] is not None:
        if status is not None:
            status[f"{mode}_cache"] = True
        return _DURATION[cache_key]
    # If cached None existed, drop it to allow retry
    if cache_key in _DURATION and _DURATION[cache_key] is None:
        try:
            del _DURATION[cache_key]
        except Exception:
            pass

    # Build params and URL based on mode
    if mode == "car":
        url = ROUTER_URL
        params = {
            "transportMode": "car",
            "origin": f"{origin.lat},{origin.lng}",
            "destination": f"{dest.lat},{dest.lng}",
            "return": "summary",
            "apiKey": HERE_API_KEY,
        }
        if departure_time:
            params["departureTime"] = departure_time  # ISO-8601 expected
        # When None, omit to use default "now" behavior server-side
    else:  # public transport
        url = TRANSIT_URL
        params = {
            # Transit API does not accept transportMode=publicTransport
            "origin": f"{origin.lat},{origin.lng}",
            "destination": f"{dest.lat},{dest.lng}",
            "apiKey": HERE_API_KEY,
            # Ask for route-level travelSummary which includes duration
            "return": "travelSummary",
            # Prefer fastest option
            "routingMode": "fast",
        }
        if departure_time:
            params["departureTime"] = departure_time  # ISO-8601 expected

    # Basic retry with backoff
    for attempt in range(3):
        r = requests.get(url, params=params, timeout=25)
        if r.status_code == 429:
            time.sleep(1.5 * (attempt + 1))
            continue
        if r.status_code != 200:
            if status is not None:
                status[f"{mode}_http"] = r.status_code
                try:
                    status[f"{mode}_err"] = (r.text or "")[:200]
                except Exception:
                    pass
            return None
        body = r.json()
        routes = body.get("routes") or []
        if not routes:
            if status is not None:
                status[f"{mode}_no_routes"] = True
            return None
        route0 = routes[0] or {}
        sections = route0.get("sections") or []
        # Sum section durations; Transit API often omits explicit durations but has per-section timestamps
        total_seconds = 0
        for s in sections:
            dur: Optional[int] = None
            # Primary: derive from section departure/arrival timestamps
            try:
                dep_iso = (s.get("departure") or {}).get("time")
                arr_iso = (s.get("arrival") or {}).get("time")
                if dep_iso and arr_iso:
                    tsd = dep_iso.replace("Z", "+00:00")
                    tsa = arr_iso.replace("Z", "+00:00")
                    from datetime import datetime
                    dt_dep = datetime.fromisoformat(tsd)
                    dt_arr = datetime.fromisoformat(tsa)
                    delta = (dt_arr - dt_dep).total_seconds()
                    if delta and delta > 0:
                        dur = int(delta)
            except Exception:
                pass
            # Fallbacks
            if dur is None:
                try:
                    summary = s.get("summary") or {}
                    if summary.get("duration") is not None:
                        dur = int(summary.get("duration"))  # type: ignore[arg-type]
                except Exception:
                    pass
            if dur is None:
                try:
                    if s.get("duration") is not None:
                        dur = int(s.get("duration"))  # type: ignore[arg-type]
                except Exception:
                    pass
            if dur is not None and dur > 0:
                total_seconds += dur
        # Fallback: some Transit responses provide only route-level travelSummary
        if total_seconds == 0:
            try:
                travel_summary = route0.get("travelSummary") or {}
                ts_dur = travel_summary.get("duration")
                if ts_dur is not None:
                    total_seconds = max(0, int(ts_dur))
            except Exception:
                pass
        # Final fallback: derive from route-level departure/arrival timestamps
        if total_seconds == 0 and mode == "publicTransport":
            try:
                from datetime import datetime
                dep_iso = (route0.get("departure") or {}).get("time")
                arr_iso = (route0.get("arrival") or {}).get("time")
                if dep_iso and arr_iso:
                    def _parse_iso(ts: str) -> datetime:
                        # Normalize Zulu time to ISO-compatible offset
                        ts_norm = ts.replace("Z", "+00:00")
                        return datetime.fromisoformat(ts_norm)
                    dt_dep = _parse_iso(dep_iso)
                    dt_arr = _parse_iso(arr_iso)
                    delta = (dt_arr - dt_dep).total_seconds()
                    if delta and delta > 0:
                        total_seconds = int(delta)
            except Exception:
                pass
        if status is not None and mode == "publicTransport":
            try:
                status["publicTransport_sections_n"] = len(sections)
                status["publicTransport_has_travelSummary"] = bool((route0.get("travelSummary") or {}).get("duration"))
                # First section debug
                if sections:
                    s0 = sections[0]
                    dep0 = (s0.get("departure") or {}).get("time")
                    arr0 = (s0.get("arrival") or {}).get("time")
                    status["publicTransport_first_dep"] = bool(dep0)
                    status["publicTransport_first_arr"] = bool(arr0)
                status["publicTransport_seconds"] = total_seconds
            except Exception:
                pass
        minutes = round(total_seconds / 60) if total_seconds > 0 else None
        if status is not None:
            status[f"{mode}_seconds"] = total_seconds
        _DURATION[cache_key] = minutes
        _save_json(DURATION_CACHE, _DURATION)
        return minutes
    return None


def _is_missing_value(v) -> bool:
    if v is None:
        return True
    try:
        if isinstance(v, float) and pd.isna(v):
            return True
    except Exception:
        pass
    if isinstance(v, str):
        s = v.strip().lower()
        if s == "" or s in {"nan", "n/a", "na", "none", "null", "-", "—"}:
            return True
    return False


def _first_nonempty(*vals: Optional[str]) -> Optional[str]:
    for v in vals:
        if not _is_missing_value(v):
            return str(v).strip()
    return None


def _normalize_location_text(text: str) -> str:
    """Normalize common location strings like 'Köln, NW, DE' to 'Köln, Germany'.
    Also map common 2-letter country codes to country names.
    """
    if not isinstance(text, str):
        return text
    parts = [p.strip() for p in text.split(",") if str(p).strip()]
    if not parts:
        return text
    city = parts[0]
    state_or_region = parts[1] if len(parts) > 1 else None
    country = parts[-1] if len(parts) > 1 else None

    # Map country codes to names
    country_map = {
        "DE": "Germany",
        "NL": "Netherlands",
        "BE": "Belgium",
        "FR": "France",
        "LU": "Luxembourg",
        "AT": "Austria",
        "CH": "Switzerland",
        "PL": "Poland",
        "CZ": "Czechia",
        "DK": "Denmark",
    }

    if country and country.upper() in country_map:
        country = country_map[country.upper()]

    # Drop ambiguous short state codes like 'NW'
    if state_or_region and len(state_or_region) <= 3 and state_or_region.isupper():
        state_or_region = None

    normalized = ", ".join([p for p in [city, state_or_region, country] if p])
    return normalized if normalized else text


def _extract_company_address(row: pd.Series) -> Optional[str]:
    """Return a single-line company (HQ) address if present.

    Keeps legacy behaviour of preferring the first token in a multi-line / delimited
    string. Returns None if not usable.
    """
    raw_addr = row.get("company_addresses")
    if _is_missing_value(raw_addr):
        return None
    if isinstance(raw_addr, str):
        candidates = [p.strip() for p in re.split(r"[\n\r;]|\\n|\\r", raw_addr) if p and p.strip()]
        for c in candidates:
            if not _is_missing_value(c):
                return c
        return None
    try:
        s = str(raw_addr).strip()
        return s if s else None
    except Exception:
        return None


def _compose_job_location_address(row: pd.Series) -> Optional[str]:
    """Derive the specific job location (preferring explicit job location columns).

    This intentionally ignores the headquarters/company address so that we can
    compute travel time to the actual job posting location first. Falls back to
    decomposed city/state/country fields.
    """
    for candidate_col in ("location", "location_display", "job_location", "city_state_country"):
        val = row.get(candidate_col)
        if isinstance(val, str) and not _is_missing_value(val):
            return _normalize_location_text(val.strip())
    # Decomposed fields
    parts: list[str] = []
    for col in ("city", "state", "country"):
        v = row.get(col)
        if isinstance(v, str) and not _is_missing_value(v):
            parts.append(v.strip())
    if parts:
        return _normalize_location_text(", ".join(parts))
    return None


def annotate_travel_times(
    df: pd.DataFrame,
    home_address: str,
    country_bias: Optional[str] = None,
    departure_time: Optional[str] = None,
    max_drive_min: Optional[int] = None,
    max_transit_min: Optional[int] = None,
    verbose: bool = True,
) -> pd.DataFrame:
    if not HERE_API_KEY:
        raise RuntimeError("HERE_API_KEY not set. Put it in .env or environment.")

    home = geocode(home_address, country_bias=country_bias)
    if not home:
        raise RuntimeError(f"Failed to geocode home address: {home_address}")

    # Travel time lists (single set; HQ only used as fallback)
    drive_minutes: list[Optional[int]] = []
    transit_minutes: list[Optional[int]] = []
    details: list[str] = []
    job_addresses: list[Optional[str]] = []
    hq_addresses: list[Optional[str]] = []
    used_hq_fallback: list[bool] = []
    address_used: list[Optional[str]] = []  # the address actually routed

    # Optional: country bias default from home country code
    if not country_bias and isinstance(df.get("country"), pd.Series):
        # Try infer from first non-empty country entry
        country_series = df.get("country")
        if isinstance(country_series, pd.Series):
            for v in country_series.dropna().tolist():
                if isinstance(v, str) and len(v) in (2, 3):
                    country_bias = v
                    break

    log_lines = []
    for idx, (_, row) in enumerate(df.iterrows(), 1):
        # Separate addresses (job location vs HQ)
        job_addr = _compose_job_location_address(row)
        company_addr = _extract_company_address(row)
        job_addresses.append(job_addr)
        hq_addresses.append(company_addr)
        status = {}
        status["row_index"] = idx
        status["title"] = str(row.get("title", ""))[:120]
        status["raw_location"] = str(row.get("location", ""))
        # First attempt: job location
        dest_used = None
        fallback = False
        if job_addr:
            dest_used = geocode(job_addr, country_bias=country_bias)
        # Fallback to HQ if job location unavailable or failed
        if not dest_used and company_addr:
            dest_used = geocode(company_addr, country_bias=country_bias)
            if dest_used:
                fallback = True

        status["dest_address"] = (company_addr if fallback else job_addr) or ""
        address_used.append(status["dest_address"] or None)
        used_hq_fallback.append(fallback)

        if not dest_used:
            drive_minutes.append(None)
            transit_minutes.append(None)
            details.append("No destination geocoded (job nor HQ fallback)")
            status["result"] = "geocode_failed"
            log_lines.append(status)
            if verbose and idx % 20 == 0:
                print(f"HERE commute: processed {idx}/{len(df)} rows...")
            continue

        dmin = _route_duration_minutes(home, dest_used, mode="car", departure_time=departure_time, status=status)
        tmin = _route_duration_minutes(home, dest_used, mode="publicTransport", departure_time=departure_time, status=status)
        drive_minutes.append(dmin)
        transit_minutes.append(tmin)

        det = []
        if dmin is not None:
            det.append(f"car: {dmin} min")
        else:
            err = status.get("car_http") if isinstance(status, dict) else None
            det.append("car: n/a" + (f" (http {err})" if err else ""))
        if tmin is not None:
            det.append(f"transit: {tmin} min")
        else:
            err = status.get("publicTransport_http") if isinstance(status, dict) else None
            det.append("transit: n/a" + (f" (http {err})" if err else ""))
        if fallback:
            det.append("(HQ fallback)")
        details.append("; ".join(det))

        status["result"] = "ok"
        status["car_min"] = dmin
        status["transit_min"] = tmin
        status["fallback_hq"] = fallback
        if dest_used:
            status["dest_latlng"] = f"{dest_used.lat},{dest_used.lng}"
        log_lines.append(status)

        # Be polite to API
        time.sleep(0.05)

    df = df.copy()
    # Columns: job location (preferred), single travel time set, and fallback indicator
    df["drive_minutes"] = drive_minutes
    df["transit_minutes"] = transit_minutes
    df["commute_details"] = details
    df["job_address"] = job_addresses
    df["hq_address"] = hq_addresses
    df["used_hq_fallback"] = used_hq_fallback
    df["address_used"] = address_used
    df["home_address"] = home_address

    if max_drive_min is not None:
        df["acceptable_by_drive"] = df["drive_minutes"].apply(lambda x: x is not None and x <= max_drive_min)
    if max_transit_min is not None:
        df["acceptable_by_transit"] = df["transit_minutes"].apply(lambda x: x is not None and x <= max_transit_min)
    # (Debug log writing removed per request to eliminate debug files.)

    return df


def run(
    input_csv: str,
    output_csv: str,
    home_address: str,
    country_bias: Optional[str] = "DE",
    departure_time: Optional[str] = None,
    max_drive_min: Optional[int] = None,
    max_transit_min: Optional[int] = None,
):
    df = pd.read_csv(input_csv)
    df2 = annotate_travel_times(
        df,
        home_address=home_address,
        country_bias=country_bias,
        departure_time=departure_time,
        max_drive_min=max_drive_min,
        max_transit_min=max_transit_min,
    )
    df2.to_csv(output_csv, index=False, quoting=csv.QUOTE_NONNUMERIC, escapechar="\\")
    return output_csv


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Annotate jobs CSV with HERE travel times")
    parser.add_argument("--input", required=True, help="Path to input jobs CSV")
    parser.add_argument("--output", required=True, help="Path to output CSV")
    parser.add_argument("--home", required=True, help="Home address, free-form")
    parser.add_argument("--country", default="DE", help="Country bias (ISO2/3, optional)")
    parser.add_argument("--depart", default=None, help="Departure time ISO-8601 or 'now'")
    parser.add_argument("--max-drive", type=int, default=None, help="Max acceptable driving minutes")
    parser.add_argument("--max-transit", type=int, default=None, help="Max acceptable public transit minutes")

    args = parser.parse_args()

    output = run(
        input_csv=args.input,
        output_csv=args.output,
        home_address=args.home,
        country_bias=args.country,
        departure_time=None if args.depart in (None, "now", "") else args.depart,
        max_drive_min=args.__dict__.get("max_drive"),
        max_transit_min=args.__dict__.get("max_transit"),
    )
    print(f"Wrote: {output}")
