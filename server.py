"""Local web server for the job application tracker."""

from __future__ import annotations

import json
import mimetypes
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from mail_sync import get_mail_config, load_env, run_sync
from job_store import (
    STATE_LOCK,
    add_manual_job,
    load_state,
    public_state,
    save_state,
)

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
DATA_PATH = ROOT / "data" / "jobs.json"
load_env(str(ROOT / ".env"))

HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8000"))
APP_VERSION = "1.0.0"

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("application/json", ".json")


def mail_settings() -> dict:
    config = get_mail_config()
    return {
        "configured": config["configured"],
        "interval_seconds": config["interval"],
        "account": config["user"],
    }


def state_response() -> dict:
    settings = mail_settings()
    with STATE_LOCK:
        state = load_state(DATA_PATH)
        payload = public_state(
            state,
            mail_configured=settings["configured"],
            interval_seconds=settings["interval_seconds"],
            account=settings["account"],
        )
    payload["meta"]["version"] = APP_VERSION
    return payload


class TrackerHandler(BaseHTTPRequestHandler):
    server_version = "ApplyTrack/1.0"

    def log_message(self, fmt, *args):
        sys.stdout.write("[web] " + (fmt % args) + "\n")
        sys.stdout.flush()

    # ------------------------------------------------------------------ helpers
    def _common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Frame-Options", "SAMEORIGIN")

    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._common_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, data: bytes, content_type: str, cache: str = "no-cache"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self._common_headers()
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise ValueError("Invalid request size.")
        if length > 1_000_000:
            raise ValueError("Request is too large.")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ValueError("Request body must be valid JSON.")
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object.")
        return payload

    def _serve_static(self, raw_path: str):
        parsed = urlparse(raw_path)
        request_path = unquote(parsed.path)
        if request_path in ("", "/"):
            request_path = "/index.html"
        relative = request_path.lstrip("/")
        candidate = (PUBLIC / relative).resolve()
        try:
            candidate.relative_to(PUBLIC.resolve())
        except ValueError:
            self._send_bytes(404, b"Not found", "text/plain; charset=utf-8")
            return
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if not candidate.exists() or not candidate.is_file():
            # A tiny fallback for missing static files. No SPA routes are used.
            if "." not in Path(relative).name:
                candidate = PUBLIC / "index.html"
            else:
                self._send_bytes(404, b"Not found", "text/plain; charset=utf-8")
                return
        content_type = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json", "image/svg+xml"):
            content_type += "; charset=utf-8"
        try:
            data = candidate.read_bytes()
        except OSError:
            self._send_bytes(500, b"Could not read file", "text/plain; charset=utf-8")
            return
        self._send_bytes(200, data, content_type)

    # ------------------------------------------------------------------ routes
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/api/state", "/api/health"):
            try:
                self._send_json(200, state_response())
            except Exception as exc:
                print(f"[web] state error: {type(exc).__name__}: {exc}", flush=True)
                self._send_json(500, {"error": "Could not load tracker data."})
            return
        if parsed.path == "/api/config":
            self._send_json(200, mail_settings())
            return
        self._serve_static(self.path)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/sync":
            result = run_sync(str(DATA_PATH), STATE_LOCK)
            payload = {"result": result, "state": state_response()}
            self._send_json(200, payload)
            return
        if parsed.path == "/api/jobs":
            try:
                body = self._read_json()
                with STATE_LOCK:
                    state = load_state(DATA_PATH)
                    result = add_manual_job(state, body)
                    save_state(state, DATA_PATH)
                self._send_json(201, {"result": result, "state": state_response()})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except Exception as exc:
                print(f"[web] add job error: {type(exc).__name__}: {exc}", flush=True)
                self._send_json(500, {"error": "Could not save the application."})
            return
        self._send_json(404, {"error": "Not found."})

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self._common_headers()
        self.end_headers()


def background_sync_loop():
    """Check Gmail at the configured interval. Pick up .env changes without a restart."""
    time.sleep(3)
    announced = False
    while True:
        settings = mail_settings()
        if not settings["configured"]:
            if announced:
                print("[sync] Gmail auto-sync is off. Waiting for .env credentials.", flush=True)
                announced = False
            time.sleep(5)
            continue
        if not announced:
            print(f"[sync] Gmail auto-sync is on. Checking every {settings['interval_seconds']} seconds.", flush=True)
            announced = True
        try:
            result = run_sync(str(DATA_PATH), STATE_LOCK)
            print(f"[sync] {result.get('message', '')}", flush=True)
        except Exception as exc:
            print(f"[sync] unexpected error: {type(exc).__name__}: {exc}", flush=True)
        time.sleep(settings["interval_seconds"])


def start_background_sync():
    thread = threading.Thread(
        target=background_sync_loop,
        name="gmail-auto-sync",
        daemon=True,
    )
    thread.start()


def main():
    port = PORT
    if len(sys.argv) > 2 and sys.argv[1] == "--port":
        port = int(sys.argv[2])
    # Materialize the seed snapshot before serving so the first page load is fast.
    with STATE_LOCK:
        load_state(DATA_PATH)
    server = ThreadingHTTPServer((HOST, port), TrackerHandler)
    server.daemon_threads = True
    print(f"ApplyTrack is running at http://{HOST}:{port}", flush=True)
    state = state_response()
    print(
        f"Loaded {len(state['jobs'])} applications. Mail snapshot: {state['meta']['lastSyncMessage']}",
        flush=True,
    )
    if "--no-sync" not in sys.argv:
        if not mail_settings()["configured"]:
            print(
                "[sync] Auto-sync is off. Add GMAIL_USER and GMAIL_APP_PASSWORD to .env; the app picks it up without a restart.",
                flush=True,
            )
        start_background_sync()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping ApplyTrack.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
