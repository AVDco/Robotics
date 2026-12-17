"""Read PC2's live SLAM solution into typed DimOS streams. No robot RPCs."""

from collections.abc import Callable
import math
import threading
import time

from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.core.stream import Out
from dimos.msgs.geometry_msgs.Pose import Pose
from dimos.msgs.geometry_msgs.PoseStamped import PoseStamped
from dimos.msgs.nav_msgs.OccupancyGrid import OccupancyGrid
from dimos.msgs.sensor_msgs.PointCloud2 import PointCloud2
import numpy as np
import requests

from .source import LIDAR_FRAME, PC2, PC2_DASHBOARD, read_json, split_room

SLAM_URL = f"{PC2}:8098/slam"


def quaternion(yaw: float) -> list[float]:
    return [0., 0., math.sin(yaw / 2), math.cos(yaw / 2)]


def grid_from_map(m: dict, stamp: float) -> OccupancyGrid:
    """Decode the gateway's row-bounded runs. Row 0 faces map -Y, as in ROS."""
    w, h, res = m["w"], m["h"], m["res"]
    x, y, yaw = m["origin"]
    if (type(w) is not int or type(h) is not int or not 0 < w <= 2048 or not 0 < h <= 2048
            or not .005 <= res <= 1 or not all(map(math.isfinite, (x, y, yaw)))):
        raise ValueError("invalid map geometry")
    cells = np.empty(w * h, dtype=np.int8)
    at = 0
    for value, count in m["rle"]:
        if (type(value) is not int or value not in (-1, 0, 100) or type(count) is not int
                or not 0 < count <= w - at % w or at + count > cells.size):
            raise ValueError("invalid map run")
        cells[at:at + count] = value
        at += count
    if at != cells.size or not np.any(cells == 0) or not np.any(cells == 100):
        raise ValueError("incomplete or empty map")
    origin = Pose(position=[x, y, 0], orientation=quaternion(yaw))
    return OccupancyGrid(grid=cells.reshape(h, w), resolution=res, origin=origin,
                         frame_id="map", ts=stamp)


def pose_from_tf(p: dict, stamp: float) -> PoseStamped:
    # PC2 can fall back to odom when map -> base_link is missing. That pose
    # cannot be overlaid on a map or joined to an existing map-frame trail.
    if (p["frame"] != "map" or p["source"] != "tf"
            or not all(math.isfinite(p[k]) for k in ("x", "y", "yaw"))):
        raise ValueError("waiting for map-frame pose")
    return PoseStamped(ts=stamp, frame_id="map", position=[p["x"], p["y"], 0],
                       orientation=quaternion(p["yaw"]))


def scan_points(scan: dict, pose: PoseStamped, stamp: float) -> PointCloud2:
    """Approximate scan overlay using the latest map pose in the same snapshot."""
    low, high = scan["range_min"], scan["range_max"]
    start, step = scan["angle_min"], scan["angle_increment"]
    if (not 0 < low < high <= 100 or not math.isfinite(start) or not 0 < step <= math.pi
            or not 1 <= len(scan["ranges"]) <= 8192):
        raise ValueError("invalid laser geometry")
    ranges = np.asarray(scan["ranges"], dtype=np.float64)
    if ranges.ndim != 1 or not np.isfinite(ranges).all():
        raise ValueError("invalid laser readings")
    keep = (ranges >= low) & (ranges < high)  # the gateway encodes no return as -1
    if not keep.any():
        raise ValueError("empty scan")
    angles = pose.yaw + start + step * np.flatnonzero(keep)
    ranges = ranges[keep]
    points = np.column_stack((pose.x + ranges * np.cos(angles),
                              pose.y + ranges * np.sin(angles), np.zeros_like(ranges)))
    return PointCloud2.from_numpy(points.astype(np.float32), "map", stamp)


def timestamps(doc: dict, transit: float) -> dict[str, float]:
    if doc["live"] is not True or doc["state"] != "mapping":
        raise ValueError("SLAM is not live")
    now = time.time()
    stamps = {}
    for key, limit in (("map", 15.), ("pose", 1.), ("scan", 1.), ("odom", 1.)):
        age = doc[f"{key}_age_ms"]
        if type(age) is not int or age < 0 or age / 1000 + transit >= limit:
            raise ValueError(f"stale {key}")
        stamps[key] = now - age / 1000 - transit
    if abs(stamps["pose"] - stamps["scan"]) > .5:
        raise ValueError("scan and pose too far apart")
    return stamps


class AstroSlam(Module):
    """Read-only live mapping source, independent of the camera's SSH stream."""

    global_map: Out[OccupancyGrid]
    map_pose: Out[PoseStamped]
    map_scan: Out[PointCloud2]
    lidar_front: Out[PointCloud2]
    lidar_rear: Out[PointCloud2]

    @rpc
    def start(self) -> None:
        if self.config.g.replay or self.config.g.simulation or self.config.g.record:
            raise ValueError("Astro mapping requires live input")
        super().start()
        self.done = threading.Event()
        self._last_grid = 0.
        self._last_room = None
        self._workers = []
        for url, accept, delay in ((SLAM_URL, self.accept_slam, .23),
                                   (f"{PC2_DASHBOARD}/room", self.accept_room, .55)):
            worker = threading.Thread(target=self._poll, args=(url, accept, delay), daemon=True)
            self._workers.append(worker)
            worker.start()

    def _poll(self, url: str, accept: Callable[[dict, float], None], delay: float) -> None:
        with requests.Session() as client:
            client.trust_env = False
            last_error = 0.
            while not self.done.is_set():
                try:
                    doc, transit = read_json(client, url)
                    if not self.done.is_set():
                        accept(doc, transit)
                except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
                    if time.monotonic() - last_error >= 5:
                        print(f"Waiting for {url.rsplit('/', 1)[-1]}: {exc}", flush=True)
                        last_error = time.monotonic()
                self.done.wait(delay)

    def accept_slam(self, doc: dict, transit: float) -> None:
        stamps = timestamps(doc, transit)
        pose = pose_from_tf(doc["pose"], stamps["pose"])
        cloud = scan_points(doc["scan"], pose, stamps["scan"])
        # Age comes from the PC2 monotonic clock. Ignore HTTP jitter on the
        # same published grid instead of refreshing its timestamp every poll.
        if stamps["map"] > self._last_grid + .75:
            self.global_map.publish(grid_from_map(doc["map"], stamps["map"]))
            self._last_grid = stamps["map"]
        self.map_pose.publish(pose)
        self.map_scan.publish(cloud)

    def accept_room(self, doc: dict, transit: float) -> None:
        age = doc["age_ms"] / 1000 + transit
        if doc["live"] is not True or not 0 <= age < 2 or doc["timestamp"] == self._last_room:
            return
        stamp = time.time() - age
        front, rear = split_room(doc)
        self.lidar_front.publish(PointCloud2.from_numpy(front, LIDAR_FRAME, stamp))
        self.lidar_rear.publish(PointCloud2.from_numpy(rear, LIDAR_FRAME, stamp))
        self._last_room = doc["timestamp"]

    @rpc
    def stop(self) -> None:
        if hasattr(self, "done"):
            self.done.set()
            for worker in self._workers:
                worker.join(timeout=2)
        super().stop()
