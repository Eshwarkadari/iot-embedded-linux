"""
test_data_processor.py - Unit tests for DataProcessor, EMA filter, Threshold.
"""

import sys
import os
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src", "python_services"))

from data_processor import DataProcessor, ExponentialMovingAverage, Threshold


class TestThreshold(unittest.TestCase):

    def test_no_breach_within_bounds(self):
        t = Threshold("temperature", low=10.0, high=30.0)
        self.assertIsNone(t.check(20.0))

    def test_low_breach(self):
        t = Threshold("temperature", low=10.0, high=30.0)
        result = t.check(5.0)
        self.assertIsNotNone(result)
        self.assertIn("below", result)

    def test_high_breach(self):
        t = Threshold("temperature", low=10.0, high=30.0)
        result = t.check(35.0)
        self.assertIsNotNone(result)
        self.assertIn("above", result)

    def test_only_low_set(self):
        t = Threshold("humidity", low=20.0)
        self.assertIsNone(t.check(50.0))
        self.assertIsNotNone(t.check(10.0))

    def test_only_high_set(self):
        t = Threshold("humidity", high=80.0)
        self.assertIsNone(t.check(50.0))
        self.assertIsNotNone(t.check(90.0))


class TestExponentialMovingAverage(unittest.TestCase):

    def test_first_sample_sets_value(self):
        ema = ExponentialMovingAverage(alpha=0.5)
        result = ema.update(10.0)
        self.assertEqual(result, 10.0)

    def test_smoothing_behavior(self):
        ema = ExponentialMovingAverage(alpha=0.5)
        ema.update(10.0)
        result = ema.update(20.0)
        self.assertEqual(result, 15.0)  # 0.5*20 + 0.5*10

    def test_invalid_alpha_raises(self):
        with self.assertRaises(ValueError):
            ExponentialMovingAverage(alpha=0.0)
        with self.assertRaises(ValueError):
            ExponentialMovingAverage(alpha=1.5)

    def test_current_property(self):
        ema = ExponentialMovingAverage(alpha=0.3)
        self.assertIsNone(ema.current)
        ema.update(5.0)
        self.assertEqual(ema.current, 5.0)


class TestDataProcessor(unittest.TestCase):

    def setUp(self):
        self.proc = DataProcessor()

    def test_process_returns_expected_keys(self):
        result = self.proc.process("S1", "temperature", 25.0, "C")
        for key in ("sensor_id", "raw_value", "calibrated_value", "filtered_value", "alert"):
            self.assertIn(key, result)

    def test_calibration_offset_applied(self):
        self.proc.set_calibration("S1", offset=2.0)
        result = self.proc.process("S1", "temperature", 25.0, "C")
        self.assertEqual(result["calibrated_value"], 27.0)

    def test_no_calibration_defaults_zero(self):
        result = self.proc.process("S2", "temperature", 25.0, "C")
        self.assertEqual(result["calibrated_value"], 25.0)

    def test_threshold_triggers_alert(self):
        self.proc.set_threshold("temperature", high=30.0)
        result = self.proc.process("S1", "temperature", 50.0, "C")
        self.assertIsNotNone(result["alert"])

    def test_no_threshold_no_alert(self):
        result = self.proc.process("S1", "temperature", 999.0, "C")
        self.assertIsNone(result["alert"])

    def test_alert_callback_invoked(self):
        self.proc.set_threshold("temperature", high=30.0)
        cb = MagicMock()
        self.proc.register_alert_callback(cb)
        self.proc.process("S1", "temperature", 50.0, "C")
        cb.assert_called_once()

    def test_per_sensor_filters_independent(self):
        self.proc.process("S1", "temperature", 10.0, "C")
        self.proc.process("S2", "temperature", 100.0, "C")
        r1 = self.proc.process("S1", "temperature", 12.0, "C")
        r2 = self.proc.process("S2", "temperature", 102.0, "C")
        self.assertLess(r1["filtered_value"], 50)
        self.assertGreater(r2["filtered_value"], 50)


if __name__ == "__main__":
    unittest.main()
