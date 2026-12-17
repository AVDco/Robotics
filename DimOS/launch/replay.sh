#!/bin/bash
# Replay a local Go2 recording once. No robot address or operator input.
set -eo pipefail
source /mnt/c/Robotics/DimOS/launch/environment.sh
exec 9>state/replay.lock
flock -n 9 || { echo "A replay is already running. Check the other DimOS window."; exit 1; }
export REPLAY=true REPLAY_DB="$DIMOS_LOCAL/data/go2_short.db"
[[ -s "$REPLAY_DB" ]] || { echo "Missing recording: $REPLAY_DB"; exit 1; }
echo "DimOS | Unitree Go2 recording | 60 seconds | Ctrl+C stops playback"
echo "Offline example: the camera, LiDAR and odometry are recorded data."

viewer=(--viewer none)
options=()
if [[ ${1:-} != headless ]]; then
    # Keep Rerun on loopback. Use the Windows GPU viewer instead of WSLg.
    url=rerun+http://127.0.0.1:19877/proxy
    # Run the binary directly so cleanup owns the listening process.
    : >logs/replay-server.log
    "$VIRTUAL_ENV/lib/python3.12/site-packages/rerun_sdk/rerun_cli/rerun" \
        --bind 127.0.0.1 --port 19877 --serve-grpc --server-memory-limit 1GiB \
        >>logs/replay-server.log 2>&1 &
    server=$!
    cleanup() {
        kill "$server" 2>/dev/null || :
        wait "$server" 2>/dev/null || :
    }
    trap cleanup EXIT
    for _ in {1..100}; do
        grep -q 'Listening for gRPC connections' logs/replay-server.log && break
        kill -0 "$server" 2>/dev/null || break
        sleep 0.1
    done
    if ! grep -q 'Listening for gRPC connections' logs/replay-server.log || ! kill -0 "$server" 2>/dev/null; then
        cat logs/replay-server.log
        echo "Viewer unavailable. Run 'go2-demo headless' in the DimOS terminal."
        exit 1
    fi
    "$DIMOS_WINDOWS/launch/viewer/rerun.exe" --connect "$url" --memory-limit 2GiB \
        --expect-data-soon --hide-welcome-screen 9>&- </dev/null >logs/replay-viewer.log 2>&1 &
    viewer=(--viewer rerun)
    options=(--rerun-open none --rerunbridgemodule.connect-url "$url" --rerunwebsocketserver.port 19878)
fi
demo=(dimos "${viewer[@]}" --listen-host 127.0.0.1 --replay --replay-db "$REPLAY_DB"
      run unitree-go2 --go2connection.replay-exit true "${options[@]}")
if [[ ${1:-} == headless ]]; then
    "${demo[@]}" 2>&1 | tee logs/replay.log
else
    echo "Opening Rerun Viewer on Windows. The map builds as the recording plays."
    echo "Playback stops automatically. Close the viewer when done reviewing the data."
    if ! "${demo[@]}" >logs/replay.log 2>&1; then
        tail -24 logs/replay.log
        echo "See $DIMOS_LOCAL/logs/replay.log for details."
        exit 1
    fi
fi
echo "Replay complete."
