"""
data_processor.py - Filtering, calibration, and threshold evaluation for sensor samples.
Demonstrates: exponential moving average filtering, calibration offsets,
threshold-based alert generation, structured logging.
"""

import logging
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class Threshold:
    sensor_type: str
    low: Optional[float] = None
    high: Optional[float] = None

    def check(self, value: float) -> Optional[str]:
        if self.low is not None and value < self.low:
            return f"{self.sensor_type} {value} below threshold {self.low}"
        if self.high is not None and value > self.high:
            return f"{self.sensor_type} {value} above threshold {self.high}"
        return None


class ExponentialMovingAverage:
    """Simple EMA filter to smooth noisy sensor readings."""

    def __init__(self, alpha: float = 0.3):
        if not (0.0 < alpha <= 1.0):
            raise ValueError("alpha must be in (0, 1]")
        self._alpha = alpha
        self._value: Optional[float] = None

    def update(self, sample: float) -> float:
        if self._value is None:
            self._value = sample
        else:
            self._value = self._alpha * sample + (1 - self._alpha) * self._value
        return self._value

    @property
    def current(self) -> Optional[float]:
        return self._value


class DataProcessor:
    """
    Processes raw sensor samples: applies calibration offsets, EMA smoothing,
    and threshold checks. Emits alert callbacks when thresholds are breached.
    """

    def __init__(self):
        self._filters: dict = {}
        self._calibration_offsets: dict = {}
        self._thresholds: dict = {}
        self._alert_callbacks: list = []

    def set_calibration(self, sensor_id: str, offset: float):
        """Apply a fixed additive calibration offset to a sensor's raw readings."""
        self._calibration_offsets[sensor_id] = offset

    def set_threshold(self, sensor_type: str, low: Optional[float] = None, high: Optional[float] = None):
        self._thresholds[sensor_type] = Threshold(sensor_type, low, high)

    def register_alert_callback(self, callback):
        self._alert_callbacks.append(callback)

    def process(self, sensor_id: str, sensor_type: str, raw_value: float, unit: str, ema_alpha: float = 0.3) -> dict:
        """
        Process a single raw sample through calibration + smoothing + threshold checks.
        Returns a dict with raw, calibrated, and filtered values plus any alert.
        """
        offset = self._calibration_offsets.get(sensor_id, 0.0)
        calibrated = raw_value + offset

        if sensor_id not in self._filters:
            self._filters[sensor_id] = ExponentialMovingAverage(alpha=ema_alpha)
        filtered = self._filters[sensor_id].update(calibrated)

        alert_msg = None
        threshold = self._thresholds.get(sensor_type)
        if threshold:
            alert_msg = threshold.check(filtered)
            if alert_msg:
                self._dispatch_alert(sensor_id, sensor_type, alert_msg, filtered)

        return {
            "sensor_id": sensor_id,
            "sensor_type": sensor_type,
            "unit": unit,
            "raw_value": raw_value,
            "calibrated_value": round(calibrated, 3),
            "filtered_value": round(filtered, 3),
            "alert": alert_msg,
        }

    def _dispatch_alert(self, sensor_id: str, sensor_type: str, message: str, value: float):
        for cb in self._alert_callbacks:
            try:
                cb(sensor_id, sensor_type, message, value)
            except Exception as e:
                logger.error(f"Alert callback error: {e}")
