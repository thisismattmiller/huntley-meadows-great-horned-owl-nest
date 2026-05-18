#!/usr/bin/env python3
"""
Fetch Great Horned Owl observations at Huntley Meadows Park hotspots
+ known personal locations, 2026-03-01 -> 2026-05-16.

Workaround for eBird API's 'rank' limitation: each historic call returns
only ONE observation per species per region per day (either the most
recent 'mrec' or the first-added 'create'). To get up to 2 obs per
location/day, we call with both rank values and de-dupe.

API key read from EBIRD env var.
Outputs:
  grhowl_complete.json
  grhowl_complete.csv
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

# The 6 hotspots + any known personal locations to include explicitly.
# Add new personal locIds here as you discover them.
LOCATIONS = [
    "L718525",     # **HUNTLEY MEADOWS PARK
    "L5640834",    # Cedar Trail Loop
    "L697871",     # Hike and Bike Trail
    "L1267694",    # Observation Tower
    "L1436944",    # Visitor Center Feeder Area
    "L2017618",    # Woodcock Meadow
    # personal locs surfaced via county scrape:
    "L59512583",
    "L60145857",
    "L52293835",
    "L65623520",
]

START_DATE = date(2026, 3, 1)
END_DATE = date(2026, 5, 16)
RANKS = ["mrec", "create"]

API_BASE = "https://api.ebird.org/v2"
REQUEST_DELAY_SEC = 0.12

API_KEY = os.environ.get("EBIRD")
if not API_KEY:
    print("ERROR: EBIRD env var not set", file=sys.stderr)
    sys.exit(1)


def api_get(path, params=None):
    url = f"{API_BASE}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"X-eBirdApiToken": API_KEY})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body.strip() else []
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []
        print(f"  HTTP {e.code} {path}: {e.reason}", file=sys.stderr)
        return []
    except Exception as e:
        print(f"  ERROR {path}: {e}", file=sys.stderr)
        return []


def daterange(start, end):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def main():
    total_days = (END_DATE - START_DATE).days + 1
    total_calls = total_days * len(LOCATIONS) * len(RANKS)
    print(f"Plan: {total_days} days x {len(LOCATIONS)} locs x "
          f"{len(RANKS)} ranks = {total_calls} requests")
    print(f"      Est. duration: ~{total_calls * REQUEST_DELAY_SEC:.0f}s\n")

    obs_by_sub = {}  # subId -> obs (auto-de-dupe across rank values)
    call_i = 0

    for loc in LOCATIONS:
        loc_subs_before = len(obs_by_sub)
        for d in daterange(START_DATE, END_DATE):
            for rank in RANKS:
                call_i += 1
                results = api_get(
                    f"/data/obs/{loc}/historic/{d.year}/{d.month}/{d.day}",
                    {"detail": "full", "includeProvisional": "true",
                     "cat": "species", "rank": rank},
                )
                for obs in results:
                    if obs.get("speciesCode") != SPECIES_CODE:
                        continue
                    sub = obs.get("subId")
                    if not sub or sub in obs_by_sub:
                        continue
                    obs["_queryLoc"] = loc
                    obs["_queryDate"] = d.isoformat()
                    obs["_queryRank"] = rank
                    obs["_checklistUrl"] = f"https://ebird.org/checklist/{sub}"
                    obs_by_sub[sub] = obs
                time.sleep(REQUEST_DELAY_SEC)
            if call_i % 50 == 0:
                print(f"  progress: {call_i}/{total_calls} calls, "
                      f"{len(obs_by_sub)} unique observations")
        gained = len(obs_by_sub) - loc_subs_before
        print(f"  {loc}: +{gained} new observations")

    all_obs = sorted(obs_by_sub.values(),
                     key=lambda o: (o.get("obsDt", ""), o.get("locId", "")))

    with open("grhowl_complete.json", "w") as f:
        json.dump(all_obs, f, indent=2)
    print(f"\nWrote {len(all_obs)} unique observations to grhowl_complete.json")

    if all_obs:
        keys = set()
        for o in all_obs:
            keys.update(o.keys())
        preferred = [
            "_queryDate", "obsDt", "locId", "locName", "howMany",
            "lat", "lng", "subId", "_checklistUrl",
            "obsValid", "obsReviewed", "userDisplayName",
            "comments", "speciesComments",
            "_queryLoc", "_queryRank",
        ]
        ordered = [k for k in preferred if k in keys] + \
                  sorted(k for k in keys if k not in preferred)
        with open("grhowl_complete.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=ordered, extrasaction="ignore")
            w.writeheader()
            for o in all_obs:
                w.writerow(o)
        print("Wrote grhowl_complete.csv")

    # Sanity report
    from collections import Counter
    by_loc = Counter((o.get("locId"), o.get("locName")) for o in all_obs)
    print("\nObservations by locId:")
    for (lid, name), n in sorted(by_loc.items(), key=lambda x: -x[1]):
        print(f"  {lid:12s}  n={n:3d}  {name}")

    by_date = Counter(o.get("_queryDate") for o in all_obs)
    multi = {d: n for d, n in by_date.items() if n > 1}
    if multi:
        print(f"\nDays with multiple observations ({len(multi)}):")
        for d, n in sorted(multi.items()):
            print(f"  {d}: {n} obs")


if __name__ == "__main__":
    main()
