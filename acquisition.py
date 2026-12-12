"""Bounded acquisition and asynchronous CSV recording, independent of Qt."""
import csv
import json
import math
import queue
import struct
import threading
import time
import zlib
from collections import deque
from datetime import datetime, timezone

import serial

BAUD = 1_000_000
MAGIC = b"W2B6"
FRAME = struct.Struct("<4sBBHIIfffII")  # 36 bytes; CRC32 covers first 32
LEGACY = struct.Struct("<IfffB")


class PacketParser:
    def __init__(self, protocol="w2b6"):
        self.protocol = protocol
        self.buffer = bytearray()
        self.bad_bytes = 0

    def feed(self, data):
        self.buffer.extend(data)
        frames = []
        size = FRAME.size if self.protocol == "w2b6" else LEGACY.size
        while len(self.buffer) >= size:
            if self.protocol == "w2b6":
                if self.buffer[:4] != MAGIC:
                    offset = self.buffer.find(MAGIC, 1)
                    discard = offset if offset >= 0 else len(self.buffer) - 3
                    del self.buffer[:discard]
                    self.bad_bytes += discard
                    continue
                p = FRAME.unpack_from(self.buffer)
                valid = (p[1] == 1 and p[2] in (1, 2) and p[3] == size
                         and zlib.crc32(self.buffer[:32]) == p[-1])
                kind, seq, ts, x, y, z, errors = p[2], p[4], p[5], *p[6:9], p[9]
            else:
                ts, x, y, z, footer = LEGACY.unpack_from(self.buffer)
                kind, seq, errors = 1, None, 0
                valid = footer == 0xAF
            if kind == 1:
                valid = valid and all(math.isfinite(v) and abs(v) < 1000 for v in (x, y, z))
            if not valid:
                del self.buffer[0]
                self.bad_bytes += 1
                continue
            del self.buffer[:size]
            frames.append((kind, seq, ts, x, y, z, errors))
        return frames


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class CsvRecorder(threading.Thread):
    """Sole owner of the files. Callers never perform or wait for disk I/O."""
    def __init__(self, path, capacity=20000, opener=open):
        super().__init__(daemon=True, name="csv-writer")
        self.path, self.opener = str(path), opener
        self.items = queue.Queue(maxsize=capacity)
        self.lock = threading.Lock()
        self.accepting = True
        self.ready = False
        self.done = threading.Event()
        self.error = ""
        self.written = 0
        self.started_at = time.monotonic()

    def submit(self, kind, value):
        with self.lock:
            if not self.accepting:
                return False
            try:
                self.items.put_nowait((kind, value))
                return True
            except queue.Full:
                self.error = "Recording queue filled: disk too slow. Recording is incomplete."
                self.accepting = False
                return False

    def stop(self):
        with self.lock:
            self.accepting = False

    def run(self):
        try:
            with self.opener(self.path, "w", newline="", encoding="utf-8") as output:
                with self.opener(self.path + ".events.jsonl", "w", encoding="utf-8") as events:
                    writer = csv.writer(output)
                    writer.writerow(["Micros", "X_mT", "Y_mT", "Z_mT"])
                    output.flush()
                    self.ready = True
                    flushed = time.monotonic()
                    while True:
                        with self.lock:
                            finished = not self.accepting and self.items.empty()
                        if finished:
                            break
                        try:
                            kind, value = self.items.get(timeout=0.1)
                            if kind == "sample":
                                writer.writerow(value)
                                self.written += 1
                            else:
                                events.write(json.dumps(dict(value, after_csv_rows=self.written)) + "\n")
                        except queue.Empty:
                            pass
                        if time.monotonic() - flushed >= 1:
                            output.flush()
                            events.flush()
                            flushed = time.monotonic()
                    events.write(json.dumps({"event": "recording_end", "rows": self.written,
                                             "error": self.error, "utc": utc_now()}) + "\n")
                    output.flush()
                    events.flush()
        except Exception as exc:
            self.error = f"Recording incomplete: {exc}"
        finally:
            self.stop()
            self.done.set()


class Acquisition(threading.Thread):
    def __init__(self, port, protocol="w2b6", serial_factory=serial.Serial,
                 stale_after=3.0, reopen_after=10.0, retry_after=1.0, sample_hz=200,
                 resolve_port=None):
        super().__init__(daemon=True, name="serial-reader")
        if sample_hz not in (0, 100, 200, 1000):
            raise ValueError("sample_hz must be 0 (full stream), 100, 200, or 1000")
        self.sample_hz = sample_hz
        self.output_total = 0
        self._output_elapsed = 0
        self._output_ts = None
        self._output_seq = None
        self._elapsed_s = 0.0
        self._resume_pending = False
        self._gap_pending = False
        self.resets = 0
        self.last_recovery = None
        self.port, self.protocol = port, protocol
        self.serial_factory = serial_factory
        self.resolve_port = resolve_port
        self.stale_after, self.reopen_after, self.retry_after = stale_after, reopen_after, retry_after
        self.stop_event = threading.Event()
        self.reconnect_event = threading.Event()
        self.lock = threading.Lock()
        self.ui = deque(maxlen=1000)
        self.events = deque(maxlen=256)
        self.recorder = None
        self.total = self.bad_bytes = self.missing = self.sensor_errors = 0
        self.last_sample = None
        self.status = "Connecting"
        self.connected = False
        self.last_seq = self.last_ts = None

    def event(self, name, detail=""):
        item = {"utc": utc_now(), "event": name, "detail": detail}
        with self.lock:
            self._publish_event(item)

    def _publish_event(self, item):
        self.events.append(item)
        if self.recorder:
            self.recorder.submit("event", item)

    def set_status(self, status):
        with self.lock:
            changed = self.status != status
            self.status = status
        if changed:
            self.event("connection", status)

    def start_logging(self, path):
        with self.lock:
            if self.recorder and not self.recorder.done.is_set():
                return False
            self.recorder = CsvRecorder(path)
            self.recorder.submit("event", {"utc": utc_now(), "event": "recording_start",
                                          "port": self.port, "protocol": self.protocol,
                                          "host_sample_hz": self.sample_hz,
                                          "rate_scope": "host selection; firmware rate unchanged"})
            self.recorder.start()
        return True

    def stop_logging(self):
        with self.lock:
            if self.recorder:
                self.recorder.stop()

    def stop(self):
        self.event("disconnect_requested")
        self.stop_event.set()
        self.stop_logging()

    def snapshot(self):
        with self.lock:
            result = dict(total=self.total, output_total=self.output_total, bad_bytes=self.bad_bytes, missing=self.missing,
                          sensor_errors=self.sensor_errors, last_sample=self.last_sample,
                          status=self.status, connected=self.connected, port=self.port,
                          samples=[sample[2:] for sample in self.ui], timeline=list(self.ui),
                          events=list(self.events), recorder=self.recorder, resets=self.resets,
                          last_recovery=self.last_recovery)
            self.ui.clear()
            self.events.clear()
        return result

    def accept_frame(self, frame):
        kind, seq, ts, x, y, z, errors = frame
        # Replayed A1B6 packets must not keep the stream watchdog alive.
        # Field values can legitimately stay constant while device time advances.
        if self.protocol == "legacy" and ts == self.last_ts:
            return False
        if seq is not None and self.last_seq is not None:
            delta = (seq - self.last_seq) & 0xFFFFFFFF
            if delta != 1:
                if 1 < delta < 0x80000000:
                    with self.lock:
                        self.missing += delta - 1
                    self._gap_pending = True
                    self.event("missing_frames", str(delta - 1))
                else:
                    self.event("sequence_restart", f"{self.last_seq} -> {seq}")
        self.last_seq = seq
        if self.last_ts is not None and ts < self.last_ts:
            self.event("timestamp_wrap_or_reset", f"{self.last_ts} -> {ts}")
        self.last_ts = ts
        if errors != self.sensor_errors:
            self.event("sensor_errors", str(errors))
        with self.lock:
            self.sensor_errors = errors
        if kind == 2:
            code = int(round(x))
            messages = {
                1: "W2B6 initialization failed: sensor did not respond over I2C",
                2: "W2B6 configuration failed: sensitivity write was not acknowledged",
                3: "W2B6 read failed: incomplete or missing I2C register response",
                4: "W2B6 data-invalid flags reported by sensor",
                5: "W2B6 fuse-parity validation failed",
                6: "W2B6 returned a non-finite measurement",
                7: "No W2B6 acknowledged at addresses A0, A1, A2, or A3 after power-up and I2C reset",
            }
            detail = messages.get(code, f"W2B6 sensor error code {code}")
            address_names = {
                0: "A0 (7-bit 0x35)",
                1: "A1 (7-bit 0x22)",
                2: "A2 (7-bit 0x78)",
                3: "A3 (7-bit 0x44)",
            }
            address = address_names.get(int(round(y)))
            if address and code != 7:
                detail += f" at detected address {address}"
            self.set_status(f"{detail}; firmware is attempting recovery")
            return False
        with self.lock:
            now = time.monotonic()
            host_gap = now - self.last_sample if self.last_sample is not None else 0
            self.total += 1
            self.last_sample = now
            # Select by device time rather than host arrival: USB often batches frames.
            # Unsigned subtraction handles the ~71-minute micros() rollover.
            delta = ((ts - self._output_ts) & 0xFFFFFFFF) if self._output_ts is not None else 0
            sequence_reset = (seq is not None and self._output_seq is not None
                              and ((seq - self._output_seq) & 0xFFFFFFFF) >= 0x80000000)
            # The legacy stream has no sequence number. A startup timestamp after
            # a backward jump is a likely reset unless the stream crossed wrap.
            legacy_reset = (seq is None and self._output_ts is not None
                            and ts < self._output_ts and ts <= 5_000_000
                            and delta > max(1_000_000, host_gap * 1_000_000 + 100_000)
                            and self._output_ts - ts >= 100_000)
            restarted = sequence_reset or legacy_reset
            invalid_delta = delta >= 0x80000000 or delta > max(10_000_000, host_gap * 1_000_000 + 100_000)
            resumed = self._resume_pending
            gap = self._gap_pending or host_gap >= self.stale_after
            marker = ("Reset" if restarted else "Reconnected" if resumed else
                      "Clock discontinuity" if invalid_delta else "Gap" if gap else "")
            if self._output_ts is not None:
                self._elapsed_s += (max(host_gap, 0.000001) if restarted or resumed or invalid_delta
                                    else max(delta / 1_000_000, 0.000001))
            if marker:
                names = {"Reset": "device_reset", "Reconnected": "stream_resumed",
                         "Clock discontinuity": "clock_discontinuity", "Gap": "measurement_gap"}
                item = {"event": names[marker], "utc": utc_now(), "elapsed_s": round(self._elapsed_s, 6),
                        "receipt_gap_s": round(host_gap, 6), "previous_micros": self._output_ts,
                        "micros": ts, "port": self.port}
                if restarted or resumed:
                    self.resets += int(restarted)
                    self.last_recovery = item["utc"]
                self._publish_event(item)
            self._resume_pending = self._gap_pending = False
            first = self._output_ts is None or bool(marker)
            self._output_ts, self._output_seq = ts, seq
            self._output_elapsed = 0 if first else self._output_elapsed + delta
            period = 1_000_000 // self.sample_hz if self.sample_hz else 0
            if first or not period or self._output_elapsed >= period:
                self._output_elapsed = self._output_elapsed % period if period else 0
                self.output_total += 1
                self.ui.append((self._elapsed_s, marker, x, y, z))
                if self.recorder:
                    self.recorder.submit("sample", [ts, x, y, z])
        self.set_status("Live")
        return True

    def run(self):
        try:
            while not self.stop_event.is_set():
                ser = None
                try:
                    if self.resolve_port is not None:
                        port = self.resolve_port(self.port)
                        if port is None:
                            self.set_status("Waiting for the selected USB device")
                            self.stop_event.wait(self.retry_after)
                            continue
                        if port != self.port:
                            self.event("port_changed", f"{self.port} -> {port}")
                            self.port = port
                    self.set_status(f"Connecting to {self.port}")
                    ser = self.serial_factory(self.port, BAUD, timeout=0.05, write_timeout=0.2)
                    try:
                        ser.set_buffer_size(rx_size=262144)
                    except (AttributeError, OSError, serial.SerialException):
                        pass
                    ser.reset_input_buffer()
                    parser = PacketParser(self.protocol)
                    self.last_ts = self.last_seq = None
                    self._resume_pending = self.last_sample is not None
                    bytes_since_sample = 0
                    last_valid = time.monotonic()
                    self.reconnect_event.clear()
                    with self.lock:
                        self.connected = True
                    self.set_status("Port open; waiting for sensor measurements")
                    while not self.stop_event.is_set() and not self.reconnect_event.is_set():
                        data = ser.read(min(max(ser.in_waiting, 1), 8192))
                        bytes_since_sample += len(data)
                        before = parser.bad_bytes
                        for frame in parser.feed(data):
                            if self.accept_frame(frame):
                                last_valid = time.monotonic()
                                bytes_since_sample = 0
                        with self.lock:
                            self.bad_bytes += parser.bad_bytes - before
                        # A continuously full serial buffer must not monopolize Python
                        # execution and starve the Qt event loop / CSV worker.
                        self.stop_event.wait(0.001)
                        age = time.monotonic() - last_valid
                        if age >= self.reopen_after:
                            self.event("stream_timeout", f"{bytes_since_sample} bytes since last valid measurement; reopening {self.port}")
                            break
                        if age >= self.stale_after:
                            self.set_status("NO MEASUREMENTS - check board/firmware; reconnecting if silence continues")
                except (OSError, serial.SerialException) as exc:
                    self.set_status(f"Connection lost: {exc}. Retrying {self.port}")
                finally:
                    with self.lock:
                        self.connected = False
                    if ser is not None:
                        try:
                            ser.close()
                        except (OSError, serial.SerialException):
                            pass
                if not self.stop_event.is_set():
                    self.stop_event.wait(self.retry_after)
        except Exception as exc:
            self.set_status(f"Acquisition stopped unexpectedly: {exc}")
            self.event("acquisition_failure", repr(exc))
        finally:
            self.event("acquisition_stopped")
            self.stop_logging()


