import unittest
from dataclasses import dataclass
from math import cos, sin

from core import GestureTimer, is_open_palm
from signal_for_help import HandObservation, SignalForHelpDetector, classify_hand


@dataclass
class Point:
    x: float = 0.5
    y: float = 0.75
    z: float = 0.0


def hand(shape="open_palm", *, dx=0.0, mirror=False, rotate=0.0):
    """Synthetic geometry only; no claims about camera recognition accuracy."""
    points = [Point() for _ in range(21)]
    for x, (mcp, pip, dip, tip) in zip((.42, .47, .53, .58),
                                       ((5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20))):
        points[mcp], points[pip] = Point(x, .56), Point(x, .42)
        points[dip], points[tip] = Point(x, .33), Point(x, .25)
        if shape in ("thumb_trapped", "ordinary_fist"):
            points[pip], points[dip], points[tip] = Point(x, .49), Point(x, .55, -.025), Point(x, .60, -.04)
    points[1], points[2], points[3], points[4] = Point(.45, .70), Point(.40, .67), Point(.34, .64), Point(.27, .61)
    if shape in ("thumb_tucked", "thumb_trapped"):
        points[2], points[3], points[4] = Point(.43, .66), Point(.47, .61), Point(.53, .62)
    if shape == "ordinary_fist":
        points[4] = Point(.35, .63)
    if shape == "unknown":
        points[8] = Point(.42, .58)
    for p in points:
        x, y = p.x - .5, p.y - .75
        if mirror:
            x = -x
        p.x = .5 + dx + x * cos(rotate) - y * sin(rotate)
        p.y = .75 + x * sin(rotate) + y * cos(rotate)
    return points


def observations(shape, **kwargs):
    return [HandObservation(hand(shape, **kwargs), "Left" if kwargs.get("mirror") else "Right")]


def feed(detector, shapes, *, start=0.0, mirror=False, rotate=0.0):
    return [detector.update(observations(shape, mirror=mirror, rotate=rotate) if shape else [], start+i*.11)
            for i, shape in enumerate(shapes)]


VALID = ["open_palm", "open_palm", "thumb_tucked", "thumb_tucked", "thumb_trapped", "thumb_trapped"]


class PoseTests(unittest.TestCase):
    def test_three_shapes(self):
        for shape in ("open_palm", "thumb_tucked", "thumb_trapped"):
            self.assertEqual(classify_hand(hand(shape)), shape)

    def test_mirrored_and_rotated_shapes(self):
        for shape in ("open_palm", "thumb_tucked", "thumb_trapped"):
            self.assertEqual(classify_hand(hand(shape, mirror=True, rotate=.8)), shape)

    def test_invalid_landmarks(self):
        self.assertEqual(classify_hand([]), "unknown")
        points = hand(); points[5].x = float("nan")
        self.assertEqual(classify_hand(points), "unknown")
        self.assertEqual(classify_hand([Point()] * 21), "unknown")

    def test_four_fingers_are_required(self):
        points = hand("thumb_trapped")
        points[20] = Point(.58, .25)
        self.assertNotEqual(classify_hand(points), "thumb_trapped")


class SequenceTests(unittest.TestCase):
    def test_valid_sequence_once(self):
        detector = SignalForHelpDetector()
        results = feed(detector, VALID + ["thumb_trapped"]*4)
        self.assertEqual([i for i, (_, triggered) in enumerate(results) if triggered], [5])
        self.assertEqual(results[1][0], "open_palm")
        self.assertEqual(results[3][0], "thumb_tucked")
        self.assertEqual(results[5][0], "complete")

    def test_mirror_rotate(self):
        self.assertTrue(feed(SignalForHelpDetector(), VALID, mirror=True, rotate=.8)[-1][1])

    def test_reset_rearms(self):
        detector = SignalForHelpDetector()
        self.assertTrue(feed(detector, VALID)[-1][1])
        detector.reset()
        self.assertTrue(feed(detector, VALID, start=10)[-1][1])

    def test_fist_without_tuck_does_not_trigger(self):
        for sequence in (["thumb_trapped"]*12, ["open_palm"]*3 + ["ordinary_fist"]*4,
                         ["open_palm"]*3 + ["thumb_trapped"]*4):
            self.assertFalse(any(triggered for _, triggered in feed(SignalForHelpDetector(), sequence)))

    def test_wrong_order_and_single_frame_tuck(self):
        for seq in (["thumb_tucked"]*2 + ["open_palm"]*2 + ["thumb_trapped"]*2,
                    ["open_palm"]*2 + ["thumb_tucked"] + ["thumb_trapped"]*3):
            self.assertFalse(any(triggered for _, triggered in feed(SignalForHelpDetector(), seq)))

    def test_tracking_loss_and_timeout(self):
        detector = SignalForHelpDetector()
        feed(detector, VALID[:4])
        self.assertFalse(any(t for _, t in feed(detector, VALID[4:], start=2.0)))
        detector = SignalForHelpDetector(window=.4)
        self.assertFalse(any(t for _, t in feed(detector, VALID)))

    def test_ambiguous_two_hands(self):
        detector = SignalForHelpDetector()
        for i in range(3):
            detector.update(observations("open_palm") + observations("open_palm", mirror=True), i*.11)
        self.assertFalse(any(t for _, t in feed(detector, VALID[2:], start=.4)))

    def test_no_transfer_to_different_hand(self):
        detector = SignalForHelpDetector()
        feed(detector, VALID[:4])
        self.assertFalse(any(t for _, t in feed(detector, VALID[4:], start=.44, mirror=True)))
        detector = SignalForHelpDetector()
        feed(detector, VALID[:4])
        self.assertFalse(detector.update(observations("thumb_trapped", dx=.35), .44)[1])
        self.assertFalse(detector.update(observations("thumb_trapped", dx=.35), .55)[1])

    def test_duplicate_timestamp_does_not_confirm(self):
        detector = SignalForHelpDetector()
        detector.update(observations("open_palm"), 0)
        for _ in range(10):
            self.assertEqual(detector.update(observations("open_palm"), 0), ("waiting", False))

    def test_short_loss_allowed_but_not_counted_as_stage(self):
        detector = SignalForHelpDetector()
        results = feed(detector, ["open_palm", "open_palm", None, "thumb_tucked", "thumb_tucked", "thumb_trapped", "thumb_trapped"])
        self.assertTrue(results[-1][1])

    def test_static_timer_does_not_confirm_when_palm_is_missing(self):
        timer = GestureTimer()
        timer.update(True, 0)
        timer.update(True, 5.9)
        self.assertFalse(timer.update(False, 6)[1])
        self.assertTrue(timer.update(True, 6.1)[1])


class PipelineTests(unittest.TestCase):
    def test_dynamic_uses_existing_incident_pipeline_without_waiting_for_ai(self):
        from app import SilentSOS
        service = SilentSOS()
        service.frames.append((0.0, b"synthetic"))
        for i, shape in enumerate(VALID):
            observed = observations(shape)
            service._process_gestures(is_open_palm(observed[0].landmarks), observed, i*.11)
        state = service.state()
        self.assertTrue(state["recording"])
        self.assertEqual(state["recording_trigger"], "signal_for_help")
        self.assertEqual(state["incidents"][0]["trigger_type"], "signal_for_help")
        self.assertEqual(state["incidents"][0]["status"], "RECORDING")
        self.assertIsNone(state["incidents"][0]["report"])
        for i, shape in enumerate(VALID):
            observed = observations(shape)
            service._process_gestures(is_open_palm(observed[0].landmarks), observed, 1+i*.11)
        self.assertEqual(len(service.incidents), 1)
        service._finish_active()
        incident_id, frames, trigger_index = service.encode_jobs.get_nowait()
        self.assertEqual(incident_id, state["incidents"][0]["id"])
        self.assertEqual(service.incidents[0]["status"], "ENCODING")

    def test_original_six_second_gesture_remains(self):
        from app import SilentSOS
        service = SilentSOS()
        service.frames.append((0.0, b"synthetic"))
        for i in range(62):
            observed = observations("open_palm")
            service._process_gestures(True, observed, i*.1)
        self.assertEqual(len(service.incidents), 1)
        self.assertEqual(service.state()["recording_trigger"], "open_palm")

    def test_interruption_resets_sequence(self):
        from app import SilentSOS
        service = SilentSOS()
        for i, shape in enumerate(VALID[:4]):
            observed = observations(shape)
            service._process_gestures(is_open_palm(observed[0].landmarks), observed, i*.11)
        service._camera_interrupted()
        for i, shape in enumerate(VALID[4:]):
            observed = observations(shape)
            service._process_gestures(False, observed, .44+i*.11)
        self.assertEqual(service.incidents, [])


if __name__ == "__main__":
    unittest.main()
