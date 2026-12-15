"""Plain HTTP application for the two-service exercise. No recovery imports."""

from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

fault = Path("/tmp/shop-fault")


class App(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ready":
            self.send_response(503 if fault.exists() else 200)
        else:
            self.send_response(404)
        self.end_headers()


if __name__ == "__main__":
    fault.unlink(missing_ok=True)
    HTTPServer(("127.0.0.1", 8000), App).serve_forever()
