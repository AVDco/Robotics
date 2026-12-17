# Shared setup for this DimOS installation only. Source from Ubuntu-22.04.
export DIMOS_LOCAL="$HOME/Robotics/DimOS"
export DIMOS_WINDOWS=/mnt/c/Robotics/DimOS
if [[ ! -x "$DIMOS_LOCAL/.venv/bin/dimos" ]]; then
    echo "DimOS runtime missing in $DIMOS_LOCAL/.venv" >&2
    return 1
fi
unset PYTHONHOME PYTHONPATH ROBOT_IP ROBOT_IPS ZENOH_CONNECT
export PYTHONNOUSERSITE=1
export XDG_CACHE_HOME="$DIMOS_LOCAL/cache" XDG_STATE_HOME="$DIMOS_LOCAL/state"
export XDG_CONFIG_HOME="$DIMOS_LOCAL/config" XDG_DATA_HOME="$DIMOS_LOCAL/data"
export UV_CACHE_DIR="$DIMOS_LOCAL/cache/uv" UV_PYTHON_INSTALL_DIR="$DIMOS_LOCAL/python"
export HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1
export ZENOH_SCOUTING=false ZENOH_INTERFACE=lo ZENOH_DOMAIN=robotics-local
export LISTEN_HOST=127.0.0.1
export PATH="$DIMOS_LOCAL/tools/bin:$PATH"
source "$DIMOS_LOCAL/.venv/bin/activate"
# Load the CUDA 12 libraries in this environment even when ONNX runs before Torch.
for lib in "$VIRTUAL_ENV"/lib/python3.12/site-packages/nvidia/*/lib; do
    [[ -d "$lib" && ":${LD_LIBRARY_PATH:-}:" != *":$lib:"* ]] || continue
    export LD_LIBRARY_PATH="$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
done
unset lib
cd "$DIMOS_LOCAL" || return 1
