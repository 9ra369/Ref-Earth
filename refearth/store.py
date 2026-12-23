"""写真の保存と、保存先フォルダーの設定（標準ライブラリだけ）"""
import json
import os
import re
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS = os.path.join(ROOT, "settings.json")
LOCK = threading.Lock()


def folder_name(s):
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s)).strip(" .")[:60].strip(" .")
    if not s or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", s):
        s = "_" + s
    return s


def custom_folder():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f).get("folder") or None
    except (OSError, ValueError, AttributeError):
        return None


def folder_info(**extra):
    custom = custom_folder()
    return {"folder": custom or os.path.join(ROOT, "refs"), "custom": bool(custom), **extra}


def set_folder(path):
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump({"folder": path}, f, ensure_ascii=False, indent=1)


def save(data, cand, target):
    """JPEG を <保存先>/<場所の名前>/ に置き、candidates.json に撮影条件と出典を残す → 保存したパス"""
    if not re.fullmatch(r"[\w-]{1,80}", cand["id"], re.A) or data[:2] != b"\xff\xd8":
        raise ValueError("JPEG ではないか、ID が不正です")
    name = folder_name(target["name"])
    folder = os.path.join(folder_info()["folder"], name)
    cand = {**cand, "file": cand["id"] + ".jpg"}
    with LOCK:
        os.makedirs(folder, exist_ok=True)
        index = os.path.join(folder, "candidates.json")
        doc = {"version": 1, "target": target, "candidates": []}
        if os.path.exists(index):
            with open(index, encoding="utf-8") as f:
                doc = json.load(f)
        path = os.path.join(folder, cand["file"])
        with open(path, "wb") as f:
            f.write(data)
        doc["candidates"] = [c for c in doc["candidates"] if c["id"] != cand["id"]] + [cand]
        with open(index + ".tmp", "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(index + ".tmp", index)
    return path
