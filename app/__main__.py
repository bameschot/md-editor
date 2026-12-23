import sys

# Checked before importing anything else: older Pythons can't even import the server modules.
MIN_PYTHON = (3, 14)
if sys.version_info < MIN_PYTHON:
    sys.stderr.write("docs-editor needs Python %d.%d or newer (this is %s)\n" % (MIN_PYTHON + (sys.version.split()[0],)))
    sys.exit(2)

from .server.cli import main  # noqa: E402

sys.exit(main())
