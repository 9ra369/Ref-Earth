"""
Mapillary から、対象（塔・ビル）が写っていそうな写真を集める（RefEarth 用）

    python tools/mapillary_fetch.py --lat 48.85826 --lon 2.29450 --height 330 \
        --out refs/eiffel --token MLY|xxxx

  - アクセストークンは --token か環境変数 MAPILLARY_TOKEN（Mapillaryの開発者ページで無料で発行）
  - 出力: <out>/candidates.json と、写真 <out>/<id>.jpg
    → RefEarth の match.html に candidates.json と写真をまとめてドロップする
  - 標準ライブラリだけで動く（requests 不要）

選び方:
  1. 対象の周りを小さな矩形に分けて画像を検索（Mapillaryは検索範囲が広すぎると断る）
  2. 距離が min..max、対象がカメラの画角の内側に入っている、対象のてっぺんまで写りそうな距離、を満たすものだけ残す
  3. 対象から見た方位を sectors 個に分け、各方位から per_sector 枚（向きが対象に近い・新しい順）

注意: APIの細かい仕様（フィールド名、検索範囲の上限、camera_parameters の意味）は
作者の記憶ベース。動かなかったら https://www.mapillary.com/developer/api-documentation を確認して直す。
写真のライセンスは CC BY-SA 4.0（公開するときは出典表記と同じライセンスでの公開が必要）。
"""
import argparse
import datetime
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request

API = "https://graph.mapillary.com/images"
FIELDS = ("id,captured_at,compass_angle,computed_compass_angle,geometry,computed_geometry,computed_altitude,"
          "camera_type,camera_parameters,width,height,sequence,thumb_1024_url,thumb_2048_url")
CELL = 0.004        # 検索1回の矩形（度）。約400m
LICENSE = "CC BY-SA 4.0"


def meters(lat0, lon0, lat, lon):
    """(lat0, lon0) から見た (東 m, 北 m)。数km以内なら十分な近似"""
    return ((lon - lon0) * math.cos(math.radians(lat0)) * 111_320.0, (lat - lat0) * 110_540.0)


def bearing(dx, dy):
    """東 dx・北 dy への方位（真北から時計回り、度）"""
    return math.degrees(math.atan2(dx, dy)) % 360


def angdiff(a, b):
    return abs((a - b + 180) % 360 - 180)


def fov_of(img):
    """水平画角（度）。camera_parameters[0] は長辺で正規化した焦点距離、という理解（要確認）"""
    w, h = img.get("width") or 4, img.get("height") or 3
    cp = img.get("camera_parameters") or []
    if img.get("camera_type", "perspective") == "perspective" and cp and cp[0] and 0.2 < cp[0] < 5:
        return math.degrees(2 * math.atan(w / (2 * cp[0] * max(w, h))))
    return 60.0


def get(url, params, tries=3):
    q = url + "?" + urllib.parse.urlencode(params)
    for k in range(tries):
        try:
            with urllib.request.urlopen(q, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # 一時的な失敗は少し待ってやり直す
            if k == tries - 1:
                raise RuntimeError(f"Mapillary request failed: {e}")
            time.sleep(1.5 * (k + 1))


def search(lat, lon, radius, token, log=print):
    dlat = radius / 110_540.0
    dlon = radius / (111_320.0 * math.cos(math.radians(lat)))
    out, cells = {}, 0
    la = lat - dlat
    while la < lat + dlat:
        lo = lon - dlon
        while lo < lon + dlon:
            bbox = f"{lo:.6f},{la:.6f},{min(lo + CELL, lon + dlon):.6f},{min(la + CELL, lat + dlat):.6f}"
            data = get(API, {"access_token": token, "fields": FIELDS, "bbox": bbox, "limit": 2000})
            for img in data.get("data", []):
                out[img["id"]] = img
            cells += 1
            lo += CELL
        la += CELL
    log(f"searched {cells} cells, {len(out)} images")
    return list(out.values())


def pick(images, lat, lon, height, dmin, dmax, sectors, per_sector, allow_pano=False, since=None):
    """→ 候補のリスト（UIが読む形）"""
    cands = []
    for img in images:
        geo = img.get("computed_geometry") or img.get("geometry")
        head = img.get("computed_compass_angle", img.get("compass_angle"))
        if not geo or head is None:
            continue
        ilon, ilat = geo["coordinates"][:2]
        ctype = img.get("camera_type", "perspective")
        pano = ctype in ("spherical", "equirectangular")
        if pano and not allow_pano:
            continue
        ex, ny = meters(lat, lon, ilat, ilon)
        dist = math.hypot(ex, ny)
        if not dmin <= dist <= dmax:
            continue
        to_target = bearing(-ex, -ny)
        fov = 360.0 if pano else fov_of(img)
        off = angdiff(head, to_target)
        if not pano and off > fov / 2 - 3:         # 対象が画面の外
            continue
        w, h = img.get("width") or 4, img.get("height") or 3
        vfov = 2 * math.degrees(math.atan(math.tan(math.radians(fov / 2)) * h / w)) if not pano else 180
        if not pano and math.degrees(math.atan2(height, dist)) > vfov / 2 + 8:   # てっぺんが入らない
            continue
        ts = img.get("captured_at") or 0
        if since and ts < since:
            continue
        cands.append({
            "id": str(img["id"]), "lat": ilat, "lon": ilon, "alt": img.get("computed_altitude"),
            "heading": round(head, 2), "fov": round(fov, 2), "camera_type": ctype,
            "captured_at": (datetime.date(1970, 1, 1) + datetime.timedelta(milliseconds=ts)).isoformat() if ts else None,
            "width": w, "height": h, "sequence": img.get("sequence"),
            "dist": round(dist, 1), "azimuth": round((to_target + 180) % 360, 1), "off_axis": round(off, 1),
            "url": img.get("thumb_2048_url") or img.get("thumb_1024_url"),
            "source": "mapillary", "license": LICENSE,
            "page": f"https://www.mapillary.com/app/?pKey={img['id']}",
        })
    # 方位ごとに、向きが対象に近く・新しいものから
    by = {}
    for c in cands:
        by.setdefault(int(c["azimuth"] // (360 / sectors)), []).append(c)
    chosen = []
    for k in sorted(by):
        group = sorted(by[k], key=lambda c: (c["off_axis"] / 10 + (0 if c["camera_type"] == "perspective" else 1),
                                             -(int((c["captured_at"] or "0")[:4] or 0))))
        seqs, n = set(), 0
        for c in group:
            if c["sequence"] in seqs:      # 同じ連続撮影からは1枚
                continue
            chosen.append({**c, "sector": k})
            seqs.add(c["sequence"])
            n += 1
            if n >= per_sector:
                break
    return chosen, len(cands)


def download(cands, out, log=print):
    for c in cands:
        path = os.path.join(out, f"{c['id']}.jpg")
        c["file"] = f"{c['id']}.jpg"
        if os.path.exists(path) or not c.get("url"):
            continue
        try:
            with urllib.request.urlopen(c["url"], timeout=60) as r, open(path, "wb") as f:
                f.write(r.read())
        except Exception as e:
            log(f"  skip {c['id']}: {e}")
            c["file"] = None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect Mapillary photos around a landmark for ai_build")
    ap.add_argument("--lat", type=float, required=True, help="target latitude (model origin)")
    ap.add_argument("--lon", type=float, required=True, help="target longitude (model origin)")
    ap.add_argument("--height", type=float, default=100, help="target height in m (filters out photos that cannot show the top)")
    ap.add_argument("--min", type=float, default=150, dest="dmin", help="min distance m")
    ap.add_argument("--max", type=float, default=1500, dest="dmax", help="max distance m")
    ap.add_argument("--sectors", type=int, default=12, help="azimuth sectors around the target")
    ap.add_argument("--per-sector", type=int, default=3)
    ap.add_argument("--since", default=None, help="only photos taken on/after YYYY-MM-DD")
    ap.add_argument("--pano", action="store_true", help="keep 360 photos")
    ap.add_argument("--out", required=True)
    ap.add_argument("--token", default=os.environ.get("MAPILLARY_TOKEN"))
    ap.add_argument("--no-download", action="store_true")
    a = ap.parse_args(argv)
    if not a.token:
        sys.exit("need --token or MAPILLARY_TOKEN")
    since = int(time.mktime(time.strptime(a.since, "%Y-%m-%d")) * 1000) if a.since else None
    os.makedirs(a.out, exist_ok=True)
    imgs = search(a.lat, a.lon, a.dmax, a.token)
    cands, n_ok = pick(imgs, a.lat, a.lon, a.height, a.dmin, a.dmax, a.sectors, a.per_sector, a.pano, since)
    print(f"{n_ok} images face the target; picked {len(cands)} from {len({c['sector'] for c in cands})} directions")
    if not a.no_download:
        download(cands, a.out)
    data = {"version": 1, "target": {"lat": a.lat, "lon": a.lon, "height": a.height},
            "created": time.strftime("%Y-%m-%d"), "candidates": cands}
    with open(os.path.join(a.out, "candidates.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"wrote {os.path.join(a.out, 'candidates.json')}")


if __name__ == "__main__":
    main()
