"""
RefEarth のローカルサーバー（標準ライブラリだけで動く）

    python server.py            → ブラウザで http://127.0.0.1:8137/ が開く

  - Mapillary のトークンは環境変数 MAPILLARY_TOKEN から読み、ページに渡す
  - 保存した写真は <保存先>/<場所の名前>/ に入り、candidates.json に撮影条件と出典が残る
  - 保存先は画面の「設定」で選ぶ（settings.json に覚える）。選ばなければ refs/
"""
import json
import os
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from refearth import store
from refearth.store import folder_info, set_folder

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = 8137
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
MAX_BYTES = 80_000_000
DIALOG = threading.Lock()
PICKER = """
import sys, tkinter as tk
from tkinter import filedialog
if sys.platform == "win32":
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
w = tk.Tk(); w.withdraw(); w.attributes("-topmost", True); w.focus_force()
p = filedialog.askdirectory(parent=w, title="RefEarth の保存先", initialdir=sys.argv[1])
sys.stdout.buffer.write((p or "").encode("utf-8"))
"""


def pick_folder():
    """OS のフォルダー選択を開く。やめたときは空文字"""
    start = folder_info()["folder"]
    r = subprocess.run([sys.executable, "-c", PICKER, start if os.path.isdir(start) else ROOT], capture_output=True)
    if r.returncode:
        raise OSError("フォルダーを選ぶ画面を開けません")
    path = r.stdout.decode("utf-8")
    return os.path.normpath(path) if path else ""


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=os.path.join(ROOT, "web"), **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def reply(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local(self):   # ほかのサイトのページから、トークンを読んだり書き込んだりできないようにする
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in HOSTS and (origin is None or origin.split("//")[-1] in HOSTS)

    def do_GET(self):
        if not self.local():
            return self.reply(403, {"error": "forbidden"})
        if self.path == "/config.json":
            return self.reply(200, folder_info(token=os.environ.get("MAPILLARY_TOKEN", "")))
        super().do_GET()

    def change_folder(self, action):
        if action not in ("pick", "reset"):
            return self.reply(400, {"error": "bad request"})
        if not DIALOG.acquire(blocking=False):
            return self.reply(409, {"error": "フォルダーを選ぶ画面がすでに開いています"})
        try:
            path = pick_folder() if action == "pick" else None
            if path != "":
                set_folder(path)
            self.reply(200, folder_info(changed=path != ""))
        except OSError as e:
            self.reply(500, {"error": str(e)})
        finally:
            DIALOG.release()

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if not self.local() or not self.headers.get("X-Meta"):
            self.close_connection = True
            return self.reply(403, {"error": "forbidden"})
        if self.path == "/folder":
            return self.change_folder(self.headers["X-Meta"])
        if self.path != "/save" or not 0 < size <= MAX_BYTES:
            self.close_connection = True
            return self.reply(400, {"error": "bad request"})
        try:
            data = self.rfile.read(size)
            meta = json.loads(urllib.parse.unquote(self.headers["X-Meta"]))
            path = store.save(data, meta["candidate"], meta["target"])
            if not folder_info()["custom"]:
                path = os.path.relpath(path, store.ROOT).replace("\\", "/")
            self.reply(200, {"path": path})
        except (KeyError, TypeError, ValueError, OSError) as e:
            self.reply(500, {"error": str(e)})


class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"   # Windows では True だと同じポートに二重に起動できてしまう


if __name__ == "__main__":
    for out in (sys.stdout, sys.stderr):   # 出力先が UTF-8 でなくても日本語で落ちないように
        out.reconfigure(encoding="utf-8", errors="replace")
    url = f"http://127.0.0.1:{PORT}/"
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        sys.exit(f"ポート {PORT} は使用中です。もう起動していれば {url} を開いてください。")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.4, webbrowser.open, [url]).start()
    print(f"{url}  （Ctrl+C で終了）", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
