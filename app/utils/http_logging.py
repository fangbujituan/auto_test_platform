"""Keep development-server access logs from duplicating sensitive raw URLs."""
from werkzeug.serving import WSGIRequestHandler


class SafeRequestHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        # The application already records a redacted route and request duration.
        self.log("info", "%s %s %s", self.command, code, size)
