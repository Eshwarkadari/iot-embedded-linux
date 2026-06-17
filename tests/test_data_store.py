"""
test_data_store.py - Unit tests for RingBuffer, SQLiteStore, DataStore.
Uses temporary SQLite files to avoid touching real sensor_data.db.
"""

import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src", "python_services"))

from data_store import DataStore, RingBuffer, SensorReading, SQLiteStore


class TestRingBuffer(unittest.TestCase):

    def test_push_and_retrieve(self):
        rb = RingBuffer(maxlen=5)
        r = SensorReading("S1", "temperature", 25.0, "C", datetime.now())
        rb.push(r)
        self.assertEqual(len(rb), 1)

    def test_overflow_discards_oldest(self):
        rb = RingBuffer(maxlen=3)
        for i in range(5):
            rb.push(SensorReading("S1", "temperature", float(i), "C", datetime.now()))
        self.assertEqual(len(rb), 3)
        values = [r.value for r in rb.all()]
        self.assertEqual(values, [2.0, 3.0, 4.0])

    def test_latest_n(self):
        rb = RingBuffer(maxlen=10)
        for i in range(10):
            rb.push(SensorReading("S1", "temperature", float(i), "C", datetime.now()))
        latest3 = rb.latest(3)
        self.assertEqual([r.value for r in latest3], [7.0, 8.0, 9.0])

    def test_invalid_maxlen_raises(self):
        with self.assertRaises(ValueError):
            RingBuffer(maxlen=0)
        with self.assertRaises(ValueError):
            RingBuffer(maxlen=-1)


class TestSQLiteStore(unittest.TestCase):

    def setUp(self):
        self.tmpfile = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmpfile.close()
        self.store = SQLiteStore(db_path=self.tmpfile.name)

    def tearDown(self):
        self.store.close()
        os.unlink(self.tmpfile.name)

    def test_insert_and_count(self):
        r = SensorReading("S1", "temperature", 25.0, "C", datetime.now())
        self.store.insert(r)
        self.assertEqual(self.store.count(), 1)

    def test_insert_empty_sensor_id_raises(self):
        r = SensorReading("", "temperature", 25.0, "C", datetime.now())
        with self.assertRaises(ValueError):
            self.store.insert(r)

    def test_query_recent_returns_correct_sensor(self):
        self.store.insert(SensorReading("S1", "temperature", 25.0, "C", datetime.now()))
        self.store.insert(SensorReading("S2", "humidity", 50.0, "%", datetime.now()))
        results = self.store.query_recent("S1")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["sensor_id"], "S1")

    def test_query_average(self):
        for v in [10.0, 20.0, 30.0]:
            self.store.insert(SensorReading("S1", "temperature", v, "C", datetime.now()))
        avg = self.store.query_average("S1")
        self.assertEqual(avg, 20.0)

    def test_query_average_no_data_returns_none(self):
        avg = self.store.query_average("NONEXISTENT")
        self.assertIsNone(avg)

    def test_query_recent_respects_limit(self):
        for i in range(20):
            self.store.insert(SensorReading("S1", "temperature", float(i), "C", datetime.now()))
        results = self.store.query_recent("S1", limit=5)
        self.assertEqual(len(results), 5)


class TestDataStore(unittest.TestCase):

    def setUp(self):
        self.tmpfile = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmpfile.close()
        self.store = DataStore(db_path=self.tmpfile.name, ring_size=10)

    def tearDown(self):
        self.store.close()
        os.unlink(self.tmpfile.name)

    def test_record_writes_to_both_layers(self):
        self.store.record("S1", "temperature", 25.0, "C")
        self.assertEqual(len(self.store.ring), 1)
        self.assertEqual(self.store.db.count(), 1)

    def test_get_latest_returns_dicts(self):
        self.store.record("S1", "temperature", 25.0, "C")
        latest = self.store.get_latest(1)
        self.assertEqual(len(latest), 1)
        self.assertIn("timestamp", latest[0])
        self.assertIsInstance(latest[0]["timestamp"], str)


if __name__ == "__main__":
    unittest.main()
