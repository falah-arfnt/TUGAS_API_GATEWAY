import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "5003"))
SERVICE_NAME = os.environ.get("SERVICE_NAME", "order-service")
SERVICE_HOST = os.environ.get("SERVICE_HOST", "order-service")
REGISTRY_URL = os.environ.get("REGISTRY_URL", "http://service-registry:8500")

ORDERS = [
    {"id": 101, "product_id": 1, "quantity": 2, "customer": "palah", "status": "PAID"}
]
ORDERS_LOCK = threading.Lock()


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
            print(f"[{SERVICE_NAME}] Registry sync error: {exc}", flush=True)
        time.sleep(10)


class OrderHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Served-By", SERVICE_NAME)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send_json(200, {"status": "UP", "service": SERVICE_NAME})
            return

        if self.path in ("/orders", "/api/orders"):
            username = self.headers.get("X-Username", "anonymous")
            role = self.headers.get("X-User-Role", "user")
            with ORDERS_LOCK:
                if role == "admin":
                    items = list(ORDERS)
                else:
                    items = [o for o in ORDERS if o["customer"] == username]
            self._send_json(
                200,
                {
                    "served_by": SERVICE_NAME,
                    "requested_by": username,
                    "role": role,
                    "data": items,
                },
            )
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        if self.path in ("/orders", "/api/orders"):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            username = self.headers.get("X-Username", "anonymous")
            with ORDERS_LOCK:
                new_id = max((o["id"] for o in ORDERS), default=100) + 1
                order = {
                    "id": new_id,
                    "product_id": data["product_id"],
                    "quantity": data["quantity"],
                    "customer": username,
                    "status": "CREATED",
                }
                ORDERS.append(order)
            self._send_json(201, {"message": "Order created", "data": order})
            return

        self._send_json(404, {"error": "Not found"})

    def log_message(self, format, *args):
        print(f"[{SERVICE_NAME}] {self.address_string()} - {format % args}", flush=True)


if __name__ == "__main__":
    threading.Thread(target=register_loop, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), OrderHandler)
    print(f"[{SERVICE_NAME}] Listening on port {PORT}", flush=True)
    server.serve_forever()
