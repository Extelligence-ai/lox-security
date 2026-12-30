"""Stand-in for Slack, on this machine only: alert_receiver.py ok|hang OUTPUT_FILE"""

import http.server
import sys
import time


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if sys.argv[1] == "hang":
            time.sleep(600)
        with open(sys.argv[2], "a") as f:
            f.write(body + "\n")
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_):
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", 8099), Handler).serve_forever()
