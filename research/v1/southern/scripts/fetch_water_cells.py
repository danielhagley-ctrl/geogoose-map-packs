#!/usr/bin/env python3
"""Build the first GeoGoose watercourses pack from GA layer 3 (requires Shapely)."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import struct
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from shapely.geometry import LineString, box

QUERY = "https://services.ga.gov.au/gis/rest/services/Surface_Hydrology/MapServer/3/query"
WHERE = "featuretype IN ('Watercourse','Watercourse Line')"
PAGE_SIZE = 130
WEST, SOUTH, EAST, NORTH = 121, -33, 123, -32
SCALE = 1_000_000


def request(parameters):
    url = QUERY + "?" + urlencode({"f": "json", **parameters})
    for attempt in range(3):
        try:
            with urlopen(url, timeout=40) as response:
                data = json.load(response)
            if "error" in data:
                raise RuntimeError(data["error"])
            return data
        except (OSError, ValueError) as error:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)
    raise RuntimeError("Unreachable request")


def line_parts(geometry):
    if geometry.is_empty:
        return
    if geometry.geom_type == "LineString":
        yield geometry.coords
    elif geometry.geom_type in ("GeometryCollection", "MultiLineString"):
        for part in geometry.geoms:
            yield from line_parts(part)


def coordinates(points):
    result = []
    for lon, lat, *_ in points:
        value = (round(lon * SCALE), round(lat * SCALE))
        if not result or value != result[-1]:
            result.append(value)
    return result


def put_delta(payload, delta):
    value = (delta << 1) ^ (delta >> 31)
    while value >= 128:
        payload.append((value & 127) | 128)
        value >>= 7
    payload.append(value)


def build_cell(cell):
    lon, lat = cell
    bounds = box(lon, lat, lon + 1, lat + 1)
    query = {
        "where": WHERE, "geometry": f"{lon},{lat},{lon+1},{lat+1}",
        "geometryType": "esriGeometryEnvelope", "inSR": "4326", "outSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
    }
    ids = sorted(set(request({**query, "returnIdsOnly": "true"}).get("objectIds") or []))
    expected = set(ids)
    records, seen = [], set()
    for offset in range(0, len(ids), PAGE_SIZE):
        page = request({
            "where": WHERE, "outSR": "4326", "outFields": "objectid,hierarchy,name",
            "returnGeometry": "true", "geometryPrecision": "6",
            "objectIds": ",".join(map(str, ids[offset:offset + PAGE_SIZE])),
        })
        for feature in page["features"]:
            fields = feature["attributes"]
            if fields["objectid"] in seen:
                raise RuntimeError(f"Duplicate source record for {cell}")
            seen.add(fields["objectid"])
            major = fields.get("hierarchy") == "Major" or bool((fields.get("name") or "").strip())
            for path in (feature.get("geometry") or {}).get("paths", []):
                if len(path) < 2:
                    continue
                clipped = LineString(path).intersection(bounds).simplify(0.00006)
                for part in line_parts(clipped):
                    points = coordinates(part)
                    if len(points) >= 2:
                        records.append((major, points))
    if seen != expected:
        raise RuntimeError(f"Incomplete source response for {cell}: {len(seen)} of {len(expected)}")
    payload = bytearray(struct.pack(">II", 0x47475731, len(records)))
    for major, points in records:
        payload += struct.pack(">BI", major, len(points))
        previous_x, previous_y = points[0]
        payload += struct.pack(">ii", previous_x, previous_y)
        for x, y in points[1:]:
            put_delta(payload, x - previous_x)
            put_delta(payload, y - previous_y)
            previous_x, previous_y = x, y
    return cell, gzip.compress(payload, compresslevel=9, mtime=0), len(records), sum(x[0] for x in records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cells = [(lon, lat) for lon in range(WEST, EAST) for lat in range(SOUTH, NORTH)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (lon, lat), payload, count, major in pool.map(build_cell, cells):
            (args.output / f"{lon}_{lat}.bin.gz").write_bytes(payload)
            print(f"{lon},{lat}: {count} lines, {major} major or named, {len(payload)} bytes", flush=True)


if __name__ == "__main__":
    main()
