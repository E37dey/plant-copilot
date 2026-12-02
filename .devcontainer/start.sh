#!/usr/bin/env bash
# Starts the demo server inside a GitHub Codespace.
# The server keeps listening on 127.0.0.1; Codespaces forwards the port. The forwarded address is added
# to the names the server answers to (it refuses unknown Host headers).
set -e
cd "$(dirname "$0")/.."
if [ -n "$CODESPACE_NAME" ]; then
  export PLANT_ALLOWED_HOSTS="${CODESPACE_NAME}-8600.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
fi
exec python -m plant_copilot web 8600
