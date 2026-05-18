#!/usr/bin/env python3
"""
Pipeline:
  1. Load grhowl_selected_2026-05-18.json -> list of asset IDs
  2. Cross-reference grhowl_full.json -> per-asset metadata (date, observer, etc)
  3. Download 640px source image for each asset to img/<assetId>.jpg (cached)
  4. Downscale + crop each to 150x100 (3:2)
  5. Pack into a single contact_sheet.jpg (10 cols x 16 rows for 158 imgs)
  6. Write contact_sheet.json with per-cell metadata + sprite coordinates

Run:  python3 build_contact_sheet.py
"""

import io
import json
import sys
import time
import urllib.request
from pathlib import Path
from PIL import Image

DIR = Path(__file__).parent
SELECTED_PATH = DIR / "grhowl_selected_2026-05-18.json"
FULL_PATH = DIR / "grhowl_full.json"
IMG_DIR = DIR / "img"
SHEET_PATH = DIR / "contact_sheet.jpg"
MANIFEST_PATH = DIR / "contact_sheet.json"

CELL_W, CELL_H = 150, 100  # 3:2
COLS = 10
JPEG_QUALITY = 80
REQUEST_DELAY = 0.4  # be polite

USER_AGENT = "Mozilla/5.0"


def load_metadata():
    sel = json.loads(SELECTED_PATH.read_text())
    ids = sel.get("selected", sel)

    asset_to_obs = {}
    full = json.loads(FULL_PATH.read_text())
    for o in full:
        for m in o.get("media") or []:
            if m["assetId"] in ids and m["assetId"] not in asset_to_obs:
                asset_to_obs[m["assetId"]] = (o, m)

    records = []
    for aid in ids:
        if aid not in asset_to_obs:
            print(f"  WARN: assetId {aid} not in grhowl_full.json", file=sys.stderr)
            continue
        o, m = asset_to_obs[aid]
        records.append({
            "assetId": aid,
            "obsDt": o.get("obsDt"),
            "observer": o.get("userDisplayName") or "?",
            "userId": m.get("userId"),
            "locName": o.get("locName"),
            "locId": o.get("locId"),
            "subId": o.get("subId"),
            "comments": o.get("comments"),
            "breedingCode": o.get("breedingCode"),
            "howMany": o.get("howManyStr") or o.get("howMany"),
            "format": m.get("format"),
            "fileName": m.get("fileName"),
            "ratingAverage": m.get("ratingAverage"),
            "thumbUrl": m.get("thumbnail"),
            "fullUrl": m.get("url"),
            "checklistUrl": f"https://ebird.org/checklist/{o.get('subId')}",
            "macaulayPage": m.get("macaulayPage"),
        })
    # Sort chronologically so contact-sheet reads left-to-right top-to-bottom in time order
    records.sort(key=lambda r: (r.get("obsDt") or "", r["assetId"]))
    return records


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        dest.write_bytes(r.read())


def ensure_image(rec):
    aid = rec["assetId"]
    path = IMG_DIR / f"{aid}.jpg"
    if path.exists() and path.stat().st_size > 1024:
        return path
    print(f"  downloading {aid}")
    download(rec["thumbUrl"], path)
    time.sleep(REQUEST_DELAY)
    return path


def crop_3_2(img, target_w, target_h):
    """Crop center to target aspect, then resize."""
    src_w, src_h = img.size
    src_ratio = src_w / src_h
    target_ratio = target_w / target_h
    if src_ratio > target_ratio:
        # too wide -> crop sides
        new_w = int(src_h * target_ratio)
        left = (src_w - new_w) // 2
        box = (left, 0, left + new_w, src_h)
    else:
        # too tall -> crop top/bottom
        new_h = int(src_w / target_ratio)
        top = (src_h - new_h) // 2
        box = (0, top, src_w, top + new_h)
    img = img.crop(box)
    return img.resize((target_w, target_h), Image.LANCZOS)


def main():
    IMG_DIR.mkdir(exist_ok=True)
    records = load_metadata()
    print(f"{len(records)} assets to process")

    # 1. Ensure all sources are downloaded
    for i, rec in enumerate(records, 1):
        try:
            ensure_image(rec)
        except Exception as e:
            print(f"  ERROR fetching {rec['assetId']}: {e}", file=sys.stderr)
        if i % 25 == 0:
            print(f"  downloaded/cached {i}/{len(records)}")

    # 2. Build the contact sheet
    n = len(records)
    rows = (n + COLS - 1) // COLS
    sheet_w = COLS * CELL_W
    sheet_h = rows * CELL_H
    print(f"Sheet: {COLS} cols x {rows} rows = {sheet_w}x{sheet_h}")
    sheet = Image.new("RGB", (sheet_w, sheet_h), color=(20, 20, 20))

    cells = []
    for idx, rec in enumerate(records):
        col = idx % COLS
        row = idx // COLS
        x = col * CELL_W
        y = row * CELL_H
        src_path = IMG_DIR / f"{rec['assetId']}.jpg"
        try:
            im = Image.open(src_path).convert("RGB")
            cell = crop_3_2(im, CELL_W, CELL_H)
            sheet.paste(cell, (x, y))
        except Exception as e:
            print(f"  ERROR processing {rec['assetId']}: {e}", file=sys.stderr)
        cells.append({
            **rec,
            "index": idx,
            "col": col,
            "row": row,
            "x": x,
            "y": y,
        })

    sheet.save(SHEET_PATH, "JPEG", quality=JPEG_QUALITY, optimize=True)
    print(f"Wrote {SHEET_PATH}  ({SHEET_PATH.stat().st_size//1024} KB)")

    # 3. Manifest
    manifest = {
        "sheet": str(SHEET_PATH.name),
        "cellWidth": CELL_W,
        "cellHeight": CELL_H,
        "cols": COLS,
        "rows": rows,
        "count": n,
        "cells": cells,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2))
    print(f"Wrote {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
