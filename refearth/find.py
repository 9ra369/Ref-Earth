"""場所を探し、そこが写っていそうな Mapillary の写真を選ぶ

選び方は web/index.html の choose() と同じ考え方。それに加えて、写真の正確な回転（computed_rotation）が
分かるものは、対象が本当に画面の中に入るかを計算して確かめる。
"""
import datetime
import gzip
import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

Z, N = 14, 2 ** 14
D2R = math.pi / 180
DIRS = ["北", "北東", "東", "南東", "南", "南西", "西", "北西"]
FIELDS = ("id,captured_at,compass_angle,computed_compass_angle,computed_rotation,geometry,computed_geometry,computed_altitude,"
          "camera_type,camera_parameters,width,height,sequence,creator,thumb_1024_url,thumb_2048_url,thumb_original_url")
_tiles, _osm, _nominatim = {}, {}, {"lock": threading.Lock(), "last": 0.0}


def clamp(v, a, b):
    return min(b, max(a, v))


def angdiff(a, b):
    return abs((a - b + 180) % 360 - 180)


def dir_name(az):
    return DIRS[round(az / 45) % 8]


def token():
    t = os.environ.get("MAPILLARY_TOKEN", "")
    if not t:
        raise RuntimeError("環境変数 MAPILLARY_TOKEN がありません")
    return t


def fetch(url, headers=None, tries=3):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "RefEarth", **(headers or {})}), timeout=40) as r:
                data = r.read()
                return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
        except urllib.error.HTTPError as e:
            if e.code in (204, 404):
                return b""
            if e.code < 500 or k == tries - 1:   # URL にはトークンが入ることがあるので、エラーにはホスト名だけ出す
                raise RuntimeError(f"{urllib.parse.urlsplit(url).hostname} が HTTP {e.code} を返しました") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if k == tries - 1:
                raise RuntimeError(f"{urllib.parse.urlsplit(url).hostname} に接続できません") from None
        time.sleep(1 + k)


# ---------------------------------------------------------------- 場所の検索
def search(query, limit=5):
    with _nominatim["lock"]:   # Nominatim は 1 秒に 1 回まで
        time.sleep(max(0, _nominatim["last"] + 1.1 - time.monotonic()))
        try:
            res = json.loads(fetch("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
                {"q": query, "format": "jsonv2", "limit": limit, "extratags": 1, "accept-language": "ja"})))
        finally:
            _nominatim["last"] = time.monotonic()
    out = []
    for r in res:
        s, n, w, e = map(float, r["boundingbox"])
        lat, lon = float(r["lat"]), float(r["lon"])
        size = math.hypot((e - w) * math.cos(lat * D2R) * 111320, (n - s) * 110540)
        out.append({"name": r.get("name") or r["display_name"].split(",")[0], "address": r["display_name"], "type": r.get("type"),
                    "lat": lat, "lon": lon, "size_m": round(size, 1), "height_m": _number((r.get("extratags") or {}).get("height"))})
    return out


def _number(s):
    try:
        return float(str(s).split()[0])
    except (ValueError, IndexError):
        return None


# ---------------------------------------------------------------- ベクトルタイル（必要な分だけを読む小さなデコーダー）
def _varint(b, i):
    r = b[i]
    i += 1
    if r < 128:
        return r, i
    r &= 127
    s = 7
    while True:
        c = b[i]
        i += 1
        r |= (c & 127) << s
        if c < 128:
            return r, i
        s += 7


def _fields(b):
    i, n = 0, len(b)
    while i < n:
        k, i = _varint(b, i)
        w = k & 7
        if w == 0:
            v, i = _varint(b, i)
        elif w == 2:
            size, i = _varint(b, i)
            v = b[i:i + size]
            i += size
        else:
            size = 8 if w == 1 else 4
            v = b[i:i + size]
            i += size
        yield k >> 3, v


def _packed(b):
    i, n, out = 0, len(b), []
    while i < n:
        v, i = _varint(b, i)
        out.append(v)
    return out


def _value(b):
    for f, v in _fields(b):
        if f == 1:
            return bytes(v).decode("utf-8")
        if f in (2, 3):
            return float(np.frombuffer(v, "<f4" if f == 2 else "<f8")[0])
        if f in (4, 5):
            return v
        if f == 6:
            return (v >> 1) ^ -(v & 1)
        if f == 7:
            return bool(v)


def _rings(cmds):
    out, i, x, y = [], 0, 0, 0
    while i < len(cmds):
        c, n = cmds[i] & 7, cmds[i] >> 3
        i += 1
        if c == 7:
            if out:
                out[-1].append(out[-1][0])
            continue
        for _ in range(n):
            x += (cmds[i] >> 1) ^ -(cmds[i] & 1)
            y += (cmds[i + 1] >> 1) ^ -(cmds[i + 1] & 1)
            i += 2
            if c == 1:
                out.append([(x, y)])
            else:
                out[-1].append((x, y))
    return out


def decode(data, layer):
    """→ (extent, [(属性, 座標のコマンド列)])"""
    for f, v in _fields(memoryview(data)):
        if f != 3:
            continue
        name, extent, keys, vals, feats = "", 4096, [], [], []
        for g, w in _fields(v):
            if g == 1:
                name = bytes(w).decode()
                if name != layer:
                    break
            elif g == 2:
                feats.append(w)
            elif g == 3:
                keys.append(bytes(w).decode())
            elif g == 4:
                vals.append(_value(w))
            elif g == 5:
                extent = w
        if name != layer:
            continue
        out = []
        for ft in feats:
            tags, geo = [], []
            for g, w in _fields(ft):
                if g == 2:
                    tags = _packed(w)
                elif g == 4:
                    geo = w
            out.append(({keys[a]: vals[b] for a, b in zip(tags[::2], tags[1::2])}, geo))
        return extent, out
    return 4096, []


def _tile_xy(lat, lon):
    return (lon + 180) / 360 * N, (1 - math.asinh(math.tan(lat * D2R)) / math.pi) / 2 * N


def around(template, layer, lat, lon, radius):
    """半径 radius m を覆うタイルを読む → (属性, [[(東 m, 北 m), ...], ...]) を順に返す"""
    dlon, dlat = radius / (math.cos(lat * D2R) * 111320), radius / 110540
    x0, y0 = _tile_xy(lat + dlat, lon - dlon)
    x1, y1 = _tile_xy(lat - dlat, lon + dlon)
    cells = [(x, y) for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)]

    def load(c):
        key = (layer, *c)
        if key not in _tiles:
            data = fetch(template.replace("{z}", str(Z)).replace("{x}", str(c[0])).replace("{y}", str(c[1])))
            while len(_tiles) >= 24:
                _tiles.pop(next(iter(_tiles)))
            _tiles[key] = decode(data, layer)
        return _tiles[key]

    with ThreadPoolExecutor(4) as pool:
        loaded = list(pool.map(load, cells))
    cx, cy = _tile_xy(lat, lon)
    for (x, y), (extent, feats) in zip(cells, loaded):
        k = 40075016 * math.cos(lat * D2R) / N / extent
        ox, oy = (cx - x) * extent, (cy - y) * extent
        for props, geo in feats:
            yield props, geo, ox, oy, k


def _meters(geo, ox, oy, k):
    return [[((x - ox) * k, (oy - y) * k) for x, y in ring] for ring in _rings(_packed(geo))]


# ---------------------------------------------------------------- 建物と、見通し
def inside(ring, x, y):
    c = False
    for (ax, ay), (bx, by) in zip(ring, ring[1:]):
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            c = not c
    return c


def buildings(lat, lon, radius):
    if "tiles" not in _osm:
        _osm["tiles"] = json.loads(fetch("https://tiles.openfreemap.org/planet"))["tiles"][0]
    out = []
    for props, *g in around(_osm["tiles"], "building", lat, lon, radius):
        for ring in _meters(*g):
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            box = (min(xs), min(ys), max(xs), max(ys))
            if box[2] > -radius and box[0] < radius and box[3] > -radius and box[1] < radius:
                out.append({"ring": ring, "box": box, "h": props.get("render_height") or 5})
    return out


class Blockers:
    """手前の建物で、対象の上のほう（高さの 7 割）への視線が遮られるか"""
    def __init__(self, blds, height):
        self.blds, self.top = blds, height * .7
        self.box = np.array([b["box"] for b in blds]).reshape(-1, 4)

    def hides(self, x, y):
        b = self.box
        hit = (max(x, 0) >= b[:, 0]) & (min(x, 0) <= b[:, 2]) & (max(y, 0) >= b[:, 1]) & (min(y, 0) <= b[:, 3])
        for i in np.flatnonzero(hit):
            ring, h = self.blds[i]["ring"], self.blds[i]["h"]
            for (ax, ay), (bx, by) in zip(ring, ring[1:]):
                ex, ey = bx - ax, by - ay
                den = -x * ey + y * ex
                if abs(den) < 1e-9:
                    continue
                s = ((ax - x) * ey - (ay - y) * ex) / den
                u = ((ax - x) * -y - (ay - y) * -x) / den
                if .01 < s < .99 and 0 <= u <= 1 and h > 2 + s * (self.top - 2):
                    return True
        return False


# ---------------------------------------------------------------- カメラ
def rotation(img):
    """世界（東, 北, 上）→ カメラ（右, 下, 前）の回転行列。正確な回転が無ければ方位だけから作る"""
    r = img.get("computed_rotation")
    if r:
        v = np.array(r, float)
        t = np.linalg.norm(v)
        if t < 1e-9:
            return np.eye(3)
        k = v / t
        K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K
    h = heading_of(img) * D2R
    return np.array([[math.cos(h), -math.sin(h), 0], [0, 0, -1], [math.sin(h), math.cos(h), 0]])


def heading_of(img):
    h = img.get("computed_compass_angle")
    return h if h is not None else img.get("compass_angle") or 0


def is_pano(img):
    return img.get("camera_type") in ("spherical", "equirectangular")


def fov_of(img):
    p, w, h = img.get("camera_parameters") or [], img["width"], img["height"]
    f = p[0] if p and .2 < p[0] < 5 else 0
    return 2 * math.degrees(math.atan(w / (2 * f * max(w, h)))) if f and img.get("camera_type") == "perspective" else 60.0


def in_frame(img, east, north, height):
    """対象の高さ方向の 3 点のうち、いくつが画面に入るか。分からなければ None"""
    if img.get("camera_type") != "perspective" or not img.get("computed_rotation") or not img.get("camera_parameters"):
        return None
    R, f, m, n = rotation(img), img["camera_parameters"][0], max(img["width"], img["height"]), 0
    for k in (.2, .55, .9):
        x, y, z = R @ np.array([east, north, height * k - 2])
        n += z > 0 and abs(f * x / z) < img["width"] / m / 2 and abs(f * y / z) < img["height"] / m / 2
    return n


def details(ids):
    out = {}
    for i in range(0, len(ids), 50):
        url = "https://graph.mapillary.com/images?" + urllib.parse.urlencode({"image_ids": ",".join(ids[i:i + 50]), "fields": FIELDS})
        for d in json.loads(fetch(url, {"Authorization": "OAuth " + token()}))["data"]:
            out[d["id"]] = d
    return out


# ---------------------------------------------------------------- 写真を選ぶ
def when(ms):
    """撮影日時（ミリ秒）→ 日付。Windows の time.gmtime は 1970 年より前で落ちるので使わない"""
    try:
        return datetime.date(1970, 1, 1) + datetime.timedelta(milliseconds=ms)
    except (OverflowError, TypeError):
        return None


def find(lat, lon, height=None, size=None, directions=8, per_direction=2, min_distance=None, max_distance=None,
         since_year=None, kind="any", exclude=()):
    try:
        near = buildings(lat, lon, 700)
    except RuntimeError:
        near = []
    hits = [b for b in near if inside(b["ring"], 0, 0)]
    diag = lambda b: math.hypot(b["box"][2] - b["box"][0], b["box"][3] - b["box"][1])
    size = min(size or 0, 400)
    span = max([size] + [diag(b) for b in hits])
    # 塔のように部分ごとに分かれた建物は、中心近くにある部分もまとめて 1 つの対象とみなす
    mine = {id(b) for b in near if b in hits or math.hypot(b["box"][0] + b["box"][2], b["box"][1] + b["box"][3]) / 2 < min(span * .3, 60)}
    own, rest = [b for b in near if id(b) in mine], [b for b in near if id(b) not in mine]
    span = max([size, 15] + [diag(b) for b in own])
    H = max([height or 0, 10] + [b["h"] for b in own])
    ideal = clamp(max(span * .8 + 20, H * 1.1), 30, 500)
    lo, hi = min_distance or 8, max_distance or clamp(ideal * 3, 200, 1200)
    if min_distance or max_distance:
        ideal = clamp(ideal, lo, hi)
    year, skip, cands = datetime.date.today().year, set(map(str, exclude)), []
    tiles = "https://tiles.mapillary.com/maps/vtp/mly1_public/2/{z}/{x}/{y}?access_token=" + urllib.parse.quote(token())
    for p, geo, ox, oy, k in around(tiles, "image", lat, lon, hi):
        _, a, b = _packed(geo)[:3]
        x, y = (((a >> 1) ^ -(a & 1)) - ox) * k, (oy - ((b >> 1) ^ -(b & 1))) * k
        d = math.hypot(x, y)
        if not lo <= d <= hi or str(p["id"]) in skip:
            continue
        pano = bool(p.get("is_pano"))
        if kind != "any" and pano != (kind == "360"):
            continue
        az = math.degrees(math.atan2(x, y)) % 360
        off = 0 if pano else angdiff(p.get("compass_angle") or 0, az + 180)
        day = when(p.get("captured_at"))
        taken = day.year if day else 1970   # 日付が不明なら、古い写真として後ろに回す
        if off > 28 or since_year and taken < since_year or any(inside(b["ring"], x, y) for b in own):
            continue
        cands.append({"id": str(p["id"]), "x": x, "y": y, "d": d, "az": az, "seq": p.get("sequence_id"), "pano": pano,
                      "s": abs(math.log(d / ideal)) * 1.2 + off / 40 + (1 - (p.get("quality_score") or .5)) * 1.2 + (year - taken) * .05 + pano * .2})
    cands.sort(key=lambda c: c["s"])
    cands, block = cands[:1500], Blockers(rest, H)
    for c in cands:
        c["hidden"] = bool(rest) and block.hides(c["x"], c["y"])
        c["s"] += 2 * c["hidden"]
    cands.sort(key=lambda c: c["s"])

    def spread(items, per, per_seq, gap):   # いろいろな方向から、似た写真を避けて選ぶ
        out, dirs, seqs = [], {}, {}
        for c in items:
            # 方角の区切りは「北」が真ん中に来るようにする
            k = int((c["az"] + 180 / directions) % 360 // (360 / directions))
            if dirs.get(k, 0) >= per or seqs.get(c["seq"], 0) >= per_seq or any(math.hypot(o["x"] - c["x"], o["y"] - c["y"]) < gap for o in out):
                continue
            dirs[k], seqs[c["seq"]] = dirs.get(k, 0) + 1, seqs.get(c["seq"], 0) + 1
            out.append(c)
        return out

    pool = spread(cands, per_direction * 3, 6, 6)
    info, good = details([c["id"] for c in pool]) if pool else {}, []
    for c in pool:
        img = info.get(c["id"])
        if not img or not img.get("thumb_1024_url") or not img.get("thumb_original_url"):
            continue
        g = (img.get("computed_geometry") or img["geometry"])["coordinates"]
        east, north = (lon - g[0]) * math.cos(lat * D2R) * 111320, (lat - g[1]) * 110540   # カメラ → 対象
        seen = in_frame(img, east, north, H)
        if seen == 0 or seen is None and not c["pano"] and angdiff(heading_of(img), math.degrees(math.atan2(east, north))) > 40:
            continue
        good.append({**c, "img": img, "east": east, "north": north, "lat": g[1], "lon": g[0], "seen": seen,
                     "s": c["s"] + (0 if seen is None else (3 - seen) * .3)})
    good.sort(key=lambda c: c["s"])
    return {"height": H, "ideal": ideal, "searched": len(cands), "photos": spread(good, per_direction, max(3, per_direction), 12)}
