import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "5001"))
INSTANCE_ID = os.environ.get("INSTANCE_ID", "product-service-1")
SERVICE_NAME = os.environ.get("SERVICE_NAME", "product-service")
SERVICE_HOST = os.environ.get("SERVICE_HOST", "product-service-1")
WEIGHT = int(os.environ.get("WEIGHT", "1"))
REGISTRY_URL = os.environ.get("REGISTRY_URL", "http://service-registry:8500")

STATE = {
    "healthy": True,
    "slow_ms": 0,
}

PRODUCTS = [
    {"id": 1, "name": "Router Mikrotik RB750Gr3", "price": 950000, "stock": 12},
    {"id": 2, "name": "Switch Gigabit 8-Port", "price": 450000, "stock": 25},
    {"id": 3, "name": "Kabel UTP Cat6 305m", "price": 1250000, "stock": 8},
]
PRODUCTS_LOCK = threading.Lock()


def register_loop():
    payload = json.dumps(
        {
            "service": SERVICE_NAME,
            "host": SERVICE_HOST,
            "port": PORT,
            "weight": WEIGHT,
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
            print(f"[{INSTANCE_ID}] Registry sync error: {exc}", flush=True)
        time.sleep(10)


class ProductHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Served-By", INSTANCE_ID)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _apply_fault_simulation(self) -> bool:
        if STATE["slow_ms"] > 0:
            time.sleep(STATE["slow_ms"] / 1000.0)
        if not STATE["healthy"]:
            self._send_json(
                503,
                {
                    "error": "Backend instance unhealthy (simulated failure)",
                    "instance": INSTANCE_ID,
                },
            )
            return False
        return True

    def do_GET(self):
        if self.path == "/health":
            if STATE["healthy"]:
                self._send_json(
                    200,
                    {"status": "UP", "service": SERVICE_NAME, "instance": INSTANCE_ID},
                )
            else:
                self._send_json(
                    500,
                    {"status": "DOWN", "service": SERVICE_NAME, "instance": INSTANCE_ID},
                )
            return

        if not self._apply_fault_simulation():
            return

        if self.path in ("/products", "/api/products"):
            with PRODUCTS_LOCK:
                items = list(PRODUCTS)
            self._send_json(
                200,
                {
                    "served_by": INSTANCE_ID,
                    "requested_by": self.headers.get("X-Username", "anonymous"),
                    "role": self.headers.get("X-User-Role", "unknown"),
                    "data": items,
                },
            )
            return

        if self.path.startswith("/api/products/") or self.path.startswith("/products/"):
            try:
                pid = int(self.path.rstrip("/").split("/")[-1])
            except ValueError:
                self._send_json(400, {"error": "Invalid product ID"})
                return
            with PRODUCTS_LOCK:
                found = next((p for p in PRODUCTS if p["id"] == pid), None)
            if not found:
                self._send_json(404, {"error": "Product not found", "served_by": INSTANCE_ID})
                return
            self._send_json(200, {"served_by": INSTANCE_ID, "data": found})
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        # Fault injection endpoints for demonstrating Health Check & Circuit Breaker
        if self.path.endswith("/simulate/down"):
            STATE["healthy"] = False
            self._send_json(200, {"instance": INSTANCE_ID, "healthy": False})
            return
        if self.path.endswith("/simulate/up"):
            STATE["healthy"] = True
            STATE["slow_ms"] = 0
            self._send_json(200, {"instance": INSTANCE_ID, "healthy": True, "slow_ms": 0})
            return
        if self.path.endswith("/simulate/slow"):
            STATE["slow_ms"] = 4000
            self._send_json(200, {"instance": INSTANCE_ID, "slow_ms": 4000})
            return

        if not self._apply_fault_simulation():
            return

        if self.path in ("/products", "/api/products"):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            with PRODUCTS_LOCK:
                new_id = max((p["id"] for p in PRODUCTS), default=0) + 1
                product = {
                    "id": new_id,
                    "name": data["name"],
                    "price": data["price"],
                    "stock": data["stock"],
                }
                PRODUCTS.append(product)
            self._send_json(
                201,
                {
                    "message": "Product created",
                    "served_by": INSTANCE_ID,
                    "created_by": self.headers.get("X-Username", "unknown"),
                    "data": product,
                },
            )
            return

        self._send_json(404, {"error": "Not found"})

    def log_message(self, format, *args):
        print(f"[{INSTANCE_ID}] {self.address_string()} - {format % args}", flush=True)


if __name__ == "__main__":
    threading.Thread(target=register_loop, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), ProductHandler)
    print(f"[{INSTANCE_ID}] Listening on port {PORT}", flush=True)
    server.serve_forever()
