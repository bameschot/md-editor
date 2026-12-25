"""For the image's HEALTHCHECK: whether the server in this container answers GET /healthz."""

import sys

from app.server.check import answers
from app.server.config import load

sys.exit(0 if answers(load(sys.argv[1])) else 1)
