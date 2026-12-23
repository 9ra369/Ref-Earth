"""
OpenStreetMap から、対象の周りの建物・道路・水域・公園を GeoJSON にして保存する（RefEarth の地図用）

    python tools/osm_fetch.py --lat 48.85826 --lon 2.29450 --radius 1500 --out refs/eiffel/gis.geojson

  - Overpass API を使う（トークン不要）。標準ライブラリだけで動く
  - 半径を大きくすると重くなる。ビューアで快適なのは要素数が数万程度まで
  - 地図データのライセンスは ODbL。表示するときは「© OpenStreetMap contributors」
"""
import argparse
import json
import urllib.parse
import urllib.request

ENDPOINT = "https://overpass-api.de/api/interpreter"
KEEP = ("building", "building:part", "highway", "railway", "natural", "waterway", "water", "leisure", "landuse", "name", "height")
AREA = {"building", "building:part", "natural", "water", "leisure", "landuse"}


def query(lat, lon, r):
    a = f"(around:{r:.0f},{lat:.6f},{lon:.6f})"
    return f"""[out:json][timeout:120];
(
  way["building"]{a};
  way["highway"]{a};
  way["railway"="rail"]{a};
  way["natural"="water"]{a};
  way["waterway"]{a};
  way["leisure"~"park|garden"]{a};
  way["landuse"="grass"]{a};
);
out geom;"""


def to_geojson(data):
    feats = []
    for el in data.get("elements", []):
        geom = el.get("geometry")
        if el.get("type") != "way" or not geom or len(geom) < 2:
            continue
        tags = el.get("tags", {})
        coords = [[round(p["lon"], 7), round(p["lat"], 7)] for p in geom]
        closed = coords[0] == coords[-1] and len(coords) >= 4
        if closed and AREA & set(tags) and "highway" not in tags:
            g = {"type": "Polygon", "coordinates": [coords]}
        else:
            g = {"type": "LineString", "coordinates": coords}
        feats.append({"type": "Feature", "properties": {k: v for k, v in tags.items() if k in KEEP}, "geometry": g})
    return {"type": "FeatureCollection", "attribution": "© OpenStreetMap contributors (ODbL)", "features": feats}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fetch OSM buildings/roads around a point as GeoJSON")
    ap.add_argument("--lat", type=float, required=True)
    ap.add_argument("--lon", type=float, required=True)
    ap.add_argument("--radius", type=float, default=1500, help="m")
    ap.add_argument("--out", required=True)
    ap.add_argument("--endpoint", default=ENDPOINT)
    a = ap.parse_args(argv)
    body = urllib.parse.urlencode({"data": query(a.lat, a.lon, a.radius)}).encode()
    req = urllib.request.Request(a.endpoint, data=body, headers={"User-Agent": "refviewer-osm-fetch"})
    with urllib.request.urlopen(req, timeout=180) as r:
        data = json.loads(r.read().decode("utf-8"))
    gj = to_geojson(data)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(gj, f, ensure_ascii=False, separators=(",", ":"))
    kinds = {}
    for ft in gj["features"]:
        k = next((t for t in ("building", "highway", "railway", "natural", "waterway", "leisure", "landuse") if t in ft["properties"]), "other")
        kinds[k] = kinds.get(k, 0) + 1
    print(f"wrote {a.out}: {len(gj['features'])} features " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))


if __name__ == "__main__":
    main()
