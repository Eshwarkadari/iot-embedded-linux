"""
alert_dispatcher.py - Dispatches alerts over HTTP webhook and/or MQTT.
Demonstrates: network transmission, retry-on-failure, graceful degradation
when network is unavailable (logs locally instead of crashing).
"""

import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class AlertEvent:
    sensor_id: str
    sensor_type: str
    message: str
    value: float
    timestamp: str = None

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now().isoformat()

    def to_json(self) -> str:
        return json.dumps({
            "sensor_id": self.sensor_id,
            "sensor_type": self.sensor_type,
            "message": self.message,
            "value": self.value,
            "timestamp": self.timestamp,
        })


class HTTPAlertSink:
    """Sends alerts to an HTTP webhook (e.g. Slack/Telegram bridge, custom API)."""

    def __init__(self, webhook_url: str, timeout: int = 5, max_retries: int = 2):
        self._url = webhook_url
        self._timeout = timeout
        self._max_retries = max_retries

    def send(self, event: AlertEvent) -> bool:
        body = event.to_json().encode("utf-8")
        for attempt in range(1, self._max_retries + 1):
            try:
                req = urllib.request.Request(
                    self._url, data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                    if 200 <= resp.status < 300:
                        return True
                    logger.warning(f"Webhook returned status {resp.status}")
            except (urllib.error.URLError, urllib.error.HTTPError) as e:
                logger.warning(f"Webhook send attempt {attempt} failed: {e}")
                time.sleep(0.5 * attempt)
        return False


class MQTTAlertSink:
    """
    Publishes alerts to an MQTT broker.
    Uses a thin wrapper so the module degrades gracefully if paho-mqtt isn't installed.
    """

    def __init__(self, broker_host: str, broker_port: int = 1883, topic: str = "iot/alerts"):
        self._broker_host = broker_host
        self._broker_port = broker_port
        self._topic = topic
        self._client = None
        self._connected = False
        self._init_client()

    def _init_client(self):
        try:
            import paho.mqtt.client as mqtt
            self._client = mqtt.Client()
            self._client.connect(self._broker_host, self._broker_port, keepalive=60)
            self._connected = True
            logger.info(f"MQTT connected to {self._broker_host}:{self._broker_port}")
        except ImportError:
            logger.warning("paho-mqtt not installed — MQTT alerts disabled. `pip install paho-mqtt`")
        except Exception as e:
            logger.warning(f"MQTT connection failed: {e}")

    def send(self, event: AlertEvent) -> bool:
        if not self._connected or not self._client:
            logger.debug("MQTT not connected — alert not sent")
            return False
        try:
            result = self._client.publish(self._topic, event.to_json(), qos=1)
            return result.rc == 0
        except Exception as e:
            logger.error(f"MQTT publish failed: {e}")
            return False


class AlertDispatcher:
    """
    Top-level alert dispatcher — fans out to all registered sinks (HTTP, MQTT, etc).
    Logs locally regardless of whether network sinks succeed, ensuring no alert is lost silently.
    """

    def __init__(self):
        self._sinks: list = []
        self._alert_log: list = []

    def add_sink(self, sink):
        self._sinks.append(sink)

    def dispatch(self, sensor_id: str, sensor_type: str, message: str, value: float):
        event = AlertEvent(sensor_id, sensor_type, message, value)
        self._alert_log.append(event)
        logger.warning(f"ALERT [{event.timestamp}] {sensor_id}: {message}")

        for sink in self._sinks:
            try:
                success = sink.send(event)
                if not success:
                    logger.error(f"{sink.__class__.__name__} failed to deliver alert for {sensor_id}")
            except Exception as e:
                logger.error(f"Sink {sink.__class__.__name__} raised exception: {e}")

    def get_recent_alerts(self, n: int = 20) -> list:
        return [
            {
                "sensor_id": a.sensor_id, "sensor_type": a.sensor_type,
                "message": a.message, "value": a.value, "timestamp": a.timestamp,
            }
            for a in self._alert_log[-n:]
        ]
