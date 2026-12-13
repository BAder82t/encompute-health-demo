"""A recording relay between the hospitals and the coordinator.

It stands for the network: every request a hospital's `encompute aggregate
join` process sends goes through it unchanged to the coordinator, and its
body is appended to a log file. The demo then reads that log to show
exactly what the coordinator received from each hospital. It changes
nothing in the protocol; it only records.

    python -I wire.py LISTEN_PORT UPSTREAM_PORT LOG_FILE
"""

import http.client
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN, UPSTREAM, LOG = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
LOCK = threading.Lock()
HOP = {"connection", "keep-alive", "transfer-encoding", "host", "content-length"}


class Relay(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # quiet
        pass

    def _forward(self) -> None:
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        if body:
            with LOCK, open(LOG, "a") as f:
                f.write(json.dumps({"method": self.command, "path": self.path,
                                    "body": body.decode("utf-8", "replace")}) + "\n")
        conn = http.client.HTTPConnection("127.0.0.1", UPSTREAM, timeout=900)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        conn.request(self.command, self.path, body=body or None, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        self.send_response(resp.status)
        for k, v in resp.getheaders():
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        conn.close()

    do_GET = do_POST = do_PUT = _forward


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        pass  # a party closing a kept-alive connection is not an error


if __name__ == "__main__":
    Server(("127.0.0.1", LISTEN), Relay).serve_forever()
