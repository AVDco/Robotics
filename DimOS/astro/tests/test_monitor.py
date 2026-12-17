"""Offline contract tests. No SSH, dashboard requests or physical sensors."""

from contextlib import ExitStack
import io
import json
import time
import unittest

import numpy as np
import rerun as rr

from astro_dimos import view
from astro_dimos.live import Monitor
from astro_dimos.source import AstroA2W, LIDAR_FRAME, PointCloud2, odometry, records, split_room


def packet(kind, data=b"", **metadata):
    head = dict(kind=kind, sent=10, captured=9.95, size=len(data)) | metadata
    return b"A2W " + json.dumps(head).encode() + b"\n" + data


def sample():
    return dict(source="live", freshness="fresh", age_s=.05, position=[1., 2., 3.],
                velocity=[.3, 0., -.1], gyroscope=[0., 0., .4], quaternion_wxyz=[.8, 0., 0., .6],
                mode_name="TEST", error_code=0)


class SensorTests(unittest.TestCase):
    def test_binary_boundaries_and_replay_rejection(self):
        for bad in (packet("mic", b"x"), packet("mic", b"xx")[:-1],
                    packet("camera", b"xyz", w=1920, h=1080, scale=.001),
                    packet("state", state={**sample(), "source": "replay"}),
                    packet("mic", b"xx", captured=11)):
            with self.assertRaises(ValueError):
                list(records(io.BytesIO(bad)))

    def test_odometry_requires_fresh_measured_orientation(self):
        state = sample()
        self.assertIsNone(odometry({**state, "freshness": "stale"}, 1))
        self.assertIsNone(odometry({**state, "quaternion_wxyz": None}, 1))
        self.assertIsNone(odometry({**state, "quaternion_wxyz": [0]*4}, 1))
        msg = odometry(state, 1)
        self.assertEqual((msg.orientation.w, msg.orientation.z, msg.wz), (.8, .6, .4))

    def test_same_frame_and_independent_sensor_identity(self):
        room = dict(valid=True, frame=LIDAR_FRAME, units="meters", accumulated_map=False,
                    point_fields=["x", "y", "z", "sensor_index"], point_count=2,
                    sensor_points={"2368": {"display_points": 1}, "2369": {"display_points": 1}},
                    points=[[-3., 0., 1., 1], [2., 0., 1., 0]])
        front, rear = split_room(room)
        self.assertEqual((front[0, 0], rear[0, 0]), (2, -3))
        room["points"][1][3] = 1
        with self.assertRaises(ValueError):
            split_room(room)

    def test_dimos_inputs_and_rerun_without_a_robot(self):
        rr.init("Astro offline checks", strict=True)
        self.addCleanup(rr.disconnect)
        memory = rr.memory_recording()
        view.initialize()
        with ExitStack() as stack:
            source, monitor = AstroA2W(), Monitor()
            self.assertFalse(source.inputs)
            monitor.connect(source, stack)
            stack.callback(source.stop)
            stream = (packet("state", state=sample(), hollyland="idle") +
                      packet("mic", b"\x00\x40"*2560) +
                      packet("camera", b"\x00\x0a\xff"*2 + b"\x00\x00\xe8\x03",
                             w=2, h=1, scale=.001))
            for head, data, age in records(io.BytesIO(stream)):
                source.accept(head, data, age)
            cloud = PointCloud2.from_numpy(np.ones((16, 3), np.float32), LIDAR_FRAME, time.time())
            source.lidar_front.publish(cloud)
            source.lidar_rear.publish(cloud)
            source.gimbal_status.publish(dict(paused=True, mode="test", pan_deg=1, tilt_deg=2,
                                              frame_age_ms=100))
            until = time.monotonic() + 1
            while time.monotonic() < until:
                current, _ = monitor.snapshot(time.monotonic())
                if current.keys() == source.outputs.keys():
                    break
                time.sleep(.01)
            self.assertEqual(set(current), set(source.outputs))
            self.assertEqual(current["color_image"].ts, current["depth_image"].ts)
            np.testing.assert_allclose(current["depth_image"].data, [[0., 1.]])
            self.assertAlmostEqual(view.level(current["microphone"]), -6.02, places=2)
            rr.set_time("live", duration=1)
            for key, msg in current.items():
                view.render(key, msg)
            rr.log("status", rr.TextDocument(view.status(current, 1)))
            self.assertTrue(memory.drain_as_bytes())
            self.assertFalse(monitor.snapshot(time.monotonic() + 3)[0])
            monitor.receive("lidar_front", PointCloud2.from_numpy(np.zeros((1, 3))))
            self.assertNotIn("lidar_front", monitor.snapshot(time.monotonic())[0])


if __name__ == "__main__":
    unittest.main()
