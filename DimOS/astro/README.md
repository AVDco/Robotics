# Astro A2-W live monitor

## Garage mapping

With Astro connected over Ethernet, open **DimOS → 6 — Astro A2-W mapping**
or run `astro-map` in the DimOS terminal. In Ubuntu-22.04:

```bash
bash /mnt/c/Robotics/DimOS/astro/run.sh --map
```

Look for **DimOS / Garage map · Astro A2-W** and **LIVE**. Orange is Astro
and its heading, purple is the start, green is the measured path and cyan
is the latest projected scan. White cells are occupied, blue-grey cells
are observed free space and dark cells are unknown. The lower-right 3D
panel shows the separate local JT128 clouds, front cyan and rear amber.
If you scrub the timeline, resume **Following** to return to live data.

Astro's onboard SLAM produces the grid. DimOS module `astro-dimos.unitree-a2w-map`
reads `/slam` on PC2 port 8098 and `/room` on 8099 without SSH. It sends
`global_map` (`OccupancyGrid`), `map_pose` (`PoseStamped`), `map_scan` and the
two local `PointCloud2` streams through the laptop's isolated Zenoh session.
The DimOS inputs feed local export and Rerun on loopback port 19880. This
view is read-only. No robot service or map is reset by opening a viewer.

Each run creates `C:\Robotics\DimOS\maps\garage-YYYYMMDD-HHMMSS`. Keep
`latest.yaml` with the `map-NNNN.pgm` it references. Each changed grid
also has its own `.yaml` and `.pgm` pair. `path.csv` contains timestamps,
segment numbers, map X/Y in metres and heading in radians. A gap or large
position correction starts a new segment. Close the mapping viewer to end
local capture. Reopening it starts a new local path on the current onboard
map. For a previously captured starting pose, `--map --corner-1 FILE` takes
a `/slam` JSON snapshot **from the same onboard mapping session**.

The grid typically refreshes every 10 seconds. If a scan, pose or odometry
expires after one second, or the grid after 15 seconds, **WAITING** replaces
**LIVE**, the live marker and scan disappear and the previous grid remains
visible as history. The pose can drift and the scan overlay uses approximate
timing. Check wall alignment on returning to the starting spot; a 5 cm cell
size is not a measurement accuracy or a clearance guarantee.

## Live sensor dashboard

On LEGION_A, connect Astro over Ethernet and double-click **DimOS** on the
desktop. Choose **5 — Astro A2-W live**. Enter the PC2 password in the separate
Windows OpenSSH console and leave it open. Rerun opens automatically when
sensor data arrives. Close that viewer or press **Ctrl+C** in the monitor
terminal to disconnect. Only one live session can run at a time.

There is also a shortcut under `00 - Start Here\software\DimOS`. From the
DimOS terminal, run `astro-live`. From a regular Ubuntu-22.04 WSL shell:

```bash
bash /mnt/c/Robotics/DimOS/astro/run.sh
# A short live check without opening Rerun:
bash /mnt/c/Robotics/DimOS/astro/run.sh --headless --seconds 15
```

The monitor uses live input only. The Go2 demo and the wrapper's default
synthetic replay remain separate. No drive, voice, camera reset, gimbal
control, tracking or serial-port commands are sent. A gimbal already tracking
on PC2 may continue to move independently.

## What the viewer shows

| DimOS output | Live source and interpretation |
| --- | --- |
| `astro_state`, `position`, `velocity` | `astro_a2w` on PC2 `eth0`, domain 0, `rt/lf/sportmodestate`. State includes PC2 receipt age, mode and error code. Position is raw odometry and can drift. |
| `odom` | `Odometry` from a fresh position, velocity, valid IMU orientation (WXYZ to XYZW) and gyroscope in the same packet. No substitute orientation. |
| `color_image`, `depth_image` | One D455 shared capture, 640×480 on the current PC2 service. The monitor samples about 6 pairs/s. Depth is aligned to color and scaled to meters. Zero means missing depth. The 0.2–5 m range is for display. |
| `lidar_front`, `lidar_rear` | The dashboard's `/room` point clouds, cyan front (.20) and amber rear (.21). Both are already in front LiDAR coordinates (+X forward, +Y left, +Z up). These are sampled local returns, not a persistent map or a clearance estimate. |
| `gimbal_status` | GET `/gimbal`: live pan, tilt, tracking mode and pause state. |
| `microphone` | `AudioEvent` from the built-in PCM multicast on PC2. Only RMS level in dBFS goes to Rerun. Hollyland USB presence/open state is checked separately without taking over its capture device. |

The D455, LiDAR and odometry frames are separate. An expired image or cloud
is cleared; charts contain recent history. `--` in the console means no fresh
value for that stream. Counts show deliveries at the **DimOS inputs**, not
the sensors' raw rates. DDS age is time since receipt on PC2, not end-to-end
latency. The bridge also discards delayed packets using elapsed monotonic time.

## Local installation

The Python 3.12 DimOS environment loads this directory as an editable,
external plugin (`dimos list` → `astro-dimos.unitree-a2w`). `run.sh` starts
the same `AstroA2W` module directly, connects the ten outputs to DimOS inputs
over isolated local Zenoh, and opens the Windows Rerun viewer through a
loopback proxy on port **19879**. History is held in bounded memory.

The source depends on the adjacent `astro_a2w` and `unitree_sdk2_python`
checkouts, Ubuntu's Python 3.10 with CycloneDDS, native Windows `python.exe`
and OpenSSH, and the known PC2 host key. The SDK dependencies and reader
are sent in memory over SSH to `unitree@192.168.124.162`. No installation
on PC2 is required. `/tmp/astrodog_d455_frames.sock` is the existing camera
owner's socket. The other read-only endpoints are on PC2 port 8099.

If the local DimOS environment is rebuilt, reinstall the editable plugin
and run its offline checks in Ubuntu-22.04:

```bash
source /mnt/c/Robotics/DimOS/launch/environment.sh
uv pip install --python "$VIRTUAL_ENV/bin/python" --offline --no-build-isolation \
  --no-deps -e "$DIMOS_WINDOWS/astro"
uv pip check --python "$VIRTUAL_ENV/bin/python"
ZENOH_MULTICAST=false ZENOH_GOSSIP=false python -IB -m unittest discover \
  -s "$DIMOS_WINDOWS/astro/tests" -v
```

For troubleshooting, see `~/Robotics/DimOS/logs/astro-live.log` for session
counts, `astro-viewer.log` for the GUI and `astro-server.log` for the local
proxy. Occasional dashboard timeouts retry automatically. If the camera or
LiDAR is missing, check the existing `http://192.168.124.162:8099/` dashboard.
The monitor never starts a second USB or LiDAR receiver.
For mapping, the corresponding logs are `astro-map.log`, `astro-map-viewer.log`
and `astro-map-server.log`.
