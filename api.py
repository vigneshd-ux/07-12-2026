import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from database import RateLimitExceeded, cancel_run, get_usage, list_run_steps, start_run


class RunTrailHandler(BaseHTTPRequestHandler):
    def _send_json(self, status, data):
        payload = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/usage":
            user_id = parse_qs(parsed.query).get("user_id", [None])[0]
            self._send_json(200, get_usage(user_id))
            return
        prefix = "/runs/"
        if parsed.path.startswith(prefix) and parsed.path[len(prefix):]:
            run_id = unquote(parsed.path[len(prefix):])
            self._send_json(200, {"run_id": run_id, "steps": list_run_steps(run_id)})
            return
        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/runs":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                run = start_run(str(body["user_id"]), str(body["run_id"]))
            except RateLimitExceeded as error:
                self._send_json(429, {"error": str(error)})
                return
            except (KeyError, ValueError, json.JSONDecodeError) as error:
                self._send_json(400, {"error": str(error) or "Expected user_id and run_id"})
                return
            self._send_json(201, run)
            return
        suffix = "/cancel"
        if path.startswith("/runs/") and path.endswith(suffix):
            run_id = unquote(path[len("/runs/"):-len(suffix)])
            if cancel_run(run_id):
                self._send_json(200, {"run_id": run_id, "status": "cancelled"})
            else:
                self._send_json(404, {"error": "No active run with that run_id"})
            return
        self._send_json(404, {"error": "Not found"})


def serve(host="127.0.0.1", port=8000):
    server = ThreadingHTTPServer((host, port), RunTrailHandler)
    print(f"Audit and usage API listening at http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    serve()
