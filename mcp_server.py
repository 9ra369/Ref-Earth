"""
RefEarth の MCP サーバー（AI が直接使うための入口。標準入出力で話す）

  - 必要なもの: numpy と Pillow、環境変数 MAPILLARY_TOKEN
  - 保存先は画面と共通（画面の「設定」で選んだフォルダー。無ければ refs/）
  - MCP の SDK は使っていない（SDK の更新で動かなくなるのを避けるため。やり取りは 1 行 1 個の JSON）
"""
import base64
import json
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor

from refearth import find, pano, store

VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
FOUND = {}   # 写真の ID → (写真, 場所)。find_photos で見つけたものを覚えておく

INSTRUCTIONS = """RefEarth finds street-level reference photos (Mapillary) of a real building or place and saves them locally.
Workflow: search_place -> find_photos -> view_photos -> save_photos.
find_photos ranks by position, direction and building occlusion only; it cannot see trees, vehicles or wrong metadata.
So always look at the candidates with view_photos and save only those that really show the subject; call find_photos again with exclude_ids to get replacements.
Photos are CC BY-SA 4.0: tell the user that publishing them requires crediting the author. Author and camera data are stored in candidates.json."""

VIEW = {
    "bearing": {"type": "number", "description": "360° photos only: compass direction to look at, degrees. Default: toward the place"},
    "pitch": {"type": "number", "minimum": -90, "maximum": 90, "description": "360° photos only: degrees above the horizon"},
    "fov": {"type": "number", "minimum": 15, "maximum": 130, "description": "360° photos only: horizontal field of view, degrees. Smaller = zoom in"},
}
IDS = {"type": "array", "items": {"type": "string"}, "minItems": 1}
TOOLS = [
    {"name": "search_place", "title": "場所を探す", "annotations": {"readOnlyHint": True, "openWorldHint": True},
     "description": "Find a building or place by name or address (any language). Returns coordinates, size and height. "
                    "Check the address: names like 'Big Ben' match several places, so add the city if the first result is wrong.",
     "inputSchema": {"type": "object", "required": ["query"], "properties": {
         "query": {"type": "string", "minLength": 1}, "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5}}}},
    {"name": "find_photos", "title": "写真を探す", "annotations": {"readOnlyHint": True, "openWorldHint": True},
     "description": "List street-level photos likely to show the place, best first, spread over compass directions. "
                    "Pass name, lat, lon, size_m and height_m from search_place. The name becomes the save folder. "
                    "'from' is where the camera stands relative to the place.",
     "inputSchema": {"type": "object", "required": ["name", "lat", "lon"], "properties": {
         "name": {"type": "string", "minLength": 1}, "lat": {"type": "number", "minimum": -85, "maximum": 85}, "lon": {"type": "number", "minimum": -180, "maximum": 180},
         "size_m": {"type": ["number", "null"]}, "height_m": {"type": ["number", "null"], "description": "Give the real height if you know it and search_place looks wrong"},
         "directions": {"type": "integer", "minimum": 1, "maximum": 16, "default": 8, "description": "How many compass sectors to cover"},
         "per_direction": {"type": "integer", "minimum": 1, "maximum": 6, "default": 2},
         "min_distance_m": {"type": "number", "minimum": 0}, "max_distance_m": {"type": "number", "minimum": 20, "maximum": 2000},
         "since_year": {"type": "integer"}, "kind": {"enum": ["any", "photo", "360"], "default": "any"},
         "exclude_ids": {"type": "array", "items": {"type": "string"}, "description": "Photos already rejected"}}}},
    {"name": "view_photos", "title": "写真を見る", "annotations": {"readOnlyHint": True, "openWorldHint": True},
     "description": "Look at up to 6 photos from find_photos. 360° photos are shown cropped toward the place, exactly as they would be saved.",
     "inputSchema": {"type": "object", "required": ["photo_ids"], "properties": {"photo_ids": {**IDS, "maxItems": 6}, **VIEW}}},
    {"name": "save_photos", "title": "写真を保存する", "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
     "description": "Save photos from find_photos in full resolution to the user's RefEarth folder, with camera position, direction, field of view and author in candidates.json. "
                    "Use the same bearing/pitch/fov you checked with view_photos.",
     "inputSchema": {"type": "object", "required": ["photo_ids"], "properties": {"photo_ids": {**IDS, "maxItems": 20}, **VIEW}}},
]


def text(data):
    return {"type": "text", "text": data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1)}


def pick(ids):
    ids = [str(i) for i in ids]
    lost = [i for i in ids if i not in FOUND]
    if lost:
        raise ValueError("先に find_photos で探してください。知らない ID: " + ", ".join(lost))
    return [(i, *FOUND[i]) for i in dict.fromkeys(ids)]


def search_place(query, limit=5):
    res = find.search(query, limit)
    return [text(res if res else f"「{query}」は見つかりませんでした。別の呼び名、現地語の名前、住所でも試せます")]


def find_photos(name, lat, lon, size_m=None, height_m=None, directions=8, per_direction=2, min_distance_m=None, max_distance_m=None,
                since_year=None, kind="any", exclude_ids=()):
    r = find.find(lat, lon, height_m, size_m, directions, per_direction, min_distance_m, max_distance_m, since_year, kind, exclude_ids)
    place, rows = {"name": name, "lat": lat, "lon": lon, "height": r["height"]}, []
    for c in r["photos"]:
        FOUND[c["id"]] = (c, place)
        row = {"id": c["id"], "from": find.dir_name(c["az"]), "azimuth": round(c["az"]), "distance_m": round(c["d"]), "date": pano.taken(c["img"]),
               "kind": "360" if find.is_pano(c["img"]) else "photo", "size": f'{c["img"]["width"]}x{c["img"]["height"]}',
               "blocked_by_building": c["hidden"], "author": (c["img"].get("creator") or {}).get("username")}
        if c["seen"] is not None:
            row["place_in_frame"] = {1: "partly", 2: "mostly", 3: "fully"}[c["seen"]]
        rows.append(row)
    out = {"place": place, "ideal_distance_m": round(r["ideal"]), "photos": rows}
    if not rows:
        out["note"] = "条件に合う写真がありません。max_distance_m を広げるか、since_year や kind を外してみてください"
    return [text(out)]


def each(photo_ids, work):   # 取得を並べて進める。1 枚の失敗でほかを止めない → [(ID, 写真, 結果かエラー)]
    def run(item):
        try:
            return item[0], item[1], work(item[1], item[2])
        except (RuntimeError, OSError, ValueError) as e:
            return item[0], item[1], e
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(run, pick(photo_ids)))


def view_photos(photo_ids, **view):
    out = []
    for i, shot, r in each(photo_ids, lambda shot, place: pano.preview(shot, place["height"], **view)):
        out.append(text(f'{i}: {find.dir_name(shot["az"])}から {round(shot["d"])}m'))
        out.append(text(f"表示できません: {r}") if isinstance(r, Exception) else
                   {"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(r).decode()})
    return out


def save_photos(photo_ids, **view):
    def work(shot, place):
        data, cand = pano.full(shot, place["height"], **view)
        return {"path": store.save(data, cand, place), "size": f'{cand["width"]}x{cand["height"]}', "author": cand["author"]}
    res = each(photo_ids, work)
    return [text({"saved": [{"id": i, **r} for i, _, r in res if not isinstance(r, Exception)],
                  "failed": [{"id": i, "error": str(r)} for i, _, r in res if isinstance(r, Exception)], "license": "CC BY-SA 4.0"})]


CALLS = {"search_place": search_place, "find_photos": find_photos, "view_photos": view_photos, "save_photos": save_photos}


def check(tool, args):
    """AI が渡した値を、道具の説明どおりか確かめる"""
    schema = next(t for t in TOOLS if t["name"] == tool)["inputSchema"]
    kinds = {"string": str, "number": (int, float), "integer": int, "array": list, "null": type(None)}
    if not isinstance(args, dict):
        raise ValueError("arguments must be an object")
    for k in schema["required"]:
        if k not in args:
            raise ValueError(f"{k} is required")
    for k, v in args.items():
        p = schema["properties"].get(k)
        if p is None:
            raise ValueError(f"unknown argument: {k}")
        types = p.get("type", [])
        types = [types] if isinstance(types, str) else types
        if types and (isinstance(v, bool) or not any(isinstance(v, kinds[t]) for t in types)):
            raise ValueError(f"{k} must be {' or '.join(types)}")
        if "enum" in p and v not in p["enum"]:
            raise ValueError(f"{k} must be one of {p['enum']}")
        if isinstance(v, (int, float)) and not p.get("minimum", v) <= v <= p.get("maximum", v):
            raise ValueError(f"{k} is out of range")
        if isinstance(v, (str, list)) and not p.get("minLength", p.get("minItems", 0)) <= len(v) <= p.get("maxItems", 10 ** 6):
            raise ValueError(f"{k} has a wrong length")


def handle(method, params):
    if method == "initialize":
        want = params.get("protocolVersion")
        return {"protocolVersion": want if want in VERSIONS else VERSIONS[0], "capabilities": {"tools": {}},
                "serverInfo": {"name": "refearth", "title": "RefEarth", "version": "1.0.0"}, "instructions": INSTRUCTIONS}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in CALLS:
            raise LookupError(f"unknown tool: {name}")
        try:
            check(name, args)
            return {"content": CALLS[name](**args)}
        except Exception as e:   # 道具の失敗は、AI が読んでやり直せるように結果として返す
            traceback.print_exc()
            return {"content": [text(f"エラー: {e}")], "isError": True}
    raise NotImplementedError(method)


def main():
    out = sys.stdout.buffer
    sys.stdout = sys.stderr   # 標準出力は通信に使うので、ほかの出力を混ぜない
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    def send(msg):
        out.write(json.dumps({"jsonrpc": "2.0", **msg}, ensure_ascii=False).encode("utf-8") + b"\n")
        out.flush()

    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            send({"id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        if not isinstance(msg, dict) or "method" not in msg:
            continue
        if "id" not in msg:   # 通知には返事をしない
            continue
        try:
            send({"id": msg["id"], "result": handle(msg["method"], msg.get("params") or {})})
        except NotImplementedError as e:
            send({"id": msg["id"], "error": {"code": -32601, "message": f"Method not found: {e}"}})
        except LookupError as e:
            send({"id": msg["id"], "error": {"code": -32602, "message": str(e)}})


if __name__ == "__main__":
    main()
