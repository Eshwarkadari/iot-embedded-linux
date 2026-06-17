"""
sensor_poller.py - Multi-threaded concurrent sensor polling service.
Demonstrates: threading, producer-consumer with queue.Queue, graceful shutdown,
input validation, structured logging, simulated hardware fallback.
"""

import logging
import queue
import random
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger(__name__)


@dataclass
class RawSensorSample:
    sensor_id: str
    sensor_type: str
    value: float
    unit: str


class SensorSource:
    """
    Abstracts a physical (or simulated) sensor read.
    In production this would call into ctypes bindings for the C drivers
    (gpio_driver / i2c_driver / uart_driver) via a shared library or subprocess.
    Falls back to a realistic simulation when hardware is unavailable —
    useful for CI/CD and development off-device.
    """

    def __init__(self, sensor_id: str, sensor_type: str, unit: str,
                 read_fn: Optional[Callable[[], float]] = None,
                 value_range: tuple = (15.0, 35.0)):
        self.sensor_id = sensor_id
        self.sensor_type = sensor_type
        self.unit = unit
        self._read_fn = read_fn
        self._value_range = value_range
        self._last_value = sum(value_range) / 2

    def read(self) -> RawSensorSample:
        try:
            if self._read_fn:
                value = self._read_fn()
            else:
                value = self._simulate_reading()
            return RawSensorSample(self.sensor_id, self.sensor_type, value, self.unit)
        except Exception as e:
            logger.error(f"Sensor {self.sensor_id} read failed: {e}")
            raise

    def _simulate_reading(self) -> float:
        """Random-walk simulation — bounded within value_range."""
        lo, hi = self._value_range
        step = random.uniform(-0.5, 0.5)
        self._last_value = max(lo, min(hi, self._last_value + step))
        return round(self._last_value, 2)


class SensorPoller:
    """
    Polls multiple SensorSource instances concurrently, each in its own thread,
    and pushes validated samples onto a shared thread-safe queue for downstream processing.
    """

    def __init__(self, poll_interval: float = 2.0, queue_maxsize: int = 500):
        self._poll_interval = poll_interval
        self._sources: list = []
        self._sample_queue: "queue.Queue[RawSensorSample]" = queue.Queue(maxsize=queue_maxsize)
        self._threads: list = []
        self._stop_event = threading.Event()
        self._error_counts: dict = {}
        self._lock = threading.Lock()

    def add_source(self, source: SensorSource):
        self._sources.append(source)
        with self._lock:
            self._error_counts[source.sensor_id] = 0

    @property
    def sample_queue(self) -> "queue.Queue[RawSensorSample]":
        return self._sample_queue

    def start(self):
        if self._threads:
            logger.warning("Poller already started")
            return
        self._stop_event.clear()
        for source in self._sources:
            t = threading.Thread(target=self._poll_loop, args=(source,), daemon=True, name=f"poll-{source.sensor_id}")
            t.start()
            self._threads.append(t)
        logger.info(f"Started polling {len(self._sources)} sensors at {self._poll_interval}s interval")

    def stop(self, timeout: float = 5.0):
        self._stop_event.set()
        for t in self._threads:
            t.join(timeout=timeout)
        self._threads.clear()
        logger.info("Sensor poller stopped")

    def _poll_loop(self, source: SensorSource):
        max_consecutive_errors = 5
        consecutive_errors = 0

        while not self._stop_event.is_set():
            try:
                sample = source.read()
                if not self._validate_sample(sample):
                    logger.warning(f"Rejected out-of-range sample from {sample.sensor_id}: {sample.value}")
                else:
                    try:
                        self._sample_queue.put(sample, timeout=1.0)
                    except queue.Full:
                        logger.warning("Sample queue full — dropping oldest reading")
                        try:
                            self._sample_queue.get_nowait()
                            self._sample_queue.put_nowait(sample)
                        except queue.Empty:
                            pass
                consecutive_errors = 0
            except Exception as e:
                consecutive_errors += 1
                with self._lock:
                    self._error_counts[source.sensor_id] += 1
                logger.error(f"[{source.sensor_id}] poll error ({consecutive_errors}): {e}")
                if consecutive_errors >= max_consecutive_errors:
                    logger.critical(
                        f"Sensor {source.sensor_id} failed {max_consecutive_errors} times in a row — backing off"
                    )
                    time.sleep(self._poll_interval * 5)
                    consecutive_errors = 0

            self._stop_event.wait(self._poll_interval)

    @staticmethod
    def _validate_sample(sample: RawSensorSample) -> bool:
        """Basic input validation — sanity bounds depend on sensor type."""
        if sample.value is None:
            return False
        bounds = {
            "temperature": (-40.0, 85.0),
            "humidity": (0.0, 100.0),
            "pressure": (300.0, 1100.0),
            "distance": (0.0, 400.0),
        }
        lo, hi = bounds.get(sample.sensor_type, (-1e9, 1e9))
        return lo <= sample.value <= hi

    def get_error_counts(self) -> dict:
        with self._lock:
            return dict(self._error_counts)
