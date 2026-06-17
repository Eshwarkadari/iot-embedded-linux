"""
main.py - Service orchestrator for the Real-Time Embedded Linux IoT Monitoring system.

Wires together: SensorPoller (concurrent reads) -> DataProcessor (calibration/EMA/thresholds)
-> DataStore (ring buffer + SQLite) -> AlertDispatcher (HTTP/MQTT).

Run on Raspberry Pi:  python3 main.py
Run off-device (CI/dev, simulated sensors):  python3 main.py --simulate
"""

import argparse
import logging
import sys
import time

from data_processor import DataProcessor
from data_store import DataStore
from alert_dispatcher import AlertDispatcher, HTTPAlertSink
from sensor_poller import SensorPoller, SensorSource

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)-8s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("main")


def build_pipeline(webhook_url: str = None):
    poller = SensorPoller(poll_interval=2.0)

    # Simulated/real sensor sources (swap read_fn for ctypes call into C drivers on real HW)
    poller.add_source(SensorSource("DHT22-1", "temperature", "C", value_range=(18.0, 32.0)))
    poller.add_source(SensorSource("DHT22-1-HUM", "humidity", "%", value_range=(30.0, 70.0)))
    poller.add_source(SensorSource("BMP280-1", "pressure", "hPa", value_range=(990.0, 1025.0)))
    poller.add_source(SensorSource("HCSR04-1", "distance", "cm", value_range=(5.0, 200.0)))

    processor = DataProcessor()
    processor.set_calibration("DHT22-1", offset=-0.5)  # example calibration correction
    processor.set_threshold("temperature", low=10.0, high=35.0)
    processor.set_threshold("humidity", low=20.0, high=80.0)
    processor.set_threshold("pressure", low=980.0, high=1040.0)

    store = DataStore(db_path="sensor_data.db", ring_size=2000)

    dispatcher = AlertDispatcher()
    if webhook_url:
        dispatcher.add_sink(HTTPAlertSink(webhook_url))
    processor.register_alert_callback(
        lambda sid, stype, msg, val: dispatcher.dispatch(sid, stype, msg, val)
    )

    return poller, processor, store, dispatcher


def run(duration_s: float = 30.0, webhook_url: str = None):
    poller, processor, store, dispatcher = build_pipeline(webhook_url)
    poller.start()
    logger.info(f"Pipeline running for {duration_s}s (Ctrl+C to stop early)")

    start = time.time()
    try:
        while time.time() - start < duration_s:
            try:
                sample = poller.sample_queue.get(timeout=1.0)
            except Exception:
                continue

            result = processor.process(
                sample.sensor_id, sample.sensor_type, sample.value, sample.unit
            )
            store.record(
                sample.sensor_id, sample.sensor_type,
                result["filtered_value"], sample.unit,
            )
            logger.info(
                f"{sample.sensor_id:14s} raw={result['raw_value']:7.2f} "
                f"calibrated={result['calibrated_value']:7.2f} "
                f"filtered={result['filtered_value']:7.2f} {sample.unit}"
                + (f"  ALERT: {result['alert']}" if result["alert"] else "")
            )
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    finally:
        poller.stop()
        logger.info(f"Total readings stored: {store.db.count()}")
        logger.info(f"Sensor error counts: {poller.get_error_counts()}")
        store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="IoT sensor monitoring service")
    parser.add_argument("--duration", type=float, default=30.0, help="Run duration in seconds")
    parser.add_argument("--webhook", type=str, default=None, help="HTTP webhook URL for alerts")
    args = parser.parse_args()

    run(duration_s=args.duration, webhook_url=args.webhook)
