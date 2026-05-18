#!/usr/bin/env python3
"""
Enrich grhowl_har.json with:
  - Comments / notes (from ebird API /product/checklist/view/{subId})
  - Breeding codes (obsAux)
  - Checklist-level metadata (effort, duration, protocol, observers)
  - Media (photos/audio) via Macaulay Library search API

Cached by subId in enriched_cache.json so re-runs are cheap.

Outputs:
  grhowl_enriched.json
  grhowl_enriched.csv
"""

import csv
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

DIR = Path("/Users/m/git/owlet-huntley-medows")
SPECIES_CODE = "grhowl"
INPUT_JSON = DIR / "grhowl_har.json"
CACHE_PATH = DIR / "enriched_cache.json"
OUT_JSON = DIR / "grhowl_enriched.json"
OUT_CSV = DIR / "grhowl_enriched.csv"

EBIRD_API = "https://api.ebird.org/v2"
ML_SEARCH = "https://search.macaulaylibrary.org/api/v2/search"
REQUEST_DELAY = 0.12

API_KEY = os.environ.get("EBIRD")
if not API_KEY:
    sys.exit("ERROR: EBIRD env var not set")


def http_get_json(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8")
            return json.loads(body) if body.strip() else None
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        print(f"  HTTP {e.code}: {url[:120]}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"  ERROR: {e} {url[:120]}", file=sys.stderr)
        return None


def fetch_checklist(sub_id):
    url = f"{EBIRD_API}/product/checklist/view/{sub_id}"
    return http_get_json(url, headers={"X-eBirdApiToken": API_KEY})


def fetch_media(sub_id):
    """Query Macaulay Library for media attached to this checklist."""
    qs = urllib.parse.urlencode({
        "subId": sub_id,
        "count": 50,
        "sort": "rating_rank_desc",
    })
    url = f"{ML_SEARCH}?{qs}"
    return http_get_json(url, headers={"User-Agent": "Mozilla/5.0"})


def extract_grhowl(checklist):
    """From a checklist response, pull the grhowl observation + checklist meta."""
    if not checklist:
        return None, None
    obs_list = checklist.get("obs", []) or []
    grhowl_obs = next(
        (o for o in obs_list if o.get("speciesCode") == SPECIES_CODE), None
    )
    meta = {
        "checklistObsDt": checklist.get("obsDt"),
        "creationDt": checklist.get("creationDt"),
        "lastEditedDt": checklist.get("lastEditedDt"),
        "durationHrs": checklist.get("durationHrs"),
        "effortDistanceKm": checklist.get("effortDistanceKm"),
        "effortDistanceEnteredUnit": checklist.get("effortDistanceEnteredUnit"),
        "numObservers": checklist.get("numObservers"),
        "protocolId": checklist.get("protocolId"),
        "submissionMethodCode": checklist.get("submissionMethodCode"),
        "allObsReported": checklist.get("allObsReported"),
    }
    return grhowl_obs, meta


def extract_media_assets(ml_response):
    """From a Macaulay search response, return [{assetId, type, url, ...}]."""
    if not ml_response:
        return []
    # Macaulay v2 response: {"results": {"content": [ {...assets...} ]}}
    results = ml_response.get("results") or {}
    content = results.get("content") or []
    if not content and isinstance(ml_response.get("content"), list):
        content = ml_response["content"]
    assets = []
    for a in content:
        asset_id = a.get("assetId") or a.get("catalogId") or a.get("id")
        if not asset_id:
            continue
        # Filter to only assets attached to grhowl observation, if speciesCode present
        sp = a.get("speciesCode") or (a.get("species") or {}).get("speciesCode")
        if sp and sp != SPECIES_CODE:
            continue
        kind = (a.get("mediaType") or a.get("assetFormatCode")
                or a.get("category") or "").lower()
        if "audio" in kind:
            asset_url = f"https://cdn.download.ams.birds.cornell.edu/api/v1/asset/{asset_id}/audio"
        else:
            asset_url = f"https://cdn.download.ams.birds.cornell.edu/api/v1/asset/{asset_id}/large"
        assets.append({
            "assetId": asset_id,
            "mediaType": kind or "photo",
            "url": asset_url,
            "thumbnailUrl": f"https://cdn.download.ams.birds.cornell.edu/api/v1/asset/{asset_id}/900",
            "macaulayUrl": f"https://macaulaylibrary.org/asset/{asset_id}",
            "rating": a.get("rating"),
            "behaviors": a.get("behaviors"),
            "ageSex": a.get("ageSex"),
            "comments": a.get("userComments") or a.get("comments"),
        })
    return assets


def load_cache():
    if CACHE_PATH.exists():
        return json.loads(CACHE_PATH.read_text())
    return {}


def save_cache(cache):
    CACHE_PATH.write_text(json.dumps(cache, indent=2))


def main():
    observations = json.loads(INPUT_JSON.read_text())
    print(f"Loaded {len(observations)} observations from {INPUT_JSON.name}")

    cache = load_cache()
    cached_count = sum(1 for o in observations if o["subId"] in cache)
    print(f"Cache: {len(cache)} entries ({cached_count} cover current input)")

    unique_subs = sorted({o["subId"] for o in observations})
    to_fetch = [s for s in unique_subs if s not in cache]
    print(f"Need to fetch: {len(to_fetch)} new checklists")

    media_fetches = 0
    save_every = 25

    for i, sub_id in enumerate(to_fetch, 1):
        checklist = fetch_checklist(sub_id)
        time.sleep(REQUEST_DELAY)
        grhowl_obs, meta = extract_grhowl(checklist)
        entry = {
            "checklistMeta": meta,
            "grhowlObs": None,
            "media": [],
        }
        if grhowl_obs:
            entry["grhowlObs"] = {
                "howManyStr": grhowl_obs.get("howManyStr"),
                "howManyAtleast": grhowl_obs.get("howManyAtleast"),
                "howManyAtmost": grhowl_obs.get("howManyAtmost"),
                "comments": grhowl_obs.get("comments"),
                "hasComments": grhowl_obs.get("hasComments"),
                "hasRichMedia": grhowl_obs.get("hasRichMedia"),
                "present": grhowl_obs.get("present"),
                "obsAux": grhowl_obs.get("obsAux"),
                "breedingCode": next(
                    (a.get("auxCode") for a in (grhowl_obs.get("obsAux") or [])
                     if a.get("fieldName") == "breeding_code"),
                    None,
                ),
            }
            if grhowl_obs.get("hasRichMedia"):
                ml = fetch_media(sub_id)
                time.sleep(REQUEST_DELAY)
                entry["media"] = extract_media_assets(ml)
                media_fetches += 1

        cache[sub_id] = entry

        if i % 25 == 0:
            print(f"  {i}/{len(to_fetch)} fetched ({media_fetches} with media); "
                  f"saving cache...")
            save_cache(cache)

    save_cache(cache)
    print(f"Done fetching. {media_fetches} checklists had media.")

    # Merge cache into observations
    enriched = []
    for o in observations:
        c = cache.get(o["subId"], {})
        merged = dict(o)
        gr = c.get("grhowlObs") or {}
        meta = c.get("checklistMeta") or {}
        media = c.get("media") or []
        merged["comments"] = gr.get("comments")
        merged["hasComments"] = gr.get("hasComments")
        merged["hasRichMedia"] = gr.get("hasRichMedia")
        merged["breedingCode"] = gr.get("breedingCode")
        merged["howManyStr"] = gr.get("howManyStr") or merged.get("howMany")
        merged["obsAux"] = gr.get("obsAux")
        merged["durationHrs"] = meta.get("durationHrs")
        merged["effortDistanceKm"] = meta.get("effortDistanceKm")
        merged["numObservers"] = meta.get("numObservers")
        merged["protocolId"] = meta.get("protocolId")
        merged["creationDt"] = meta.get("creationDt")
        merged["mediaCount"] = len(media)
        merged["mediaUrls"] = [m["url"] for m in media]
        merged["mediaThumbnails"] = [m["thumbnailUrl"] for m in media]
        merged["mediaAssetIds"] = [m["assetId"] for m in media]
        merged["media"] = media
        enriched.append(merged)

    enriched.sort(key=lambda o: (o.get("obsDt") or "", o.get("locId") or ""))
    OUT_JSON.write_text(json.dumps(enriched, indent=2))
    print(f"Wrote {len(enriched)} enriched observations to {OUT_JSON.name}")

    # CSV (flat fields only; media collapsed to count + pipe-joined URLs)
    fieldnames = [
        "obsDt", "creationDt", "locId", "locName", "lat", "lng", "isHotspot",
        "howManyStr", "howMany", "breedingCode",
        "userDisplayName", "numObservers", "durationHrs",
        "effortDistanceKm", "protocolId",
        "hasComments", "comments",
        "hasRichMedia", "mediaCount",
        "subId", "checklistUrl",
        "mediaUrlsJoined", "mediaThumbnailsJoined", "mediaAssetIdsJoined",
    ]
    with OUT_CSV.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for o in enriched:
            row = dict(o)
            row["mediaUrlsJoined"] = " | ".join(o.get("mediaUrls") or [])
            row["mediaThumbnailsJoined"] = " | ".join(o.get("mediaThumbnails") or [])
            row["mediaAssetIdsJoined"] = " | ".join(str(x) for x in (o.get("mediaAssetIds") or []))
            w.writerow(row)
    print(f"Wrote {OUT_CSV.name}")

    # Summary
    n_comments = sum(1 for o in enriched if o.get("comments"))
    n_media = sum(1 for o in enriched if o.get("mediaCount"))
    n_breeding = sum(1 for o in enriched if o.get("breedingCode"))
    total_assets = sum(o.get("mediaCount", 0) for o in enriched)
    print(f"\nSummary:")
    print(f"  Observations with comments:      {n_comments}/{len(enriched)}")
    print(f"  Observations with media:         {n_media}/{len(enriched)}")
    print(f"  Total media assets:              {total_assets}")
    print(f"  Observations with breeding code: {n_breeding}/{len(enriched)}")


if __name__ == "__main__":
    main()
