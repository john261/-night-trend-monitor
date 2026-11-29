"""Loopback-only server for the dashboard and on-demand analysis button."""
import json
import subprocess
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
ANALYZER = ROOT / "scripts" / "update_analysis.py"
PORT = 8765
RUN_LOCK = threading.Lock()


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if urlsplit(self.path).path != "/api/analyze":
            self.send_json(404, {"ok": False, "error": "Unbekannter Endpunkt."})
            return
        if not RUN_LOCK.acquire(blocking=False):
            self.send_json(409, {"ok": False, "error": "Eine Analyse läuft bereits."})
            return
        try:
            result = subprocess.run(
                [sys.executable, str(ANALYZER)], cwd=str(ROOT), capture_output=True,
                text=True, encoding="utf-8", timeout=240,
            )
            if result.returncode:
                detail = (result.stderr or result.stdout or "Unbekannter Fehler").strip()
                self.send_json(502, {"ok": False, "error": detail[-700:]})
                return
            self.send_json(200, {"ok": True, "message": result.stdout.strip()})
        except subprocess.TimeoutExpired:
            self.send_json(504, {"ok": False, "error": "Der Datenabruf dauerte zu lange."})
        finally:
            RUN_LOCK.release()

    def log_message(self, fmt, *args):
        # Keep the hidden local server quiet; analysis failures are recorded by the updater.
        return


if __name__ == "__main__":
    print(f"NIGHT dashboard listening on http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), DashboardHandler).serve_forever()
