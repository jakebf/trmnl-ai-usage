# The meter as a one-off container. Codex's app server, the primary source of Codex rate
# limits, needs the Codex CLI; Python's HTTPS calls need the system CA bundle.
FROM node:24-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g @openai/codex@0.178.0 && npm cache clean --force
COPY usage_meter.py /usr/local/bin/usage_meter.py
ENTRYPOINT [ "python3", "/usr/local/bin/usage_meter.py" ]
