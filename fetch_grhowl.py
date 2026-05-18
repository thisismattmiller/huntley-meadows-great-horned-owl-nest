#!/usr/bin/env python3
"""
Fetch Great Horned Owl (grhowl) observations at 6 hotspots
from 2026-03-01 through 2026-05-16, using the eBird API's
'Historic observations on a date' endpoint.

API key is read from the EBIRD environment variable.
Output: grhowl_observations.json (raw filtered observations)
        grhowl_observations.csv  (flattened summary)
"""

import csv
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta

SPECIES_CODE = "grhowl"
HOTSPOTS = [
    "L718525",
    "L5640834",
    "L697871",
    "L1267694",
    "L1436944",
    "L2017618",
]
START_DATE = date(2026, 3, 1)
END_DATE = date(2026, 5, 16)

API_BASE = "https://api.ebird.org/v2/data/obs"
REQUEST_DELAY_SEC = 0.15  # be polite to the API

API_KEY = os.environ.get("EBIRD")
if not API_KEY:
    print("ERROR: EBIRD env var not set", file=sys.stderr)
    sys.exit(1)


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def fetch_day(hotspot: str, d: date):
    """Fetch all observations at hotspot on date d, return list (may be empty)."""
    url = (
        f"{API_BASE}/{hotspot}/historic/{d.year}/{d.month}/{d.day}"
        f"?{urllib.parse.urlencode({'detail': 'full', 'includeProvisional': 'true', 'cat': 'species'})}"
    )
    req = urllib.request.Request(url, headers={"X-eBirdApiToken": API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
            if not body.strip():
                return []
            return json.loads(body)
    except urllib.error.HTTPError as e:
        print(f"  HTTP {e.code} for {hotspot} {d.isoformat()}: {e.reason}", file=sys.stderr)
        return []
    except Exception as e:
        print(f"  ERROR {hotspot} {d.isoformat()}: {e}", file=sys.stderr)
        return []


def main():
    all_obs = []
    total_days = (END_DATE - START_DATE).days + 1
    total_requests = total_days * len(HOTSPOTS)
    print(f"Fetching {total_requests} day/hotspot combos "
          f"({total_days} days x {len(HOTSPOTS)} hotspots)...")

    req_count = 0
    for hotspot in HOTSPOTS:
        hotspot_hits = 0
        for d in daterange(START_DATE, END_DATE):
            req_count += 1
            obs_list = fetch_day(hotspot, d)
            for obs in obs_list:
                if obs.get("speciesCode") == SPECIES_CODE:
                    obs["_queryHotspot"] = hotspot
                    obs["_queryDate"] = d.isoformat()
                    obs["_checklistUrl"] = (
                        f"https://ebird.org/checklist/{obs['subId']}"
                        if obs.get("subId") else None
                    )
                    all_obs.append(obs)
                    hotspot_hits += 1
            if req_count % 25 == 0:
                print(f"  progress: {req_count}/{total_requests} requests, "
                      f"{len(all_obs)} grhowl hits so far")
            time.sleep(REQUEST_DELAY_SEC)
        print(f"  {hotspot}: {hotspot_hits} grhowl observations")

    # Write JSON
    json_path = "grhowl_observations.json"
    with open(json_path, "w") as f:
        json.dump(all_obs, f, indent=2)
    print(f"\nWrote {len(all_obs)} observations to {json_path}")

    # Write CSV summary
    csv_path = "grhowl_observations.csv"
    if all_obs:
        # Union of keys for stable header
        keys = set()
        for o in all_obs:
            keys.update(o.keys())
        # Put the useful columns first
        preferred = [
            "_queryHotspot", "_queryDate", "obsDt", "locId", "locName",
            "howMany", "lat", "lng", "subId", "_checklistUrl",
            "obsValid", "obsReviewed", "userDisplayName", "comments",
            "speciesComments",
        ]
        ordered = [k for k in preferred if k in keys] + sorted(k for k in keys if k not in preferred)
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=ordered, extrasaction="ignore")
            w.writeheader()
            for o in all_obs:
                w.writerow(o)
        print(f"Wrote CSV summary to {csv_path}")
    else:
        print("No observations matched; CSV not written.")


if __name__ == "__main__":
    main()
