import base64
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "4000"))
SERVICE_NAME = os.environ.get("SERVICE_NAME", "auth-service")
SERVICE_HOST = os.environ.get("SERVICE_HOST", "auth-service")
REGISTRY_URL = os.environ.get("REGISTRY_URL", "http://service-registry:8500")
JWT_SECRET = os.environ.get("JWT_SECRET", "dabd-api-gateway-secret-key-2026")
TOKEN_TTL_SEC = int(os.environ.get("TOKEN_TTL_SEC", "3600"))

USERS = {
    "admin": {"password": "admin123", "id": "u-001", "role": "admin"},
    "palah": {"password": "user123", "id": "u-002", "role": "user"},
}

API_KEYS = {
    "ak-admin-secret-001": {"username": "admin-key", "id": "k-001", "role": "admin"},
    "ak-user-secret-002": {"username": "user-key", "id": "k-002", "role": "user"},
}


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(data: str) -> bytes:
    padding = "=" * ((4 - len(data) % 4) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_jwt(payload: dict) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    h_b64 = b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{b64url_encode(sig)}"


def verify_jwt(token: str):
    parts = token.split(".")
    if len(parts) != 3:
        return None, "Malformed JWT token"
    h_b64, p_b64, s_b64 = parts
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(
        JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    try:
        actual_sig = b64url_decode(s_b64)
    except Exception:
        return None, "Invalid JWT signature encoding"

    if not hmac.compare_digest(expected_sig, actual_sig):
        return None, "Invalid JWT signature"

    try:
        payload = json.loads(b64url_decode(p_b64).decode("utf-8"))
    except Exception:
        return None, "Invalid JWT payload"

    if payload.get("exp", 0) < int(time.time()):
        return None, "JWT token expired"

    return payload, None


def is_authorized(role: str, method: str, uri: str) -> bool:
    """Role-Based Access Control (Authorization)."""
    method = (method or "GET").upper()
    uri = uri or "/"

    if uri.startswith("/api/products"):
        if method in ("GET", "HEAD", "OPTIONS"):
            return role in ("admin", "user")
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            return role == "admin"
        return False

    if uri.startswith("/api/orders"):
        if method in ("GET", "POST"):
            return role in ("admin", "user")
        if method in ("PUT", "PATCH", "DELETE"):
            return role == "admin"
        return False

    return role in ("admin", "user")


def register_loop():
    payload = json.dumps(
        {
            "service": SERVICE_NAME,
            "host": SERVICE_HOST,
            "port": PORT,
            "weight": 1,
            "health_path": "/health",
        }
    ).encode("utf-8")
    while True:
        try:
            req = urllib.request.Request(
                f"{REGISTRY_URL}/register",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=2):
                pass
        except Exception as exc:
            print(f"[auth-service] Registry sync error: {exc}", flush=True)
        time.sleep(10)


class AuthHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict, extra_headers: dict = None):
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send_json(200, {"status": "UP", "service": SERVICE_NAME})
            return

        if self.path == "/verify":
            auth_header = self.headers.get("Authorization", "")
            api_key = self.headers.get("X-API-Key", "")
            orig_method = self.headers.get("X-Original-Method", "GET")
            orig_uri = self.headers.get("X-Original-URI", "/")

            identity = None
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()
                payload, err = verify_jwt(token)
                if err:
                    self._send_json(401, {"error": "Unauthorized", "detail": err})
                    return
                identity = {
                    "id": payload["sub"],
                    "username": payload["username"],
                    "role": payload["role"],
                }
            elif api_key:
                identity = API_KEYS.get(api_key)
                if not identity:
                    self._send_json(
                        401, {"error": "Unauthorized", "detail": "Invalid API Key"}
                    )
                    return
            else:
                self._send_json(
                    401,
                    {
                        "error": "Unauthorized",
                        "detail": "Missing Bearer JWT token or X-API-Key header",
                    },
                )
                return

            # Authorization (RBAC check)
            if not is_authorized(identity["role"], orig_method, orig_uri):
                self._send_json(
                    403,
                    {
                        "error": "Forbidden",
                        "detail": f"Role '{identity['role']}' is not allowed to {orig_method} {orig_uri}",
                    },
                )
                return

            self._send_json(
                200,
                {"authenticated": True, "authorized": True, "user": identity},
                extra_headers={
                    "X-User-Id": identity["id"],
                    "X-Username": identity["username"],
                    "X-User-Role": identity["role"],
                },
            )
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        if self.path in ("/login", "/api/auth/login"):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            username = data.get("username", "")
            password = data.get("password", "")
            user = USERS.get(username)
            if not user or user["password"] != password:
                self._send_json(
                    401, {"error": "Unauthorized", "detail": "Invalid credentials"}
                )
                return

            now = int(time.time())
            token = create_jwt(
                {
                    "sub": user["id"],
                    "username": username,
                    "role": user["role"],
                    "iat": now,
                    "exp": now + TOKEN_TTL_SEC,
                }
            )
            self._send_json(
                200,
                {
                    "access_token": token,
                    "token_type": "Bearer",
                    "expires_in": TOKEN_TTL_SEC,
                    "role": user["role"],
                },
            )
            return

        self._send_json(404, {"error": "Not found"})

    def log_message(self, format, *args):
        print(f"[{SERVICE_NAME}] {self.address_string()} - {format % args}", flush=True)


if __name__ == "__main__":
    threading.Thread(target=register_loop, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), AuthHandler)
    print(f"[{SERVICE_NAME}] Listening on port {PORT}", flush=True)
    server.serve_forever()
