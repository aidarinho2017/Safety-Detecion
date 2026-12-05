import unittest

from dataclasses import dataclass

from core import GestureTimer, is_open_palm
from app import SilentSOS, _parse_range, parse_model_report, validate_report


@dataclass
class Point:
    x: float = 0
    y: float = 0
    z: float = 0


def open_hand():
    points = [Point() for _ in range(21)]
    points[2], points[3], points[4] = Point(.2, 0), Point(.4, 0), Point(.7, 0)
    for x, (mcp, pip, tip) in zip((.25, .08, -.08, -.25), ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))):
        points[mcp], points[pip], points[tip] = Point(x, -.2), Point(x, -.5), Point(x, -.9)
    return points


class GestureTimerTests(unittest.TestCase):
    def test_triggers_after_six_seconds(self):
        timer = GestureTimer()
        self.assertEqual(timer.update(True, 10), (0.0, False))
        progress, triggered = timer.update(True, 16)
        self.assertEqual(progress, 1.0)
        self.assertTrue(triggered)
        self.assertEqual(timer.update(True, 17), (1.0, False))

    def test_tolerates_short_tracking_gap(self):
        timer = GestureTimer()
        timer.update(True, 0)
        timer.update(True, 2)
        progress, triggered = timer.update(False, 2.3)
        self.assertGreater(progress, 0.3)
        self.assertFalse(triggered)
        self.assertTrue(timer.update(True, 6)[1])

    def test_resets_after_long_tracking_gap(self):
        timer = GestureTimer()
        timer.update(True, 0)
        timer.update(True, 2)
        self.assertEqual(timer.update(False, 2.5), (0.0, False))
        self.assertEqual(timer.update(True, 3), (0.0, False))


class OpenPalmTests(unittest.TestCase):
    def test_requires_all_five_fingers_extended(self):
        landmarks = open_hand()
        self.assertTrue(is_open_palm(landmarks))
        landmarks[8] = Point(.25, -.25)
        self.assertFalse(is_open_palm(landmarks))


class ReportValidationTests(unittest.TestCase):
    def test_keeps_one_sentence_and_adds_action(self):
        report = validate_report({
            "what_happened": "A person raises a hand. Extra model commentary should be removed.",
            "type": "medical",
            "confidence": "medium",
        })
        self.assertEqual(report["what_happened"], "A person raises a hand.")
        self.assertEqual(report["action"], "Dispatch ambulance")

    def test_limits_report_to_thirty_words(self):
        report = validate_report({
            "what_happened": " ".join(["word"] * 35),
            "type": "unclear",
            "confidence": "low",
        })
        self.assertEqual(len(report["what_happened"].rstrip(".").split()), 30)

    def test_salvages_sentence_from_truncated_model_json(self):
        report = parse_model_report('{"what_happened":"A person blocks the doorway. The model repeats')
        self.assertEqual(report["what_happened"], "A person blocks the doorway.")
        self.assertEqual((report["type"], report["confidence"]), ("unclear", "low"))

    def test_rejects_missing_keys(self):
        with self.assertRaises(RuntimeError):
            validate_report({"what_happened": "A person signals.", "type": "unclear"})

    def test_rejects_invalid_type(self):
        with self.assertRaises(RuntimeError):
            validate_report({"what_happened": "A person signals.", "type": "accident", "confidence": "low"})


class VideoRangeTests(unittest.TestCase):
    def test_parses_open_and_suffix_ranges(self):
        self.assertEqual(_parse_range("bytes=10-", 100), (10, 99))
        self.assertEqual(_parse_range("bytes=-10", 100), (90, 99))

    def test_rejects_out_of_bounds_range(self):
        with self.assertRaises(ValueError):
            _parse_range("bytes=100-", 100)


class DispatchTests(unittest.TestCase):
    def test_can_change_dispatch_choice(self):
        service = SilentSOS()
        service.incidents.append({"id": "one", "dispatched_at": None, "dispatch_choice": None})
        service.dispatch("one", "police")
        service.dispatch("one", "medical")
        self.assertEqual(service.incidents[0]["dispatch_choice"], "medical")


if __name__ == "__main__":
    unittest.main()
