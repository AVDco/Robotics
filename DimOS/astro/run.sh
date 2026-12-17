#!/bin/bash
# Start only the local read-only module and its viewer.
set -eo pipefail
source /mnt/c/Robotics/DimOS/launch/environment.sh
unset REPLAY_DB SIMULATION RECORD
export REPLAY=false VIEWER=none ZENOH_MULTICAST=false ZENOH_GOSSIP=false
export ZENOH_DOMAIN=astro-local RERUN_ANALYTICS_ENABLED=false
if [[ ${1:-} == --map ]]; then
    shift
    exec python -IBu -m astro_dimos.mapping "$@"
fi
exec python -IBu -m astro_dimos.live "$@"
