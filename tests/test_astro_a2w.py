"""Offline tests only. No DDS initialization, sockets, robot, or sleeps."""

from importlib.util import find_spec
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from astro_a2w import open_astro
from astro_a2w.state import snapshot


class ReplayTests(unittest.TestCase):
    @patch("astro_a2w.reader.monotonic")
    def test_partial_loss_staleness_and_recovery(self, clock):
        clock.return_value = 100.0
        with open_astro() as astro:
            first = astro.get_state()
            self.assertEqual((first.source, first.freshness), ("replay", "fresh"))
            self.assertEqual((first.mode, first.mode_name), (3, "DEFAULT_MODE"))
            self.assertEqual(first.position, (0, 0, 0))
            self.assertEqual(first.error_code, 0)

            clock.return_value = 100.5
            partial = astro.get_state()
            self.assertIsNone(partial.position)
            self.assertIsNone(partial.error_code)
            self.assertEqual(partial.velocity, (0.2, 0, 0))

            clock.return_value = 101.9
            recent = astro.get_state()
            self.assertEqual(recent.freshness, "fresh")
            clock.return_value = 102.0
            stale = astro.get_state()
            self.assertEqual((stale.freshness, stale.age_s), ("stale", 1.0))
            self.assertEqual(stale.position, recent.position)

            clock.return_value = 102.5
            empty = astro.get_state()
            self.assertEqual(empty.freshness, "unavailable")
            self.assertIsNone(empty.mode)
            self.assertIsNone(empty.age_s)
            self.assertIsNone(empty.velocity)

            clock.return_value = 103.0
            recovered = astro.get_state()
            self.assertEqual((recovered.freshness, recovered.mode_name), ("fresh", "STAND_DOWN"))

    @patch("astro_a2w.reader.FRAMES", ())
    def test_no_message_is_not_passive_or_healthy(self):
        with open_astro() as astro:
            state = astro.get_state()
            self.assertEqual(state.freshness, "unavailable")
            self.assertIsNone(state.mode)
            self.assertIsNone(state.error_code)
            self.assertIsNone(state.position)

    def test_ambiguous_sources_fail_before_sdk_access(self):
        with patch("astro_a2w.reader._subscribe") as subscribe:
            for args in (
                {"interface": "eth0"}, {"source": "auto"}, {"source": "live"},
                {"source": "live", "interface": " "}, {"stale_after_s": 0},
                {"stale_after_s": float("nan")}, {"stale_after_s": float("inf")},
            ):
                with self.subTest(args=args), self.assertRaises(ValueError), open_astro(**args):
                    self.fail("invalid settings accepted")
            subscribe.assert_not_called()


class MessageTests(unittest.TestCase):
    def test_imu_is_optional_and_unpopulated_orientation_is_not_identity(self):
        imu = SimpleNamespace(quaternion=[0, 0, 0, 0], gyroscope=[1, 2, 3])
        msg = SimpleNamespace(mode=3, imu_state=imu)
        state = snapshot("live", msg, .01, 1)
        self.assertIsNone(state.quaternion_wxyz)
        self.assertEqual(state.gyroscope, (1, 2, 3))
        imu.quaternion = [.8, 0, 0, .6]
        self.assertEqual(snapshot("live", msg, .01, 1).quaternion_wxyz, (.8, 0, 0, .6))

    def test_unlisted_mode_survives_and_invalid_fields_are_unknown(self):
        packet = SimpleNamespace(
            mode=234, gait_type=-1, error_code=False, progress=float("nan"),
            velocity=[0.1, 0.0], position=[0.0, float("inf"), 1.0], yaw_speed=0,
        )
        state = snapshot("replay", packet, 0, 1)
        self.assertEqual(state.mode, 234)
        self.assertIsNone(state.mode_name)
        self.assertEqual(state.yaw_speed, 0)
        for field in ("gait_type", "error_code", "progress", "velocity", "position"):
            self.assertIsNone(getattr(state, field), field)

    def test_mode_zero_is_valid_but_negative_index_is_not(self):
        passive = snapshot("replay", SimpleNamespace(mode=0), 0, 1)
        self.assertEqual((passive.freshness, passive.mode_name), ("fresh", "PASSIVE"))
        invalid = snapshot("replay", SimpleNamespace(mode=-1), 0, 1)
        self.assertEqual(invalid.freshness, "unavailable")
        self.assertIsNone(invalid.mode_name)

    @unittest.skipUnless(find_spec("unitree_sdk2py"), "optional SDK not installed")
    def test_sdk_wire_format_in_memory(self):
        # Use the generated IDL codec only. No DDS participant or subscriber.
        from unitree_sdk2py.idl.default import unitree_go_msg_dds__SportModeState_

        msg = unitree_go_msg_dds__SportModeState_()
        msg.mode, msg.gait_type, msg.progress = 4, 2, 0.75
        msg.position = [1.5, -0.5, 0.0]
        msg.velocity = [0.25, 0.0, -0.125]
        msg.yaw_speed, msg.body_height, msg.error_code = -0.5, 0.625, 0x80000001
        decoded = type(msg).deserialize(msg.serialize())
        with patch("astro_a2w.reader.FRAMES", ((0.0, decoded),)), open_astro() as astro:
            state = astro.get_state()
        self.assertEqual((state.mode, state.mode_name), (4, "RUNNING_MODE"))
        self.assertEqual((state.gait_type, state.progress), (2, 0.75))
        self.assertEqual(state.position, (1.5, -0.5, 0.0))
        self.assertEqual(state.velocity, (0.25, 0, -0.125))
        self.assertEqual((state.yaw_speed, state.body_height), (-0.5, 0.625))
        self.assertEqual(state.error_code, 0x80000001)
