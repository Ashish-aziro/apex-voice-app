"""APEX Voice app backend (standard library only).

- Serves the page in ./docs (also published as-is by GitHub Pages)
- POST /api/session  -> creates an APEX Voice session (tenant + flow keys stay here)
- POST /api/hangup   -> ends a session
- POST /webhook      -> receives APEX Voice events, verifies X-Apex-Signature
- GET  /api/webhook-events -> last webhook events (for the page's log)

Config comes from .env next to this file (see .env.example).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "docs"
MAX_BODY_BYTES = 64 * 1024
WEBHOOK_MAX_AGE_SECONDS = 300
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9.:@\-_]{1,128}$")
SPEEDS = {"slow", "normal", "fast", "faster"}
RECENT_EVENTS: deque = deque(maxlen=200)


def load_env(path: Path) -> dict:
    """Read KEY=VALUE lines from a .env file (no shell expansion)."""
    env: dict = {}
    if not path.exists():
        return env
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def get_config() -> dict:
    file_env = load_env(ROOT / ".env")
    def pick(name: str, default: str = "") -> str:
        return os.environ.get(name) or file_env.get(name) or default
    return {
        "base_url": pick("APEX_VOICE_BASE_URL", "https://apex.aziro.io/voice").rstrip("/"),
        "tenant_key": pick("APEX_VOICE_API_KEY"),
        "flow_url": pick("APEXFLOW_URL"),
        "flow_key": pick("APEXFLOW_API_KEY"),
        "voice": pick("VOICE", "cartesia"),
        "speed": pick("SPEED", "normal"),
        "greeting": pick("GREETING"),
        "public_base_url": pick("PUBLIC_BASE_URL").rstrip("/"),
        "webhook_secret": pick("APEX_WEBHOOK_SECRET"),
        "port": int(pick("PORT", "8790")),
    }


def build_session_payload(config: dict, request: dict) -> dict:
    """Turn the page's request into the body for POST /v1/sessions."""
    apexflow = {"url": config["flow_url"]}
    if config["flow_key"]:
        apexflow["api_key"] = config["flow_key"]
    payload: dict = {"apexflow": apexflow, "voice": config["voice"], "speed": config["speed"]}

    session_id = str(request.get("session_id") or "").strip()
    if session_id:
        if not SESSION_ID_RE.match(session_id):
            raise ValueError("session_id: letters, digits and . : @ - _ only, up to 128 characters")
        payload["session_id"] = session_id

    speed = request.get("speed")
    if speed:
        if speed not in SPEEDS:
            raise ValueError("speed must be slow, normal, fast or faster")
        payload["speed"] = speed

    if config["greeting"]:
        payload["greeting"] = config["greeting"][:300]
    if config["public_base_url"]:
        payload["callback_url"] = config["public_base_url"] + "/webhook"
    return payload


def verify_signature(secret: str, header: str, raw_body: bytes, now: float | None = None) -> bool:
    """Check X-Apex-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">."""
    if not secret or not header:
        return False
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    timestamp, signature = parts.get("t", ""), parts.get("v1", "")
    try:
        age = (now if now is not None else time.time()) - float(timestamp)
    except ValueError:
        return False
    if abs(age) > WEBHOOK_MAX_AGE_SECONDS:
        return False
    message = timestamp.encode() + b"." + raw_body
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature, expected)


def call_voice_api(config: dict, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """Call the APEX Voice API with the tenant key; return (status, json)."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Authorization": f"Bearer {config['tenant_key']}", "Content-Type": "application/json"}
    if method == "POST" and path == "/v1/sessions":
        headers["Idempotency-Key"] = secrets.token_hex(16)
    req = urllib.request.Request(config["base_url"] + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = resp.read().decode() or "{}"
            return resp.status, json.loads(text)
    except urllib.error.HTTPError as err:
        text = err.read().decode() or "{}"
        try:
            return err.code, json.loads(text)
        except json.JSONDecodeError:
            return err.code, {"error": {"code": "upstream_error", "message": text[:300]}}
    except (urllib.error.URLError, TimeoutError) as err:
        return 502, {"error": {"code": "voice_api_unreachable", "message": str(err)}}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_body(self) -> bytes | None:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            self.send_json(413, {"error": {"code": "body_too_large", "message": "Body over 64 KB"}})
            return None
        return self.rfile.read(length) if length else b""

    def read_json(self) -> dict | None:
        raw = self.read_body()
        if raw is None:
            return None
        try:
            parsed = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self.send_json(400, {"error": {"code": "invalid_json", "message": "Body must be JSON"}})
            return None
        return parsed if isinstance(parsed, dict) else {}

    def do_GET(self):
        if self.path == "/api/webhook-events":
            self.send_json(200, {"events": list(RECENT_EVENTS)})
            return
        if self.path == "/api/config":
            config = get_config()
            self.send_json(200, {
                "voice": config["voice"],
                "speed": config["speed"],
                "webhook": bool(config["public_base_url"]),
                "ready": bool(config["tenant_key"] and config["flow_url"]),
            })
            return
        super().do_GET()

    def do_POST(self):
        routes = {"/api/session": self.create_session, "/api/hangup": self.hangup, "/webhook": self.webhook}
        route = routes.get(self.path)
        if route is None:
            self.send_json(404, {"error": {"code": "not_found", "message": "No such route"}})
            return
        route()

    def create_session(self):
        request = self.read_json()
        if request is None:
            return
        config = get_config()
        if not (config["tenant_key"] and config["flow_url"]):
            self.send_json(500, {"error": {"code": "not_configured",
                                           "message": "Set APEX_VOICE_API_KEY and APEXFLOW_URL in .env"}})
            return
        try:
            payload = build_session_payload(config, request)
        except ValueError as err:
            self.send_json(400, {"error": {"code": "invalid_request", "message": str(err)}})
            return
        status, body = call_voice_api(config, "POST", "/v1/sessions", payload)
        if status >= 400:
            self.send_json(status, body)
            return
        # Only what the page needs: never echo keys.
        keep = ("session_token", "session_id", "widget_url", "events_url", "expires_at", "max_call_seconds")
        self.send_json(200, {k: body.get(k) for k in keep})

    def hangup(self):
        request = self.read_json()
        if request is None:
            return
        token = str(request.get("session_token") or "")
        if not re.fullmatch(r"vs_[A-Za-z0-9_\-]+", token):
            self.send_json(400, {"error": {"code": "invalid_token", "message": "Bad session_token"}})
            return
        status, body = call_voice_api(get_config(), "DELETE", f"/v1/sessions/{token}")
        self.send_json(status, body)

    def webhook(self):
        raw = self.read_body()
        if raw is None:
            return
        config = get_config()
        if not verify_signature(config["webhook_secret"], self.headers.get("X-Apex-Signature", ""), raw):
            self.send_json(401, {"error": {"code": "bad_signature", "message": "Signature check failed"}})
            return
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            self.send_json(400, {"error": {"code": "invalid_json", "message": "Body must be JSON"}})
            return
        RECENT_EVENTS.append(event)
        with open(ROOT / "webhook-events.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event) + "\n")
        self.send_json(200, {"ok": True})


def main() -> None:
    config = get_config()
    if not config["tenant_key"] or not config["flow_url"]:
        print("Warning: APEX_VOICE_API_KEY or APEXFLOW_URL missing in .env", file=sys.stderr)
    server = ThreadingHTTPServer(("127.0.0.1", config["port"]), Handler)
    print(f"APEX Voice app on http://localhost:{config['port']}")
    server.serve_forever()


if __name__ == "__main__":
    main()
