"""Receive Astro's sensors. No control topics, robot RPC clients or device writes."""

from collections.abc import Iterator
import fcntl
import json
import math
from pathlib import Path
import subprocess
import threading
import time
from typing import BinaryIO

from dimos.core.core import rpc
from dimos.core.module import Module
from dimos.core.stream import Out
from dimos.msgs.geometry_msgs.Pose import Pose
from dimos.msgs.geometry_msgs.Twist import Twist
from dimos.msgs.geometry_msgs.Vector3 import Vector3
from dimos.msgs.nav_msgs.Odometry import Odometry
from dimos.msgs.sensor_msgs.Image import Image, ImageFormat
from dimos.msgs.sensor_msgs.PointCloud2 import PointCloud2
from dimos.stream.audio.base import AudioEvent
import numpy as np
import requests

HERE = Path(__file__).resolve().parent
PC2 = "http://192.168.124.162"
PC2_DASHBOARD = f"{PC2}:8099"
LIDAR_FRAME = "front_lidar_X_forward_Y_left_Z_up"
RUNTIME = Path.home() / "Robotics/DimOS"


def records(stream: BinaryIO) -> Iterator[tuple[dict, bytes, float]]:
    """Validate the SSH stream and estimate age without comparing wall clocks."""
    offset = math.inf
    previous = -math.inf
    while line := stream.readline(4096):
        if not line.endswith(b"\n"):
            raise ValueError("Missing or oversized PC2 frame header")
        if not line.startswith(b"A2W "):
            # Some SDK versions print a startup diagnostic before the first frame.
            if previous != -math.inf:
                raise ValueError("Unexpected data in PC2 stream")
            continue
        head = json.loads(line[4:])
        kind, n = head["kind"], head["size"]
        if type(n) is not int:
            raise ValueError("Invalid payload size")
        if kind == "camera":
            w, h = head["w"], head["h"]
            if (type(w) is not int or type(h) is not int or not 0 < w <= 1920 or not 0 < h <= 1080
                    or n != w * h * 5 or not 0 < head["scale"] < 1):
                raise ValueError("Invalid D455 frame")
        elif kind == "mic":
            if not 0 < n <= 16384 or n % 2:
                raise ValueError("Invalid PCM packet")
        elif kind != "state" or n != 0 or head["state"]["source"] != "live":
            raise ValueError("Expected live Astro telemetry")
        sent, captured = head["sent"], head["captured"]
        if not (math.isfinite(sent) and math.isfinite(captured) and previous <= sent and captured <= sent):
            raise ValueError("Invalid PC2 timestamps")
        previous = sent
        offset = min(offset, time.monotonic() - sent)
        raw = stream.read(n)
        if len(raw) != n:
            raise ValueError("Truncated PC2 frame")
        # Account for buffering since the shortest observed SSH transit. The
        # unknown minimum network latency itself is not part of this estimate.
        yield head, raw, max(0.0, time.monotonic() - captured - offset)


def read_json(client: requests.Session, url: str) -> tuple[dict, float]:
    """Return a bounded PC2 response and a conservative time spent in transit."""
    start = time.monotonic()
    with client.get(url, allow_redirects=False, timeout=(.5, 1), stream=True,
                    headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity"}) as res:
        if res.status_code != 200:
            raise ValueError(f"HTTP {res.status_code}")
        if not 0 < int(res.headers.get("Content-Length", 0)) <= 1024 * 1024:
            raise ValueError("bad dashboard response size")
        if res.headers.get("Content-Encoding", "identity") != "identity":
            raise ValueError("unexpected response encoding")
        doc = res.json()
    if not isinstance(doc, dict):
        raise ValueError("expected a JSON object")
    return doc, time.monotonic() - start


def split_room(room: dict) -> tuple[np.ndarray, np.ndarray]:
    """PC2 has already transformed both sensors into the front LiDAR frame."""
    if (room.get("valid") is not True or room.get("frame") != LIDAR_FRAME
            or room.get("units") != "meters" or room.get("accumulated_map") is not False
            or room.get("point_fields") != ["x", "y", "z", "sensor_index"]
            or not 2 <= len(room["points"]) <= 12000):
        raise ValueError("Not a current dual-JT128 view")
    points = np.asarray(room["points"], dtype=np.float32)
    if (points.shape != (room["point_count"], 4) or not np.isfinite(points).all()
            or not np.isin(points[:, 3], [0, 1]).all()):
        raise ValueError("Invalid JT128 data")
    front, rear = (points[points[:, 3] == index, :3].copy() for index in (0, 1))
    for port, cloud in (("2368", front), ("2369", rear)):
        if not len(cloud) or len(cloud) != room["sensor_points"][port]["display_points"]:
            raise ValueError(f"Missing or inconsistent cloud on {port}")
    return front, rear


def odometry(state: dict, stamp: float) -> Odometry | None:
    """Do not turn an unpopulated IMU into an invented identity pose."""
    if state["freshness"] != "fresh" or state["source"] != "live":
        return None
    p, v, q, gyro = (state.get(k) for k in ("position", "velocity", "quaternion_wxyz", "gyroscope"))
    if any(value is None for value in (p, v, q, gyro)):
        return None
    w, x, y, z = q
    norm = math.hypot(*q)
    if not .989 <= norm <= 1.011 or not all(map(math.isfinite, (*p, *v, *gyro))):
        return None
    return Odometry(ts=stamp, frame_id="astro_odom", child_frame_id="astro_body",
                    pose=Pose(position=p, orientation=[x/norm, y/norm, z/norm, w/norm]),
                    twist=Twist(linear=v, angular=gyro))


class AstroA2W(Module):
    """Live, output-only A2-W source. Use with the Windows/WSL launcher."""

    astro_state: Out[dict]
    position: Out[Vector3]
    velocity: Out[Vector3]
    odom: Out[Odometry]
    color_image: Out[Image]
    depth_image: Out[Image]
    lidar_front: Out[PointCloud2]
    lidar_rear: Out[PointCloud2]
    gimbal_status: Out[dict]
    microphone: Out[AudioEvent]

    @rpc
    def start(self) -> None:
        if self.config.g.replay or self.config.g.simulation or self.config.g.record:
            raise ValueError("Astro needs a live, non-recording session")
        super().start()
        self.done = threading.Event()
        self.error = ""
        self._lock_file = (RUNTIME / "state/astro.lock").open("a")
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._lock_file.close()
            raise RuntimeError("An Astro sensor session is already running") from None
        code = subprocess.check_output(["/usr/bin/python3", "-B", HERE / "bundle.py"], timeout=20)
        script = subprocess.check_output(["wslpath", "-w", HERE / "windows_ssh.py"], text=True).strip()
        self._bridge = subprocess.Popen(["python.exe", "-IBu", script], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, cwd=HERE)
        self._workers = [threading.Thread(target=self._receive, args=(code,), daemon=True)]
        self._workers[0].start()

    def _receive(self, code: bytes) -> None:
        try:
            assert self._bridge.stdin and self._bridge.stdout
            self._bridge.stdin.write(f"{len(code)}\n".encode() + code)
            self._bridge.stdin.flush()
            for head, data, age in records(self._bridge.stdout):
                if self.done.is_set():
                    return
                if len(self._workers) == 1:
                    for route, delay in (("room", .4), ("gimbal", .3)):
                        worker = threading.Thread(target=self._dashboard, args=(route, delay), daemon=True)
                        self._workers.append(worker)
                        worker.start()
                self.accept(head, data, age)
            if not self.done.is_set():
                raise ConnectionError("PC2 SSH disconnected or sign-in failed")
        except Exception as exc:
            if not self.done.is_set():
                self.error = f"{type(exc).__name__}: {exc}"
                print(f"Astro input stopped: {self.error}", flush=True)
        finally:
            self.done.set()

    def accept(self, head: dict, raw: bytes, age: float) -> None:
        stamp = time.time() - age
        if head["kind"] == "state":
            state = dict(head["state"], hollyland=head["hollyland"], transport_age_s=age)
            if age >= 1 and state["freshness"] == "fresh":
                state["freshness"] = "stale"
            self.astro_state.publish(state)
            if state["freshness"] != "fresh":
                return
            if state["position"] is not None:
                self.position.publish(Vector3(state["position"]))
            if state["velocity"] is not None:
                self.velocity.publish(Vector3(state["velocity"]))
            pose = odometry(state, stamp)
            if pose is not None:
                self.odom.publish(pose)
        elif age < 1 and head["kind"] == "camera":
            w, h = head["w"], head["h"]
            color = np.frombuffer(raw, np.uint8, w*h*3).reshape(h, w, 3)
            depth = np.frombuffer(raw, "<u2", w*h, w*h*3).reshape(h, w)
            meters = depth.astype(np.float32) * np.float32(head["scale"])
            self.color_image.publish(Image.from_numpy(color, ImageFormat.BGR, "d455_color", stamp))
            self.depth_image.publish(Image.from_numpy(meters, ImageFormat.DEPTH, "d455_color", stamp))
        elif age < 1 and head["kind"] == "mic":
            self.microphone.publish(AudioEvent(np.frombuffer(raw, "<i2"), 16000, stamp, channels=1))

    def _dashboard(self, route: str, delay: float) -> None:
        previous = None
        last_error = ""
        with requests.Session() as client:
            client.trust_env = False
            while not self.done.is_set():
                try:
                    doc, delay_s = read_json(client, f"{PC2_DASHBOARD}/{route}")
                    key = "age_ms" if route == "room" else "frame_age_ms"
                    age = doc[key] / 1000 + delay_s
                    if doc["live"] is not True or not 0 <= age < 2 or self.done.is_set():
                        raise ValueError("unavailable or expired")
                    if route == "room":
                        if doc["timestamp"] != previous:
                            front, rear = split_room(doc)
                            stamp = time.time() - age
                            for out, points in ((self.lidar_front, front), (self.lidar_rear, rear)):
                                if time.time() - stamp < 2:
                                    out.publish(PointCloud2.from_numpy(points, LIDAR_FRAME, stamp))
                            previous = doc["timestamp"]
                    else:
                        if (doc["available"] is not True or doc["ok"] is not True
                                or type(doc["paused"]) is not bool
                                or not all(math.isfinite(doc[k]) for k in ("pan_deg", "tilt_deg"))):
                            raise ValueError("invalid controller status")
                        fields = ("pan_deg", "tilt_deg", "paused", "mode")
                        self.gimbal_status.publish(dict({k: doc[k] for k in fields}, frame_age_ms=age*1000))
                    last_error = ""
                except (requests.RequestException, OSError, ValueError, TypeError, KeyError) as exc:
                    if str(exc) != last_error:
                        print(f"Waiting for {route}: {exc}", flush=True)
                        last_error = str(exc)
                self.done.wait(delay)

    @rpc
    def stop(self) -> None:
        if hasattr(self, "done"):
            self.done.set()
        if hasattr(self, "_bridge"):
            if self._bridge.stdin:
                try:
                    self._bridge.stdin.close()
                except BrokenPipeError:
                    pass
            try:
                self._bridge.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._bridge.kill()
                self._bridge.wait()
            for worker in self._workers:
                worker.join(timeout=2)
            if self._bridge.stdout:
                self._bridge.stdout.close()
        if hasattr(self, "_lock_file"):
            self._lock_file.close()
        super().stop()
