"""Live DimOS garage map, local map export and Windows Rerun display."""

import argparse
from collections import Counter
from contextlib import ExitStack
import csv
from datetime import datetime
import fcntl
import json
import math
from pathlib import Path
import time

from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
from dimos.msgs.nav_msgs.OccupancyGrid import OccupancyGrid
import numpy as np
import rerun as rr
import rerun.blueprint as bp

from . import view
from .live import Monitor
from .slam import AstroSlam, pose_from_tf
from .source import HERE, RUNTIME

MAPS = HERE.parents[1] / "maps"
PORT = 19880
TITLE = "Astro A2-W | DimOS Garage"
TRACK = [99, 246, 156]
ROBOT = [255, 151, 46]
START = [207, 151, 255]
SCANS = [37, 211, 250]
WALL = [237, 241, 250]
UNKNOWN = [16, 24, 36]
FLOOR = [68, 88, 111]


def initialize() -> None:
    rr.send_blueprint(bp.Blueprint(
        bp.Horizontal(
            bp.Spatial2DView(origin="/garage", name="DimOS  /  Garage map     ·     Astro A2-W",
                             background=UNKNOWN),
            bp.Vertical(bp.TextDocumentView(origin="/status", name="Astro A2-W  /  Mapping"),
                        view.lidar_view(), row_shares=[.47, .53]),
            column_shares=[.65, .35]),
        bp.TimePanel(timeline="live", play_state="Following", expanded=False),
        collapse_panels=True, auto_views=False, auto_layout=False))
    view.lidar_markers()


def pixels(grid: OccupancyGrid, xy) -> np.ndarray:
    """Reproject from metres every time the grid grows or its origin changes."""
    origin = grid.origin
    c, s = math.cos(origin.yaw), math.sin(origin.yaw)
    offset = np.asarray(xy) - [origin.x, origin.y]
    return offset @ np.array([[c, s], [s, -c]]) / grid.resolution + [0, grid.height]


def atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)


def save_grid(folder: Path, grid: OccupancyGrid, revision: int) -> None:
    """Keep immutable ROS trinary map pairs. Commit latest.yaml last."""
    stem = f"map-{revision:04d}"
    origin = grid.origin
    rows = np.flipud(grid.grid)
    image = np.where(rows < 0, 205, np.where(rows == 0, 254, 0)).astype(np.uint8)
    pgm = f"P5\n{grid.width} {grid.height}\n255\n".encode() + image.tobytes()
    yaml = (f"image: {stem}.pgm\nmode: trinary\nresolution: {grid.resolution}\n"
            f"origin: [{origin.x}, {origin.y}, {origin.yaw}]\n"
            "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n").encode()
    atomic_write(folder / f"{stem}.pgm", pgm)
    atomic_write(folder / f"{stem}.yaml", yaml)
    atomic_write(folder / "latest.yaml", yaml)


def draw_grid(grid: OccupancyGrid, start: PoseStamped, label: str) -> None:
    rows = np.flipud(grid.grid)
    image = np.empty((*rows.shape, 3), dtype=np.uint8)
    image[:] = UNKNOWN
    image[rows == 0] = FLOOR
    image[rows == 100] = WALL
    rr.log("garage/grid", rr.Image(image, draw_order=0, magnification_filter="Nearest"))
    xy = pixels(grid, [start.x, start.y])
    rr.log("garage/start", rr.Points2D([xy], colors=START, radii=rr.Radius.ui_points(6),
                                       labels=[label], show_labels=True, draw_order=20))
    edge, length = grid.height - 9, 1 / grid.resolution
    rr.log("garage/metre", rr.LineStrips2D([[[8, edge], [8 + length, edge]]], colors=WALL,
                                           radii=rr.Radius.ui_points(1.5), labels=["1 m"],
                                           show_labels=True, draw_order=10))


def draw_pose(grid: OccupancyGrid, pose: PoseStamped, scan) -> None:
    xy = pixels(grid, [pose.x, pose.y])
    theta = pose.yaw - grid.origin.yaw
    heading = np.array([math.cos(theta), -math.sin(theta)]) * .7 / grid.resolution
    rr.log("garage/live/scan", rr.Points2D(pixels(grid, scan.points_f32()[:, :2]),
                                          colors=SCANS, radii=rr.Radius.ui_points(1.6), draw_order=5))
    rr.log("garage/live/astro", rr.Points2D([xy], colors=ROBOT, radii=rr.Radius.ui_points(7),
                                            draw_order=30))
    rr.log("garage/live/heading", rr.Arrows2D(origins=[xy], vectors=[heading], colors=ROBOT,
                                              radii=rr.Radius.ui_points(2.5), labels=["A2-W"],
                                              show_labels=True, draw_order=31))


class Trail:
    """Record measured map-frame samples; never interpolate a gap or a pose jump."""

    def __init__(self, file) -> None:
        self.writer = csv.writer(file)
        self.writer.writerow(["unix_s", "segment", "x_m", "y_m", "yaw_rad"])
        self.segments = []
        self.last = None

    def append(self, pose: PoseStamped) -> None:
        xy = (pose.x, pose.y)
        last = self.last
        if (last is None or not 0 < pose.ts - last.ts < 1.
                or math.dist(xy, (last.x, last.y)) > .8):
            self.segments.append([xy])
        elif math.dist(self.segments[-1][-1], xy) >= .05:
            self.segments[-1].append(xy)
        self.last = pose
        self.writer.writerow([pose.ts, len(self.segments), pose.x, pose.y, pose.yaw])

    def draw(self, grid: OccupancyGrid) -> None:
        lines = [pixels(grid, seg) for seg in self.segments if len(seg) > 1]
        if lines:
            rr.log("garage/trail", rr.LineStrips2D(lines, colors=TRACK,
                                                   radii=rr.Radius.ui_points(2), draw_order=12))


def show_status(current: dict, elapsed: float, revision: int, start: PoseStamped | None,
                label: str) -> str:
    live = all(k in current for k in ("global_map", "map_pose", "map_scan"))
    text = [f"**DimOS**  ·  READ ONLY  ·  {int(elapsed)//60:02d}:{int(elapsed)%60:02d}"]
    if live:
        grid, pose = current["global_map"], current["map_pose"]
        text.append(f"**LIVE**  ·  {grid.resolution*100:.0f} cm / cell  ·  "
                    f"Grid age {time.time()-grid.ts:.1f} s")
        text.append(f"**A2-W**  ·  X {pose.x:+.2f} m  /  Y {pose.y:+.2f} m  /  "
                    f"{math.degrees(pose.yaw):+.0f}°")
        if start:
            dist = math.hypot(start.x - pose.x, start.y - pose.y)
            text.append(f"**{label}**  ·  {dist:.2f} m away in the map")
    else:
        text.append("**WAITING for fresh SLAM**  ·  Any visible grid is historical.")
    counts = [str(len(current[k].points_f32())) if k in current else "—"
              for k in ("lidar_front", "lidar_rear")]
    text.append(f"**JT128**  ·  Front {counts[0]}  /  Rear {counts[1]} points")
    text.append(f"**Saved locally**  ·  Map {revision:04d} + path" if revision else "Waiting to save")
    text.append("**Map key**  ·  Orange = Astro  /  Purple = start  /  Green = path")
    text.append("Cyan = scan  /  White = occupied  /  Dark = unknown")
    return "\n\n".join(text)


def watch(folder: Path, monitor: Monitor, win, server, start: PoseStamped | None) -> None:
    label = "Corner 1" if start else "Start"
    initial = time.monotonic()
    last_report = -3.
    seen = Counter()
    previous_grid = None
    revision = 0
    visible = set()
    was_live = False
    with (folder / "path.csv").open("x", newline="", buffering=1) as path, \
            (view.LOGS / "astro-map.log").open("w", buffering=1) as log:
        trail = Trail(path)
        print(f"DimOS | {folder}", file=log)
        while win.poll() is None and server.poll() is None:
            now = time.monotonic()
            elapsed = now - initial
            current, counts = monitor.snapshot(now)
            rr.set_time("live", duration=elapsed)
            for key in ("lidar_front", "lidar_rear"):
                if key in current and counts[key] != seen[key]:
                    view.render(key, current[key])
                elif key in visible and key not in current:
                    rr.log(view.PATHS[key], rr.Clear(recursive=True))
            live = all(k in current for k in ("global_map", "map_pose", "map_scan"))
            if live:
                grid, pose = current["global_map"], current["map_pose"]
                if start is None:
                    start = pose
                new_grid = not was_live or counts["global_map"] != seen["global_map"]
                if new_grid:
                    if (previous_grid is None or previous_grid.resolution != grid.resolution
                            or previous_grid.origin != grid.origin
                            or not np.array_equal(grid.grid, previous_grid.grid)):
                        revision += 1
                        save_grid(folder, grid, revision)
                        previous_grid = grid
                    draw_grid(grid, start, label)
                if not was_live or counts["map_pose"] != seen["map_pose"]:
                    trail.append(pose)
                if new_grid or counts["map_scan"] != seen["map_scan"]:
                    draw_pose(grid, pose, current["map_scan"])
                    trail.draw(grid)
            elif was_live:
                rr.log("garage/live", rr.Clear(recursive=True))
                trail.last = None
            visible, seen, was_live = set(current), counts, live
            rr.log("status", rr.TextDocument(show_status(current, elapsed, revision, start, label),
                                             media_type=rr.MediaType.MARKDOWN))
            if elapsed - last_report >= 3:
                status = "LIVE" if live else "WAITING"
                details = " ".join(f"{k}={counts[k]}" if k in current else f"{k}=--"
                                   for k in ("global_map", "map_pose", "map_scan", "lidar_front", "lidar_rear"))
                line = f"{elapsed:6.1f}s {status} saved={revision} {details}"
                print(line, flush=True)
                print(line, file=log)
                last_report = elapsed
            time.sleep(.1)
        if win.poll() not in (None, 0) or server.poll() is not None:
            raise RuntimeError(f"Rerun closed unexpectedly; see {view.LOGS}/astro-map-viewer.log")
        print("Disconnected.", file=log)


def main() -> None:
    parser = argparse.ArgumentParser(description="DimOS | Live A2-W garage map")
    parser.add_argument("--corner-1", type=Path, help="Saved /slam snapshot from this same SLAM session")
    args = parser.parse_args()
    with ExitStack() as stack:
        lock = stack.enter_context((RUNTIME / "state/astro-map.lock").open("a"))
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("The DimOS garage viewer is already running.") from None
        start = None
        folder = MAPS / datetime.now().strftime("garage-%Y%m%d-%H%M%S")
        folder.mkdir(parents=True)
        if args.corner_1:
            raw = args.corner_1.read_bytes()
            start = pose_from_tf(json.loads(raw)["pose"], args.corner_1.stat().st_mtime)
            (folder / "corner-1.json").write_bytes(raw)
        print(f"{TITLE}  |  Read only  |  Saving to {folder}", flush=True)
        source, monitor = AstroSlam(), Monitor()
        monitor.connect(source, stack)
        stack.callback(source.stop)
        source.start()
        win, server = stack.enter_context(view.viewer(setup=initialize, port=PORT, title=TITLE,
                                                       prefix="astro-map"))
        try:
            watch(folder, monitor, win, server, start)
        except KeyboardInterrupt:
            pass
        finally:
            if win.poll() is None:
                rr.log("garage/live", rr.Clear(recursive=True))
                rr.log("status", rr.TextDocument("Disconnected. Last saved map and path only."))
                rr.get_global_data_recording().flush(timeout_sec=1)


if __name__ == "__main__":
    main()
