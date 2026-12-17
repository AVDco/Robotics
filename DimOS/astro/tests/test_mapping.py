"""Exercise garage mapping without opening a viewer or contacting PC2."""

from contextlib import ExitStack
import csv
import io
import math
from pathlib import Path
import tempfile
import time
import unittest

import numpy as np
import rerun as rr

from astro_dimos import mapping
from astro_dimos.live import Monitor
from astro_dimos.slam import AstroSlam, grid_from_map, pose_from_tf, scan_points, timestamps


def snapshot() -> dict:
    return {
        "live": True, "state": "mapping",
        "map_age_ms": 9100, "pose_age_ms": 30, "scan_age_ms": 120, "odom_age_ms": 45,
        "pose": dict(frame="map", source="tf", x=2., y=-1., yaw=math.pi / 2),
        "scan": dict(range_min=.2, range_max=12., angle_min=0., angle_increment=math.pi / 2,
                     ranges=[1., .5, -1., 12.]),
        "map": dict(w=3, h=2, res=.5, origin=[2., -1., math.pi / 2],
                    rle=[[0, 2], [-1, 1], [100, 1], [0, 2]]),
    }


class MappingTests(unittest.TestCase):
    def test_rejects_partial_maps_and_row_overflow(self):
        m = snapshot()["map"]
        for runs in ([[0, 4], [100, 2]], [[0, 3]], [[100, 3], [0, 3], [-1, 1]],
                     [[-1, 0], [0, 3], [100, 3]], [[0, 3], [33, 3]]):
            with self.subTest(runs=runs), self.assertRaises(ValueError):
                grid_from_map({**m, "rle": runs}, 1.)

    def test_does_not_use_fallback_odometry_or_stale_snapshots(self):
        d = snapshot()
        with self.assertRaises(ValueError):
            pose_from_tf({**d["pose"], "frame": "odom"}, 1.)
        for change in ({"live": False}, {"state": "stale"}, {"map_age_ms": 15000},
                       {"scan_age_ms": 990}, {"pose_age_ms": None}, {"scan_age_ms": 810},
                       {"odom_age_ms": -1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                timestamps({**d, **change}, .03)
        pose = pose_from_tf(d["pose"], 1.)
        with self.assertRaises(ValueError):
            scan_points({**d["scan"], "ranges": [-1., 12.]}, pose, 1.)

    def test_unknown_free_occupied_export_and_rotated_origin(self):
        d = snapshot()
        grid = grid_from_map(d["map"], 1.)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            mapping.save_grid(folder, grid, 1)
            pgm = (folder / "map-0001.pgm").read_bytes()
            self.assertEqual(pgm, b"P5\n3 2\n255\n" + bytes([0, 254, 254, 254, 254, 205]))
            mapping.save_grid(folder, grid, 2)
            self.assertIn("map-0002.pgm", (folder / "latest.yaml").read_text())
            self.assertEqual((folder / "map-0001.pgm").read_bytes(), pgm)
        np.testing.assert_allclose(mapping.pixels(grid, [[2., -1.], [1.5, 0.]]),
                                   [[0., 2.], [2., 1.]], atol=1e-6)

    def test_path_breaks_on_delay_and_abrupt_pose_correction(self):
        path = io.StringIO()
        trail = mapping.Trail(path)
        for t, x in [(1., 2.), (1.3, 2.1), (5., 2.2), (5.2, 3.9)]:
            trail.append(pose_from_tf({**snapshot()["pose"], "x": x}, t))
        path.seek(0)
        self.assertEqual([row["segment"] for row in csv.DictReader(path)], ["1", "1", "2", "3"])

    def test_map_through_dimos_and_rerun_with_expiry(self):
        rr.init("Astro garage offline checks", strict=True)
        self.addCleanup(rr.disconnect)
        memory = rr.memory_recording()
        mapping.initialize()
        with ExitStack() as stack:
            source, monitor = AstroSlam(), Monitor()
            self.assertFalse(source.inputs)
            monitor.connect(source, stack)
            stack.callback(source.stop)
            source._last_grid = 0.
            source.accept_slam(snapshot(), .01)
            source.accept_slam(snapshot(), .01)
            deadline = time.monotonic() + .7
            while True:
                current, counts = monitor.snapshot(time.monotonic())
                if len(current) == 3 and counts["map_scan"] == 2 or time.monotonic() > deadline:
                    break
                time.sleep(.01)
            self.assertEqual(counts["global_map"], 1)
            pose, grid, cloud = (current[k] for k in ("map_pose", "global_map", "map_scan"))
            self.assertEqual({m.frame_id for m in (pose, grid, cloud)}, {"map"})
            np.testing.assert_allclose(cloud.points_f32(), [[2., 0., 0.], [1.5, -1., 0.]], atol=1e-6)
            rr.set_time("live", duration=1.)
            mapping.draw_grid(grid, pose, "Corner 1")
            mapping.draw_pose(grid, pose, cloud)
            self.assertTrue(memory.drain_as_bytes())
            stale, _ = monitor.snapshot(time.monotonic() + 1.1)
            self.assertEqual(set(stale), {"global_map"})
            self.assertIn("WAITING", mapping.show_status(stale, 1., 1, pose, "Corner 1"))
            self.assertFalse(monitor.snapshot(time.monotonic() + 7.)[0])


if __name__ == "__main__":
    unittest.main()
