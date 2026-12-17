"""Exercise Qt timers under continuously backlogged serial input and CSV writes."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import math
import tempfile
import time
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtCore import QSettings, QTimer
from PyQt6.QtWidgets import QApplication
from acquisition import Acquisition
from Infineon_TLV import MagnetGUI, resolve_usb_port
from plot_history import PlotHistory
from test_acquisition import packet

class GuiLoadTests(unittest.TestCase):
    def test_plot_history_windows_survive_ring_wrap(self):
        history = PlotHistory(capacity=4)
        history.append([(i, i, i, i) for i in range(3)])
        history.append([(i, i, i, i) for i in range(3, 6)])
        self.assertEqual(history.size, 4)
        self.assertEqual(history.latest, 5)
        self.assertEqual(history.window(0)[:, 0].tolist(), [2, 3, 4, 5])
        self.assertEqual(history.window(3)[:, 0].tolist(), [3, 4, 5])

    def test_plot_window_scale_and_pause_keep_live_input(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "plot.ini"), QSettings.Format.IniFormat)
            with patch("Infineon_TLV.QSettings", return_value=settings), \
                    patch("serial.tools.list_ports.comports", return_value=[]):
                gui = MagnetGUI()
                try:
                    self.assertEqual(gui.magnitude_value.text(), "—")
                    gui.plot_samples([(1., "", -20., 0., 0.), (8., "", 1., 2., 3.), (11., "", 50., 0., 0.)])
                    self.assertEqual(gui.magnitude_value.text(), "50.000")
                    self.assertEqual(gui.pw_z.viewRange()[0], [1., 11.])
                    self.assertEqual(gui.pw_x.viewRange()[1], [-100., 100.])
                    gui.window_box.setCurrentIndex(gui.window_box.findData(5))
                    gui.scale_box.setCurrentIndex(gui.scale_box.findData(35))
                    self.assertEqual(gui.pw_z.viewRange()[0], [6., 11.])
                    self.assertEqual(gui.pw_z.viewRange()[1], [-35., 35.])
                    self.assertEqual(gui.range_warning.text(), "Outside range: X")
                    gui.pause_view.setChecked(True)
                    gui.plot_samples([(15., "", 4., -2., 1.)])
                    self.assertEqual(gui.pw_z.viewRange()[0], [6., 11.])
                    self.assertEqual(gui.field_values[0].text(), "+4.000")
                    self.assertEqual(gui.magnitude_value.text(), "4.583")
                    gui.pause_view.setChecked(False)
                    self.assertEqual(gui.pw_z.viewRange()[0], [10., 15.])
                    self.assertEqual(settings.value("plot/window_seconds", type=int), 5)
                    self.assertEqual(settings.value("plot/scale_mt", type=int), 35)
                    gui.update_field_values((0., 0., 0.))
                    self.assertEqual(gui.magnitude_value.text(), "0.000")
                    gui.update_field_values()
                    self.assertEqual(gui.magnitude_value.text(), "—")
                finally:
                    gui.close()

    def test_usb_profile_follows_reassigned_port_and_reset_draws_a_gap(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "test.ini"), QSettings.Format.IniFormat)
            settings.setValue("last_usb_serial", "board-b")
            settings.setValue("boards/board-b/protocol", "w2b6")
            settings.setValue("boards/board-b/sample_hz", 100)
            ports = [SimpleNamespace(device="COM13", serial_number="board-a", description="USB"),
                     SimpleNamespace(device="COM19", serial_number="board-b", description="USB")]
            with patch("Infineon_TLV.QSettings", return_value=settings), \
                    patch("serial.tools.list_ports.comports", side_effect=lambda: ports):
                gui = MagnetGUI()
                try:
                    self.assertEqual(gui.port_box.currentText(), "COM19")
                    self.assertEqual(gui.protocol_box.currentData(), "w2b6")
                    self.assertEqual(gui.sample_mode.currentData(), 100)
                    self.assertEqual(resolve_usb_port("board-b", "COM13"), "COM19")
                    self.assertIsNone(resolve_usb_port("missing-board", "COM13"))
                    gui.plot_samples([(0.1, "", 1, 2, 3), (0.5, "Reset", 2, 3, 4)])
                    self.assertEqual(len(gui.plot_markers), 1)
                    self.assertTrue(math.isnan(gui.history.window(0)[1, 1]))
                    recorder = SimpleNamespace(written=30, ready=True, accepting=True, started_at=10)
                    gui.thread = SimpleNamespace()
                    gui._snapshot = {"total": 350, "output_total": 200, "recorder": recorder}
                    gui._rate_at = 10
                    with patch("Infineon_TLV.time.monotonic", return_value=11):
                        gui.refresh_hz()
                    self.assertIn("350 packets/s | Selected: 200 samples/s | Saved: 30 rows/s",
                                  gui.rate_lbl.text())
                finally:
                    gui.thread = None
                    gui.close()

    def test_timers_remain_responsive_under_serial_backlog(self):
        app = QApplication.instance() or QApplication([])
        class BusySerial:
            def __init__(self, *args, **kwargs):
                self.seq = 0
                self.in_waiting = 8192
            def set_buffer_size(self, **kwargs): pass
            def reset_input_buffer(self): pass
            def close(self): pass
            def read(self, count):
                frames = b"".join(packet(i, ts=(i * 1000) & 0xFFFFFFFF)
                                  for i in range(self.seq, self.seq + 200))
                self.seq += 200
                return frames
        with tempfile.TemporaryDirectory() as folder, patch("serial.tools.list_ports.comports", return_value=[]):
            settings = QSettings(str(Path(folder) / "load.ini"), QSettings.Format.IniFormat)
            with patch("Infineon_TLV.QSettings", return_value=settings):
                gui = MagnetGUI()
            gui.window_box.setCurrentIndex(gui.window_box.findData(60))
            gui.pages.setCurrentWidget(gui.measurement_page)
            gui.show()
            a = Acquisition("fake", serial_factory=BusySerial, sample_hz=200)
            gui.thread = a
            a.start_logging(str(Path(folder) / "load.csv"))
            a.start()
            beats = []
            timer = QTimer()
            timer.timeout.connect(lambda: beats.append(time.monotonic()))
            timer.start(20)
            end = time.monotonic() + float(os.environ.get("LOGGER_SOAK_SECONDS", "5"))
            try:
                while time.monotonic() < end:
                    app.processEvents()
                    time.sleep(.001)
                self.assertGreater(a.total, 10000)
                self.assertGreater(len(beats), 50)
                self.assertLess(max(b - a for a, b in zip(beats, beats[1:])), .5)
                self.assertGreater(gui.history.size, 0)
                self.assertLessEqual(gui.history.size, len(gui.history.data))
                self.assertEqual(a.recorder.error, "")
            finally:
                timer.stop()
                a.stop()
                a.join(2)
                self.assertTrue(a.recorder.done.wait(5))
                gui.thread = None
                gui.close()
            self.assertEqual(a.recorder.written, a.output_total)

if __name__ == "__main__":
    unittest.main()
