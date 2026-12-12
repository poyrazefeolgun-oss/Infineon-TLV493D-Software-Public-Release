import csv
import io
import json
import struct
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

import serial
from acquisition import Acquisition, CsvRecorder, PacketParser, FRAME


def packet(seq=0, ts=123, kind=1, errors=0, x=1.25):
    body = struct.pack("<4sBBHIIfffI", b"W2B6", 1, kind, 36, seq, ts, x, -2.5, 3.75, errors)
    return body + struct.pack("<I", zlib.crc32(body))


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.005)
    raise AssertionError("Timed out")


class AcquisitionTests(unittest.TestCase):
    def test_reassigned_usb_port_keeps_recording(self):
        port = "COM8"
        opened = []

        class OnePacketSerial:
            def __init__(self, name, *args, **kwargs):
                opened.append(name)
                self.payload = packet(len(opened), ts=10_000 * len(opened))

            @property
            def in_waiting(self):
                return len(self.payload)

            def reset_input_buffer(self):
                pass

            def read(self, count):
                chunk, self.payload = self.payload[:count], self.payload[count:]
                if not chunk:
                    time.sleep(.005)
                return chunk

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reassigned.csv"
            reader = Acquisition(port, serial_factory=OnePacketSerial, retry_after=.01,
                                 resolve_port=lambda previous: port)
            reader.start_logging(path)
            reader.start()
            try:
                wait_for(lambda: reader.total == 1)
                port = "COM12"
                reader.reconnect_event.set()
                wait_for(lambda: reader.total == 2)
            finally:
                reader.stop()
                reader.join(2)
            self.assertTrue(reader.recorder.done.wait(3))
            self.assertEqual(opened, ["COM8", "COM12"])
            self.assertEqual(reader.recorder.written, 2)
            events = [json.loads(line) for line in Path(f"{path}.events.jsonl").read_text().splitlines()]
            resumed, = [event for event in events if event["event"] == "stream_resumed"]
            self.assertEqual((resumed["port"], resumed["after_csv_rows"]), ("COM12", 1))

    def test_rollover_and_reset_have_distinct_plot_and_recording_events(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reset.csv"
            reader = Acquisition("fake", protocol="legacy", sample_hz=0)
            reader.start_logging(path)
            with patch("acquisition.time.monotonic") as clock:
                for ts, received_at in zip((0xFFFFF000, 1_000, 12_000_000, 420_000),
                                           (100, 100.01, 100.02, 100.42)):
                    clock.return_value = received_at
                    reader.accept_frame((1, None, ts, 1, 2, 3, 0))
            reader.stop_logging()
            self.assertTrue(reader.recorder.done.wait(3))
            snap = reader.snapshot()
            self.assertEqual(snap["resets"], 1)
            self.assertEqual([point[1] for point in snap["timeline"]],
                             ["", "", "Clock discontinuity", "Reset"])
            times = [point[0] for point in snap["timeline"]]
            self.assertEqual(times, sorted(set(times)))
            self.assertAlmostEqual(times[-1] - times[-2], 0.4)
            events = [json.loads(line) for line in Path(f"{path}.events.jsonl").read_text().splitlines()]
            reset, = [event for event in events if event["event"] == "device_reset"]
            self.assertEqual(reset["after_csv_rows"], 3)
            self.assertEqual(reset["micros"], 420_000)
            with path.open(newline="") as file:
                self.assertEqual(next(csv.reader(file)), ["Micros", "X_mT", "Y_mT", "Z_mT"])

    def test_repeated_legacy_packet_does_not_refresh_watchdog(self):
        reader = Acquisition("fake", protocol="legacy", sample_hz=200)
        frame = (1, None, 5000, 1, 2, 3, 0)
        self.assertTrue(reader.accept_frame(frame))
        last_sample = reader.last_sample
        self.assertFalse(reader.accept_frame(frame))
        self.assertEqual(reader.last_sample, last_sample)
        self.assertTrue(reader.accept_frame((1, None, 10000, 1, 2, 3, 0)))
        self.assertEqual(reader.output_total, 2)

    def test_split_frames_noise_and_crc(self):
        parser = PacketParser()
        bad = bytearray(packet(2))
        bad[19] ^= 1
        stream = b"startup text\n" + packet(1) + bad + packet(3)
        frames = []
        for i in range(0, len(stream), 7):
            frames.extend(parser.feed(stream[i:i+7]))
        self.assertEqual([f[1] for f in frames], [1, 3])
        self.assertEqual(parser.bad_bytes, len(b"startup text\n") + 36)
        self.assertLess(len(parser.buffer), FRAME.size)

    def test_status_is_not_a_sample_and_invalid_float_rejected(self):
        a = Acquisition("fake", sample_hz=0)
        a.accept_frame(PacketParser().feed(packet(kind=2, errors=10))[0])
        self.assertEqual(a.total, 0)
        self.assertEqual(a.sensor_errors, 10)
        self.assertEqual(PacketParser().feed(packet(x=float("nan"))), [])

    def test_legacy(self):
        frames = PacketParser("legacy").feed(struct.pack("<IfffB", 123, 1, 2, 3, 0xAF))
        self.assertEqual(frames, [(1, None, 123, 1, 2, 3, 0)])

    def test_bounded_ui_and_wrap_gap_detection(self):
        a = Acquisition("fake", sample_hz=0)
        a.accept_frame((1, 0xFFFFFFFF, 0xFFFFFFF0, 1, 2, 3, 0))
        a.accept_frame((1, 0, 100, 1, 2, 3, 0))
        self.assertEqual(a.missing, 0)
        a.accept_frame((1, 4, 1000, 1, 2, 3, 0))
        self.assertEqual(a.missing, 3)
        for i in range(5, 5000):
            a.accept_frame((1, i, i*1000, 1, 2, 3, 0))
        self.assertEqual(len(a.ui), 1000)
        self.assertIn("timestamp_wrap_or_reset", [e["event"] for e in a.snapshot()["events"]])

    def test_sample_modes_and_rollover(self):
        for hz, expected in ((100, 100), (200, 200), (1000, 1000), (0, 1000)):
            a = Acquisition("fake", sample_hz=hz)
            for i in range(1000):
                a.accept_frame((1, i, (0xFFFF0000 + i * 1000) & 0xFFFFFFFF, 1, 2, 3, 0))
            self.assertEqual(a.total, 1000)
            self.assertEqual(a.output_total, expected)
            self.assertEqual(len(a.snapshot()["samples"]), expected)
            a.accept_frame((1, 0, 50, 1, 2, 3, 0))
            self.assertEqual(a.output_total, expected + 1)

    def test_selection_and_recorded_mode_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "mode.csv")
            a = Acquisition("fake", sample_hz=200)
            a.start_logging(path)
            for i in range(1000):
                a.accept_frame((1, i, i * 1000, 1, 2, 3, 0))
            a.stop_logging()
            self.assertTrue(a.recorder.done.wait(3))
            self.assertEqual(a.recorder.written, 200)
            events = [json.loads(line) for line in Path(path + ".events.jsonl").read_text().splitlines()]
            self.assertEqual(events[0]["host_sample_hz"], 200)

    def test_csv_drain_events_and_header(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "data.csv")
            r = CsvRecorder(path)
            r.start()
            for i in range(1234):
                self.assertTrue(r.submit("sample", [i, 1, 2, 3]))
            r.submit("event", {"event": "gap"})
            r.stop()
            self.assertTrue(r.done.wait(5))
            self.assertEqual(r.error, "")
            with open(path) as f:
                rows = list(csv.reader(f))
            self.assertEqual(len(rows), 1235)
            self.assertEqual(rows[0], ["Micros", "X_mT", "Y_mT", "Z_mT"])
            events = [json.loads(line) for line in Path(path + ".events.jsonl").read_text().splitlines()]
            self.assertEqual(events[0]["after_csv_rows"], 1234)

    def test_queue_overflow_stops_recording_explicitly(self):
        r = CsvRecorder("unused", capacity=2)
        self.assertTrue(r.submit("sample", [1,2,3,4]))
        self.assertTrue(r.submit("sample", [2,2,3,4]))
        self.assertFalse(r.submit("sample", [3,2,3,4]))
        self.assertFalse(r.accepting)
        self.assertIn("incomplete", r.error)

    def test_disk_failure_and_slow_disk_do_not_block_acquisition(self):
        def fail(*args, **kwargs):
            raise OSError("disk full")
        r = CsvRecorder("unused", opener=fail)
        r.start()
        self.assertTrue(r.done.wait(1))
        self.assertIn("disk full", r.error)
        gate = threading.Event()
        entered = threading.Event()
        class SlowFile(io.StringIO):
            def write(self, value):
                entered.set()
                gate.wait(3)
                return super().write(value)
        r = CsvRecorder("unused", opener=lambda *a, **kw: SlowFile())
        r.start()
        self.assertTrue(entered.wait(1))
        a = Acquisition("fake", sample_hz=0)
        a.recorder = r
        start = time.monotonic()
        for i in range(1000):
            a.accept_frame((1, i, i*1000, 1, 2, 3, 0))
        self.assertEqual(len(a.snapshot()["samples"]), 1000)
        a.stop_logging()
        self.assertLess(time.monotonic() - start, .5)
        gate.set()
        self.assertTrue(r.done.wait(3))

    def test_silence_reopen_and_recording_continues(self):
        opens = []
        class FakeSerial:
            def __init__(self, *args, **kw):
                opens.append(self)
                self.sent = False
                self.in_waiting = 36
            def set_buffer_size(self, **kw): pass
            def reset_input_buffer(self): pass
            def close(self): pass
            def read(self, count):
                time.sleep(.005)
                if not self.sent:
                    self.sent = True
                    return packet(len(opens), ts=len(opens)*1000)
                return b""
        with tempfile.TemporaryDirectory() as d:
            a = Acquisition("fake", serial_factory=FakeSerial, sample_hz=0, stale_after=.03,
                            reopen_after=.08, retry_after=.01)
            a.start_logging(str(Path(d)/"data.csv"))
            a.start()
            wait_for(lambda: a.total >= 3)
            a.stop()
            a.join(1)
            self.assertFalse(a.is_alive())
            self.assertTrue(a.recorder.done.wait(2))
            self.assertEqual(a.recorder.written, a.total)
            self.assertEqual(a.recorder.error, "")
            self.assertGreaterEqual(len(opens), 3)

    def test_serial_exceptions_retried_and_cancelled(self):
        count = []
        def fail(*args, **kw):
            count.append(1)
            raise serial.SerialException("unplugged")
        a = Acquisition("fake", serial_factory=fail, retry_after=.01)
        a.start()
        wait_for(lambda: len(count) >= 3)
        a.stop()
        a.join(1)
        self.assertFalse(a.is_alive())
        self.assertIn("Connection lost", a.status)


if __name__ == "__main__":
    unittest.main()
