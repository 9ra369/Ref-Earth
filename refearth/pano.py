"""写真を取り出す。360°写真は、対象のほうを向いた普通の写真として切り出す"""
import io
import math
import time

import numpy as np
from PIL import Image

from . import find

ASPECT = 1.5


def aim(shot, height, bearing=None, pitch=None, fov=None):
    """360°写真の向き（度）。指定が無ければ、対象の全体が入るようにする"""
    d = math.hypot(shot["east"], shot["north"])
    if bearing is None:
        bearing = math.degrees(math.atan2(shot["east"], shot["north"]))
    if pitch is None:
        pitch = min(40, math.degrees(math.atan(height * .45 / d)))
    if fov is None:
        tall = find.clamp(math.degrees(math.atan(height / d)) * 1.5, 36, 80)
        fov = 2 * math.degrees(math.atan(math.tan(math.radians(tall / 2)) * ASPECT))
    return bearing % 360, pitch, fov


def crop(im, R, bearing, pitch, fov, width):
    W, H = width, round(width / ASPECT)
    b, p = math.radians(bearing), math.radians(pitch)
    front = np.array([math.sin(b) * math.cos(p), math.cos(b) * math.cos(p), math.sin(p)])
    right = np.array([math.cos(b), -math.sin(b), 0])
    up = np.cross(right, front)
    t = math.tan(math.radians(fov / 2))
    xs = ((np.arange(W) + .5) / W * 2 - 1) * t
    ys = (1 - (np.arange(H) + .5) / H * 2) * t / ASPECT
    ray = front + xs[None, :, None] * right + ys[:, None, None] * up       # 画素ごとの視線（東, 北, 上）
    c = (ray @ R.T).astype(np.float32)
    src = np.asarray(im.convert("RGB"))
    SH, SW = src.shape[:2]
    u = (np.arctan2(c[..., 0], c[..., 2]) / (2 * np.pi) + .5) * SW - .5
    v = np.clip((.5 + np.arctan2(c[..., 1], np.hypot(c[..., 0], c[..., 2])) / np.pi) * SH - .5, 0, SH - 1)
    x0, y0 = np.floor(u).astype(int), np.floor(v).astype(int)
    fx, fy = (u - x0)[..., None], (v - y0)[..., None]
    x1, y1, x0 = (x0 + 1) % SW, np.minimum(y0 + 1, SH - 1), x0 % SW
    out = (src[y0, x0] * (1 - fx) + src[y0, x1] * fx) * (1 - fy) + (src[y1, x0] * (1 - fx) + src[y1, x1] * fx) * fy
    return Image.fromarray((out + .5).astype(np.uint8))


def jpeg(im, quality):
    f = io.BytesIO()
    im.convert("RGB").save(f, "JPEG", quality=quality)
    return f.getvalue()


def preview(shot, height, **view):
    img = shot["img"]
    if not find.is_pano(img):
        im = Image.open(io.BytesIO(find.fetch(img["thumb_1024_url"])))
        im.thumbnail((800, 800))
        return jpeg(im, 80)
    im = Image.open(io.BytesIO(find.fetch(img.get("thumb_2048_url") or img["thumb_1024_url"])))
    return jpeg(crop(im, find.rotation(img), *aim(shot, height, **view), 800), 80)


def full(shot, height, **view):
    """→ (JPEG, candidates.json に書く内容)"""
    img = shot["img"]
    data, pid = find.fetch(img["thumb_original_url"]), img["id"]
    if not data:
        raise RuntimeError(f"{pid} の元の写真を取得できません")
    if find.is_pano(img):
        im = Image.open(io.BytesIO(data))
        bearing, pitch, fov = aim(shot, height, **view)
        out = crop(im, find.rotation(img), bearing, pitch, fov, int(find.clamp(im.width * fov / 360 * 1.2, 1280, 3200)))
        data, (w, h), pid = jpeg(out, 95), out.size, f"{pid}_{round(bearing) % 360}"
    else:
        w, h, fov = img["width"], img["height"], find.fov_of(img)
        front = find.rotation(img)[2]
        bearing, pitch = math.degrees(math.atan2(front[0], front[1])) % 360, math.degrees(math.asin(find.clamp(front[2], -1, 1)))
    return data, {"id": pid, "lat": shot["lat"], "lon": shot["lon"], "alt": img.get("computed_altitude"),
                  "heading": round(bearing, 2), "pitch": round(pitch, 2), "fov": round(fov, 2),
                  "camera_type": "perspective" if find.is_pano(img) else img.get("camera_type"), "captured_at": taken(img),
                  "width": w, "height": h, "sequence": img.get("sequence"), "author": (img.get("creator") or {}).get("username"),
                  "source": "mapillary", "license": "CC BY-SA 4.0", "page": f"https://www.mapillary.com/app/?pKey={img['id']}"}


def taken(img):
    return time.strftime("%Y-%m-%d", time.gmtime(img["captured_at"] / 1000))
