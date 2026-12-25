# The docs editor's server, ready to deploy: see docs/getting-started/run-with-docker.md, and
# deploy/docker/ for a compose file and a configuration to start from.
#
#   docker build -t docs-editor .
#
# It runs as a user of its own (10001) and writes to /data only, so the rest may be read-only.
FROM python:3.14-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates git tini \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 docs-editor \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /data --shell /usr/sbin/nologin docs-editor \
 && install -d -o docs-editor -g docs-editor -m 700 /data

WORKDIR /opt/docs-editor
COPY app app
COPY deploy/docker/healthcheck.py healthcheck.py
RUN python -m compileall -q app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

USER 10001:10001
VOLUME /data
EXPOSE 8443
# On stop the server commits what is waiting first: give it time (docker stop -t 180).
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --start-interval=2s CMD ["python", "healthcheck.py", "/config/docs-editor.toml"]
ENTRYPOINT ["tini", "--", "python", "-m", "app"]
CMD ["serve", "-c", "/config/docs-editor.toml"]
