"""
data_store.py - Thread-safe storage layer for sensor readings.
Combines an in-memory ring buffer (fast, recent data) with SQLite persistence
(durable, queryable history). Demonstrates: threading.Lock, context managers,
parameterized queries (SQL injection safe), structured logging.
"""

import logging
import sqlite3
import threading
from collections import deque
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class SensorReading:
    sensor_id: str
    sensor_type: str
    value: float
    unit: str
    timestamp: datetime

    def to_dict(self) -> dict:
        d = asdict(self)
        d["timestamp"] = self.timestamp.isoformat()
        return d


class RingBuffer:
    """Thread-safe fixed-size ring buffer for the most recent N readings."""

    def __init__(self, maxlen: int = 1000):
        if maxlen <= 0:
            raise ValueError("maxlen must be positive")
        self._buffer: deque = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def push(self, reading: SensorReading):
        with self._lock:
            self._buffer.append(reading)

    def latest(self, n: int = 10) -> list:
        with self._lock:
            items = list(self._buffer)
        return items[-n:]

    def all(self) -> list:
        with self._lock:
            return list(self._buffer)

    def __len__(self):
        with self._lock:
            return len(self._buffer)


class SQLiteStore:
    """
    Durable storage for sensor readings using SQLite.
    Thread-safe via a single connection guarded by a lock
    (SQLite connections are not safely shared across threads otherwise).
    """

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS readings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sensor_id TEXT NOT NULL,
        sensor_type TEXT NOT NULL,
        value REAL NOT NULL,
        unit TEXT NOT NULL,
        timestamp TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_sensor_ts ON readings(sensor_id, timestamp);
    """

    def __init__(self, db_path: str = "sensor_data.db"):
        self._db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.executescript(self.SCHEMA)
        self._conn.commit()
        logger.info(f"SQLiteStore initialised at {db_path}")

    def insert(self, reading: SensorReading):
        if not reading.sensor_id or not reading.sensor_type:
            raise ValueError("sensor_id and sensor_type must be non-empty")
        with self._lock:
            self._conn.execute(
                "INSERT INTO readings (sensor_id, sensor_type, value, unit, timestamp) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    reading.sensor_id,
                    reading.sensor_type,
                    reading.value,
                    reading.unit,
                    reading.timestamp.isoformat(),
                ),
            )
            self._conn.commit()

    def query_recent(self, sensor_id: str, limit: int = 100) -> list:
        with self._lock:
            cursor = self._conn.execute(
                "SELECT sensor_id, sensor_type, value, unit, timestamp "
                "FROM readings WHERE sensor_id = ? "
                "ORDER BY timestamp DESC LIMIT ?",
                (sensor_id, limit),
            )
            rows = cursor.fetchall()
        return [
            {
                "sensor_id": r[0], "sensor_type": r[1],
                "value": r[2], "unit": r[3], "timestamp": r[4],
            }
            for r in rows
        ]

    def query_average(self, sensor_id: str, since_iso: Optional[str] = None) -> Optional[float]:
        with self._lock:
            if since_iso:
                cursor = self._conn.execute(
                    "SELECT AVG(value) FROM readings WHERE sensor_id = ? AND timestamp >= ?",
                    (sensor_id, since_iso),
                )
            else:
                cursor = self._conn.execute(
                    "SELECT AVG(value) FROM readings WHERE sensor_id = ?",
                    (sensor_id,),
                )
            row = cursor.fetchone()
        return row[0] if row and row[0] is not None else None

    def count(self) -> int:
        with self._lock:
            cursor = self._conn.execute("SELECT COUNT(*) FROM readings")
            return cursor.fetchone()[0]

    def close(self):
        with self._lock:
            self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class DataStore:
    """Combines RingBuffer (hot path) and SQLiteStore (durable history)."""

    def __init__(self, db_path: str = "sensor_data.db", ring_size: int = 1000):
        self.ring = RingBuffer(maxlen=ring_size)
        self.db = SQLiteStore(db_path=db_path)

    def record(self, sensor_id: str, sensor_type: str, value: float, unit: str):
        reading = SensorReading(
            sensor_id=sensor_id,
            sensor_type=sensor_type,
            value=value,
            unit=unit,
            timestamp=datetime.now(),
        )
        self.ring.push(reading)
        try:
            self.db.insert(reading)
        except sqlite3.Error as e:
            logger.error(f"Failed to persist reading: {e}")
        return reading

    def get_latest(self, n: int = 10) -> list:
        return [r.to_dict() for r in self.ring.latest(n)]

    def close(self):
        self.db.close()
