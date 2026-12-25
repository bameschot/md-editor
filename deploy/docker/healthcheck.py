"""For the image's HEALTHCHECK: whether the server in this container answers GET /healthz."""

import http.client
import ssl
import sys

from app.server.config import load

cfg = load(sys.argv[1])
host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(cfg.bind, cfg.bind)
if cfg.tls:
    # Its own server on its own machine, and only whether it is up: the certificate is for another name.
    conn = http.client.HTTPSConnection(host, cfg.port, timeout=8, context=ssl._create_unverified_context())
else:
    conn = http.client.HTTPConnection(host, cfg.port, timeout=8)
conn.request("GET", "/healthz")
sys.exit(0 if conn.getresponse().status == 200 else 1)
