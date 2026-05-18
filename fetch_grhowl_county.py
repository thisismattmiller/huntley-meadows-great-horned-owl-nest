#!/usr/bin/env python3
"""
Fetch Great Horned Owl (grhowl) observations in Fairfax County, VA
(US-VA-059) from 2026-03-01 through 2026-05-16, then filter to a
bounding box around Huntley Meadows Park hotspots.

This catches personal locations (e.g. L59512583) that the
per-hotspot scrape misses.

API key read from EBIRD env var.
Output: grhowl_county.json (filtered observations inside bbox)
        grhowl_county.csv  (flattened summary)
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
COUNTY_CODE = "US-VA-059"
START_DATE = date(2026, 3, 1)
END_DATE = date(2026, 5, 16)

# Hotspots of interest (used to define the bbox)
HOTSPOTS = [
    "L718525", "L5640834", "L697871",
    "L1267694", "L1436944", "L2017618",
]

# Buffer around hotspot bbox, in degrees (~0.005 ~= 500m).
# Pad generously to catch personal locations on the park edges.
BBOX_PAD = 0.01

API_BASE = "https://api.ebird.org/v2"
REQUEST_DELAY_SEC = 0.15

API_KEY = os.environ.get("EBIRD")
if not API_KEY:
    print("ERROR: EBIRD env var not set", file=sys.stderr)
    sys.exit(1)


def api_get(path: str, params: dict = None):
    url = f"{API_BASE}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"X-eBirdApiToken": API_KEY})
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")
        return json.loads(body) if body.strip() else []


def get_bbox():
    """Compute bounding box from the 6 hotspots' lat/lng via /ref/hotspot/info."""
    coords = []
    for h in HOTSPOTS:
        try:
            info = api_get(f"/ref/hotspot/info/{h}")
            coords.append((info["latitude"], info["longitude"]))
            print(f"  {h}: {info['latitude']:.5f}, {info['longitude']:.5f}  {info.get('name', '')}")
            time.sleep(REQUEST_DELAY_SEC)
        except Exception as e:
            print(f"  WARN could not get info for {h}: {e}", file=sys.stderr)
    if not coords:
        sys.exit("No hotspot coords obtained")
    lats = [c[0] for c in coords]
    lngs = [c[1] for c in coords]
    bbox = (min(lats) - BBOX_PAD, min(lngs) - BBOX_PAD,
            max(lats) + BBOX_PAD, max(lngs) + BBOX_PAD)
    print(f"  BBOX (padded {BBOX_PAD}deg): "
          f"lat {bbox[0]:.5f}..{bbox[2]:.5f}  lng {bbox[1]:.5f}..{bbox[3]:.5f}")
    return bbox


def in_bbox(obs, bbox):
    lat, lng = obs.get("lat"), obs.get("lng")
    if lat is None or lng is None:
        return False
    min_lat, min_lng, max_lat, max_lng = bbox
    return min_lat <= lat <= max_lat and min_lng <= lng <= max_lng


def daterange(start, end):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def main():
    print("Resolving hotspot coordinates...")
    bbox = get_bbox()

    print(f"\nFetching {COUNTY_CODE} historic observations "
          f"{START_DATE} -> {END_DATE}...")
    total_days = (END_DATE - START_DATE).days + 1
    all_obs = []
    seen_sub_loc = set()  # de-dupe by (subId, speciesCode) just in case

    for i, d in enumerate(daterange(START_DATE, END_DATE), 1):
        try:
            obs_list = api_get(
                f"/data/obs/{COUNTY_CODE}/historic/{d.year}/{d.month}/{d.day}",
                {"detail": "full", "includeProvisional": "true",
                 "cat": "species", "rank": "mrec"},
            )
        except Exception as e:
            print(f"  ERROR {d.isoformat()}: {e}", file=sys.stderr)
            obs_list = []

        day_hits = 0
        for obs in obs_list:
            if obs.get("speciesCode") != SPECIES_CODE:
                continue
            if not in_bbox(obs, bbox):
                continue
            key = (obs.get("subId"), obs.get("locId"))
            if key in seen_sub_loc:
                continue
            seen_sub_loc.add(key)
            obs["_queryDate"] = d.isoformat()
            obs["_checklistUrl"] = (
                f"https://ebird.org/checklist/{obs['subId']}"
                if obs.get("subId") else None
            )
            all_obs.append(obs)
            day_hits += 1

        if day_hits or i % 10 == 0:
            print(f"  {d.isoformat()} ({i}/{total_days}): "
                  f"{day_hits} grhowl in bbox (total: {len(all_obs)})")
        time.sleep(REQUEST_DELAY_SEC)

    # Write JSON
    with open("grhowl_county.json", "w") as f:
        json.dump(all_obs, f, indent=2)
    print(f"\nWrote {len(all_obs)} observations to grhowl_county.json")

    # Write CSV
    if all_obs:
        keys = set()
        for o in all_obs:
            keys.update(o.keys())
        preferred = [
            "_queryDate", "obsDt", "locId", "locName", "howMany",
            "lat", "lng", "subId", "_checklistUrl",
            "obsValid", "obsReviewed", "userDisplayName",
            "comments", "speciesComments",
        ]
        ordered = [k for k in preferred if k in keys] + \
                  sorted(k for k in keys if k not in preferred)
        with open("grhowl_county.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=ordered, extrasaction="ignore")
            w.writeheader()
            for o in all_obs:
                w.writerow(o)
        print("Wrote grhowl_county.csv")

    # Quick locId distribution
    from collections import Counter
    locs = Counter((o.get("locId"), o.get("locName")) for o in all_obs)
    print("\nObservations by locId:")
    for (lid, name), n in sorted(locs.items(), key=lambda x: -x[1]):
        marker = "*" if lid in HOTSPOTS else " "
        print(f"  {marker} {lid:12s}  n={n:3d}  {name}")
    print("  (* = one of your original 6 hotspots)")


if __name__ == "__main__":
    main()
