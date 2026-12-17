"""Windows Rerun layout for the local Astro monitor. No recording file."""

from contextlib import contextmanager
import math
from pathlib import Path
import subprocess
import sysconfig
import time

import numpy as np
import rerun as rr
import rerun.blueprint as bp

from .source import HERE, RUNTIME

LOGS = RUNTIME / "logs"
PORT = 19879
URL = f"rerun+http://127.0.0.1:{PORT}/proxy"
FRONT = [60, 223, 221]
REAR = [255, 166, 83]
AXES = (("X", FRONT), ("Y", REAR), ("Z", [178, 147, 255]))


def lidar_view() -> bp.Spatial3DView:
    return bp.Spatial3DView(
        origin="/lidar", name="JT128  /  Front · cyan     Rear · amber     +X forward",
        eye_controls=bp.EyeControls3D(kind="Orbital", position=[-5, -4, 6],
                                     look_target=[0, 0, 0], eye_up=[0, 0, 1]))


def layout() -> bp.Blueprint:
    history = bp.VisibleTimeRange(
        "live", start=bp.TimeRangeBoundary.cursor_relative(seconds=-15),
        end=bp.TimeRangeBoundary.cursor_relative(seconds=0))
    return bp.Blueprint(
        bp.Horizontal(
            bp.Vertical(
                bp.Horizontal(
                    bp.Spatial2DView(origin="/camera/color", name="D455  /  Color"),
                    bp.Spatial2DView(origin="/camera/depth", name="Aligned depth  /  0.2 – 5 m")),
                lidar_view(),
                row_shares=[.47, .53]),
            bp.Vertical(
                bp.TextDocumentView(origin="/status", name="Astro A2-W  /  Sensor status"),
                bp.TimeSeriesView(origin="/velocity", name="Reported velocity  /  XYZ",
                                  time_ranges=[history]),
                bp.TimeSeriesView(origin="/mic", name="Built-in microphone  /  dBFS",
                                  axis_y=bp.ScalarAxis(range=[-96, 0]), time_ranges=[history]),
                row_shares=[.52, .25, .23]),
            column_shares=[.69, .31]),
        bp.TimePanel(timeline="live", play_state="Following", expanded=False),
        collapse_panels=True, auto_views=False, auto_layout=False)


def lidar_markers() -> None:
    rr.log("lidar", rr.ViewCoordinates.FLU, static=True)
    rr.log("lidar/origins", rr.Points3D([[0, 0, 0], [-.618, 0, .006]],
           colors=[FRONT, REAR], radii=.065, labels=["Front", "Rear"]), static=True)
    rr.log("lidar/forward", rr.Arrows3D(vectors=[[.65, 0, 0]], colors=[245, 250, 255],
           radii=.016), static=True)


def initialize() -> None:
    rr.send_blueprint(layout())
    lidar_markers()
    for axis, color in AXES:
        rr.log(f"velocity/{axis}", rr.SeriesLines(colors=color, names=axis), static=True)
    rr.log("mic/rms", rr.SeriesLines(colors=FRONT, names="RMS"), static=True)


@contextmanager
def viewer(*, setup=initialize, port: int = PORT, title: str = "Astro A2-W | DimOS",
           prefix: str = "astro"):
    """Keep the gRPC proxy in WSL on loopback; render on the Windows GPU."""
    binary = Path(sysconfig.get_path("purelib")) / "rerun_sdk/rerun_cli/rerun"
    windows = HERE.parents[1] / "launch/viewer/rerun.exe"
    url = f"rerun+http://127.0.0.1:{port}/proxy"
    server_log = LOGS / f"{prefix}-server.log"
    with server_log.open("w") as log, (LOGS / f"{prefix}-viewer.log").open("w") as gui:
        server = subprocess.Popen(
            [binary, "--bind", "127.0.0.1", "--port", str(port), "--serve-grpc",
             "--server-memory-limit", "256MiB"], stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 10
            while "Listening for gRPC connections" not in server_log.read_text():
                if server.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"Rerun proxy failed. See {server_log}")
                time.sleep(.05)
            rr.init(title, strict=True)
            rr.connect_grpc(url)
            setup()
            win = subprocess.Popen([windows, "--connect", url, "--memory-limit", "1GiB",
                                    "--expect-data-soon", "--hide-welcome-screen"],
                                   stdin=subprocess.DEVNULL, stdout=gui, stderr=subprocess.STDOUT)
            yield win, server
        finally:
            rr.disconnect()
            server.terminate()
            server.wait(timeout=5)


PATHS = {"color_image": "camera/color", "depth_image": "camera/depth",
         "lidar_front": "lidar/front", "lidar_rear": "lidar/rear"}


def level(audio) -> float:
    rms = np.sqrt(np.mean(np.square(audio.to_float32().data)))
    return max(-96.0, 20 * math.log10(max(float(rms), 1e-6)))


def render(name: str, value) -> None:
    if name == "color_image":
        rgb = np.ascontiguousarray(value.data[:, :, ::-1])
        rr.log(PATHS[name], rr.Image(rgb).compress(jpeg_quality=87))
    elif name == "depth_image":
        rr.log(PATHS[name], rr.DepthImage(value.data, meter=1, depth_range=[.2, 5],
                                         colormap=rr.components.Colormap.Turbo))
    elif name in ("lidar_front", "lidar_rear"):
        color = FRONT if name == "lidar_front" else REAR
        rr.log(PATHS[name], rr.Points3D(value.points_f32(), colors=color, radii=rr.Radius.ui_points(1.6)))
    elif name == "microphone":
        rr.log("mic/rms", rr.Scalars(level(value)))
    elif name == "velocity":
        for (axis, _), speed in zip(AXES, value.as_tuple, strict=True):
            rr.log(f"velocity/{axis}", rr.Scalars(speed))


def status(current: dict, elapsed: float, disconnected: bool = False) -> str:
    if disconnected:
        return "## Disconnected\n\nLive input stopped. Timeline data is historical."
    state = current.get("astro_state")
    lines = [f"**READ ONLY**  ·  {int(elapsed)//60:02d}:{int(elapsed)%60:02d}"]
    if state:
        mode = state["mode_name"] or state["mode"]
        lines.append(f"**{mode}**  ·  Error code {state['error_code']}  ·  DDS age {state['age_s']*1000:.0f} ms")
    else:
        lines.append("**Waiting for fresh robot state**")
    if state and state["position"] is not None:
        xyz = "  /  ".join(f"{v:+.2f}" for v in state["position"])
        lines.append(f"Position XYZ  `{xyz}`")
    lines.append("Odometry  ·  " + ("live" if "odom" in current else "unavailable"))
    color, depth = current.get("color_image"), current.get("depth_image")
    if color is not None and depth is not None and color.ts == depth.ts:
        valid = np.count_nonzero(depth.data) / depth.data.size
        lines.append(f"**D455**  ·  {color.width} × {color.height}  ·  {valid:.0%} nonzero depth")
    else:
        lines.append("**D455**  ·  waiting for a fresh RGB-D pair")
    for name in ("front", "rear"):
        cloud = current.get(f"lidar_{name}")
        text = f"{len(cloud.points_f32()):,} points" if cloud is not None else "unavailable"
        lines.append(f"**{name.title()} JT128**  ·  {text}")
    g = current.get("gimbal_status")
    if g:
        mode = "paused" if g["paused"] else g["mode"]
        lines.append(f"**Gimbal**  ·  {mode}  ·  {g['pan_deg']:+.1f}° pan  /  {g['tilt_deg']:+.1f}° tilt")
    else:
        lines.append("**Gimbal**  ·  unavailable")
    audio = current.get("microphone")
    sound = f"{level(audio):.0f} dBFS" if audio is not None else "no signal"
    lines.append(f"**Mic**  ·  {sound}  /  Hollyland {(state or {}).get('hollyland', 'unknown')}")
    return "\n\n".join(lines)
