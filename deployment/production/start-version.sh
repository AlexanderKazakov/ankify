#!/usr/bin/env bash
# Starts one version of the public server on this machine. The deployment workflow runs
# this script. It can also be run by hand on the machine.
#
#   /opt/ankify/start-version.sh ghcr.io/alexanderkazakov/ankify@sha256:<digest>

set -euo pipefail

image="${1:?The image with its digest is missing}"
if [[ ! "$image" =~ ^[a-z0-9./_-]+@sha256:[0-9a-f]{64}$ ]]; then
    echo "The image must be named with its digest: <name>@sha256:<digest>" >&2
    exit 1
fi

cd "$(dirname "$0")"
export ANKIFY__DEPLOYMENT__IMAGE="$image"
compose=(docker compose --env-file secrets.env)

"${compose[@]}" pull --quiet
# --wait: the command fails when a container does not become healthy.
if ! "${compose[@]}" up --detach --remove-orphans --wait --wait-timeout 180; then
    echo "The new version does not work. Its last log lines:" >&2
    "${compose[@]}" logs --tail 50 ankify >&2
    exit 1
fi
# Caddy does not notice a changed configuration file by itself.
"${compose[@]}" exec --no-TTY caddy caddy reload --config /etc/caddy/Caddyfile

# After a restart of the machine Docker starts the containers by itself. This file is
# for manual commands: docker compose --env-file secrets.env --env-file version.env ...
echo "ANKIFY__DEPLOYMENT__IMAGE=$image" > version.env

# Remove the images of older Ankify versions, so that the disk does not get full. The
# label comes from deployment/Dockerfile, so no other image is touched.
docker image prune --all --force \
    --filter "label=org.opencontainers.image.source=https://github.com/AlexanderKazakov/ankify" \
    > /dev/null
echo "The public server runs $image"
