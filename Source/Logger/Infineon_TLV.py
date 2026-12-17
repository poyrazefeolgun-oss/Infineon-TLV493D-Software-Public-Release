import math
import sys
import serial
import serial.tools.list_ports
from collections import deque

import numpy as np
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QComboBox,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QFileDialog,
    QMessageBox,
    QFrame,
)

from PyQt6.QtCore import QSettings, QSignalBlocker, Qt, QTimer
import pyqtgraph as pg


from acquisition import Acquisition
from plot_history import PlotHistory, WINDOW_SECONDS, auto_limit
import logging
import logging.handlers
import os
from pathlib import Path
import queue
import time
from datetime import datetime

UI_REFRESH_MS = 100
VERSION = "2.5"
BOARD_NAMES = {"legacy": "A1B6", "w2b6": "W2B6"}
AXIS_COLORS = ("#FF8C83", "#5CDBB7", "#A3B8FF")
STYLE = """
QMainWindow { background: #10151d; }
QWidget { color: #e7edf6; font-family: 'Segoe UI'; font-size: 13px; }
QLabel#title { font-size: 26px; font-weight: 650; }
QLabel#section { font-size: 16px; font-weight: 650; }
QLabel#muted { color: #a6b4c7; }
QLabel#readout { font-size: 26px; font-weight: 650; font-family: Consolas; }
QFrame#panel { background: #17202c; border: 1px solid #2b3748; border-radius: 8px; }
QPushButton, QComboBox {
    background: #202b39; border: 1px solid #36455a; border-radius: 5px;
    padding: 6px 10px; min-height: 19px;
}
QPushButton:hover, QComboBox:hover { background: #2b3b50; }
QPushButton:focus, QComboBox:focus, QListWidget:focus { border: 1px solid #93b8ff; }
QPushButton#primary { background: #a3bfff; color: #101c38; border-color: #a3bfff; font-weight: 650; }
QPushButton#primary:hover { background: #bfd1ff; }
QPushButton#primary:focus { border-color: #ffffff; }
QPushButton:checked { background: #405575; border-color: #7798ca; }
QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled {
    background: #202a36; border-color: #2d3848; color: #77859a;
}
QListWidget, QComboBox QAbstractItemView {
    background: #101720; border: 1px solid #354357; border-radius: 5px;
    selection-background-color: #304971; selection-color: #ffffff;
}
QListWidget::item { padding: 7px; }
"""
LOG = logging.getLogger("magnetic_logger")


def resolve_usb_port(usb_serial, previous_port):
    matches = [p.device for p in serial.tools.list_ports.comports() if p.serial_number == usb_serial]
    if previous_port in matches:
        return previous_port
    return matches[0] if len(matches) == 1 else None


def configure_logging():
    folder = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BioIRL" / "MagneticLogger"
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        folder / "diagnostics.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    messages = queue.SimpleQueue()
    listener = logging.handlers.QueueListener(messages, handler)
    LOG.setLevel(logging.INFO)
    LOG.addHandler(logging.handlers.QueueHandler(messages))
    listener.start()
    return listener, folder / "diagnostics.log"


class MagnetGUI(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle(f"Bio-IRL Magnetic Field Logger {VERSION}")
        self.resize(1080, 840)
        self.setStyleSheet(STYLE)

        self.history = PlotHistory()
        self.event_markers = deque(maxlen=2048)
        self.plot_markers = {}

        self.thread = None
        self.settings = QSettings("BioIRL", "MagneticLogger")
        self._ports = {}
        self._active_usb_serial = None
        self._displayed_port = None
        self._profile_saved = False
        self._closing = False
        self._stopping = False
        self._rate_total = 0
        self._rate_selected = 0
        self._rate_recorder = None
        self._rate_written = 0
        self._rate_at = time.monotonic()
        self._snapshot = None
        self._last_record_error = ""

        self.pages = QStackedWidget()
        self.setCentralWidget(self.pages)

        self.welcome_page = self.build_welcome_page()
        self.pages.addWidget(self.welcome_page)

        self.measurement_page = self.build_measurement_page()
        self.pages.addWidget(self.measurement_page)

        # Timers
        self.ui_timer = QTimer(self)
        self.ui_timer.timeout.connect(self.refresh_ui)

        self.hz_timer = QTimer(self)
        self.hz_timer.timeout.connect(self.refresh_hz)
        self.ui_timer.start(UI_REFRESH_MS)
        self.hz_timer.start(1000)

        self.refresh_ports()
        self.pages.setCurrentWidget(self.welcome_page)

    def build_measurement_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(10)

        head = QHBoxLayout()
        self.btn_back = QPushButton("‹ Setup")
        self.btn_back.clicked.connect(self.return_to_welcome)
        head.addWidget(self.btn_back)
        head.addWidget(QLabel("Live measurements", objectName="title"))
        self.board_status = QLabel("—", objectName="muted")
        head.addWidget(self.board_status)
        head.addStretch()

        self.port_box = QComboBox()
        self.port_box.setAccessibleName("Serial port")
        self.port_box.currentTextChanged.connect(self.select_port)
        head.addWidget(self.port_box)
        self.btn_refresh = QPushButton("Refresh ports")
        self.btn_refresh.clicked.connect(self.refresh_ports)
        head.addWidget(self.btn_refresh)
        self.btn_conn = QPushButton("Connect")
        self.btn_conn.clicked.connect(self.toggle_connection)
        head.addWidget(self.btn_conn)
        self.btn_reconnect = QPushButton("Reconnect")
        self.btn_reconnect.clicked.connect(self.reconnect_sensor)
        self.btn_reconnect.setEnabled(False)
        head.addWidget(self.btn_reconnect)
        layout.addLayout(head)

        self.stream_status = QLabel("Disconnected")
        self.stream_status.setWordWrap(True)
        self.rate_lbl = QLabel("Incoming: —  |  Selected: —  |  Saved: —", objectName="muted")
        self.rate_lbl.setWordWrap(True)
        layout.addWidget(self.stream_status)
        layout.addWidget(self.rate_lbl)

        readouts = QHBoxLayout()
        readouts.setSpacing(10)

        def add_readout(title, color):
            card = QFrame(objectName="panel")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(12, 4, 12, 4)
            card_layout.addWidget(QLabel(title, objectName="muted"))
            card_layout.addStretch()
            value = QLabel("—", objectName="readout")
            value.setStyleSheet(f"color: {color};")
            value.setAccessibleName(f"{title} in millitesla")
            card_layout.addWidget(value)
            card_layout.addWidget(QLabel("mT", objectName="muted"))
            readouts.addWidget(card, 1)
            return value

        self.field_values = [add_readout(f"{axis} field", color) for axis, color in zip("XYZ", AXIS_COLORS)]
        self.magnitude_value = add_readout("Magnitude", "#FFD18C")
        self.magnitude_value.setToolTip("Total field magnitude |B| = √(X² + Y² + Z²)")
        layout.addLayout(readouts)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Field history", objectName="section"))
        self.range_warning = QLabel("")
        self.range_warning.setStyleSheet("color: #ffd18c;")
        controls.addWidget(self.range_warning)
        controls.addStretch()
        controls.addWidget(QLabel("Window", objectName="muted"))
        self.window_box = QComboBox()
        self.window_box.setAccessibleName("Plot time window")
        for seconds in WINDOW_SECONDS:
            self.window_box.addItem(f"{seconds} s", seconds)
        window = self.settings.value("plot/window_seconds", 10, type=int)
        self.window_box.setCurrentIndex(max(0, self.window_box.findData(window)))
        controls.addWidget(self.window_box)
        controls.addWidget(QLabel("Scale", objectName="muted"))
        self.scale_box = QComboBox()
        self.scale_box.setAccessibleName("Shared vertical scale")
        self.scale_box.setToolTip("All three axes use the same vertical range.")
        for label, limit in (("Auto", 0), ("±5 mT", 5), ("±35 mT", 35), ("±100 mT", 100)):
            self.scale_box.addItem(label, limit)
        scale = self.settings.value("plot/scale_mt", 0, type=int)
        self.scale_box.setCurrentIndex(max(0, self.scale_box.findData(scale)))
        controls.addWidget(self.scale_box)
        self.pause_view = QPushButton("Pause plot")
        self.pause_view.setCheckable(True)
        self.pause_view.setToolTip("Pause the plots while live readings and recording continue.")
        self.pause_view.toggled.connect(self.toggle_plot_pause)
        controls.addWidget(self.pause_view)
        layout.addLayout(controls)

        self.plots = tuple(self.setup_plot(axis, color) for axis, color in zip("XYZ", AXIS_COLORS))
        self.pw_x, self.pw_y, self.pw_z = self.plots
        self.pw_z.setLabel("bottom", "Elapsed time (s)", color="#a6b4c7")
        for plot in self.plots[:-1]:
            plot.setXLink(self.pw_z)
            plot.getAxis("bottom").setStyle(showValues=False)
            plot.getAxis("bottom").setHeight(8)
        for plot in self.plots:
            layout.addWidget(plot, 1)
        self.window_box.currentIndexChanged.connect(self.apply_plot_settings)
        self.scale_box.currentIndexChanged.connect(self.apply_plot_settings)
        self.render_plots()

        diagnostics = QHBoxLayout()
        self.bad_lbl = QLabel("Discarded bytes: —  ·  Missing frames: —  ·  Sensor errors: —", objectName="muted")
        self.bad_lbl.setToolTip("Missing-frame and sensor-error counters are reported by the W2B6 protocol.")
        diagnostics.addWidget(self.bad_lbl)
        diagnostics.addStretch()
        self.recovery_status = QLabel("Resets: 0  ·  Last recovery: —", objectName="muted")
        diagnostics.addWidget(self.recovery_status)
        layout.addLayout(diagnostics)

        footer = QFrame(objectName="panel")
        recording = QHBoxLayout(footer)
        recording.setContentsMargins(12, 8, 10, 8)
        self.record_status = QLabel("Not recording")
        self.record_status.setWordWrap(True)
        recording.addWidget(self.record_status, 1)
        self.btn_log = QPushButton("Start recording", objectName="primary")
        self.btn_log.setEnabled(False)
        self.btn_log.clicked.connect(self.handle_recording_button)
        recording.addWidget(self.btn_log)
        layout.addWidget(footer)
        return page

    def build_welcome_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(12)
        layout.addStretch()

        title = QLabel("Magnetic Field Logger", objectName="title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        subtitle = QLabel("Bio-Integrated Robotics Lab", objectName="muted")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(subtitle)

        panel = QFrame(objectName="panel")
        panel.setMaximumWidth(660)
        panel.setMinimumWidth(440)
        setup = QVBoxLayout(panel)
        setup.setContentsMargins(20, 16, 20, 16)
        setup.setSpacing(10)

        port_row = QHBoxLayout()
        port_row.addWidget(QLabel("Serial device", objectName="section"))
        port_row.addStretch()
        self.btn_welcome_refresh = QPushButton("Refresh ports")
        self.btn_welcome_refresh.clicked.connect(self.refresh_ports)
        port_row.addWidget(self.btn_welcome_refresh)
        setup.addLayout(port_row)

        self.welcome_port_list = QListWidget()
        self.welcome_port_list.setAccessibleName("Connected serial devices")
        self.welcome_port_list.setMinimumHeight(95)
        self.welcome_port_list.setMaximumHeight(115)
        self.welcome_port_list.currentItemChanged.connect(self.select_welcome_port)
        setup.addWidget(self.welcome_port_list)
        self.port_status = QLabel("Connect the sensor board and refresh the port list.", objectName="muted")
        self.port_status.setWordWrap(True)
        setup.addWidget(self.port_status)

        fields = QHBoxLayout()
        configs = QVBoxLayout()
        board_label = QLabel("Board")
        self.protocol_box = QComboBox()
        board_label.setBuddy(self.protocol_box)
        self.protocol_box.setAccessibleName("Board type")
        self.protocol_box.addItem("TLV493D-A1B6", "legacy")
        self.protocol_box.addItem("TLE493D-W2B6", "w2b6")
        self.protocol_box.setItemData(0, "Original 17-byte protocol", Qt.ItemDataRole.ToolTipRole)
        self.protocol_box.setItemData(1, "Checksummed W2B6 protocol", Qt.ItemDataRole.ToolTipRole)
        configs.addWidget(board_label)
        configs.addWidget(self.protocol_box)
        fields.addLayout(configs, 1)

        sampling = QVBoxLayout()
        sample_label = QLabel("Saved sample rate")
        self.sample_mode = QComboBox()
        sample_label.setBuddy(self.sample_mode)
        self.sample_mode.setAccessibleName("Saved sample rate")
        self.sample_mode.addItem("200 Hz", 200)
        self.sample_mode.addItem("100 Hz", 100)
        self.sample_mode.addItem("Up to 1,000 Hz", 1000)
        self.sample_mode.addItem("Full incoming stream", 0)
        self.sample_mode.setToolTip("Controls sample selection for the plots and CSV.")
        sampling.addWidget(sample_label)
        sampling.addWidget(self.sample_mode)
        fields.addLayout(sampling, 1)
        setup.addLayout(fields)

        actions = QHBoxLayout()
        actions.addStretch()
        self.btn_measure = QPushButton("Measure", objectName="primary")
        self.btn_measure.clicked.connect(self.begin_measurement)
        actions.addWidget(self.btn_measure)
        setup.addLayout(actions)
        layout.addWidget(panel, 0, Qt.AlignmentFlag.AlignHCenter)

        credits = QLabel("Poyraz Olgun · Advised by Fatih Kocabas", objectName="muted")
        credits.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(credits)
        repo_link = QLabel(
            '<a style="color:#a3bfff" href="https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release">'
            "Firmware and source code</a>"
        )
        repo_link.setAlignment(Qt.AlignmentFlag.AlignCenter)
        repo_link.setOpenExternalLinks(True)
        layout.addWidget(repo_link)
        layout.addStretch()
        return page

    def refresh_ports(self):
        current = self.port_box.currentText()
        previous_usb_serial = self._ports.get(current)
        usb_serial = (previous_usb_serial if current else
                      self.settings.value("last_usb_serial", "", type=str))
        ports = list(serial.tools.list_ports.comports())
        self._ports = {p.device: p.serial_number for p in ports}
        if self.thread is not None:
            current = self.thread.port
        elif current not in self._ports or self._ports[current] != usb_serial:
            matches = [p.device for p in ports if usb_serial and p.serial_number == usb_serial]
            if len(matches) == 1:
                current = matches[0]

        with QSignalBlocker(self.port_box), QSignalBlocker(self.welcome_port_list):
            self.port_box.clear()
            self.welcome_port_list.clear()
            for p in ports:
                self.port_box.addItem(p.device)
                description = p.description if p.description != "n/a" else "Serial device"
                item = QListWidgetItem(f"{p.device}   -   {description}")
                item.setData(Qt.ItemDataRole.UserRole, p.device)
                self.welcome_port_list.addItem(item)

            index = self.port_box.findText(current)
            if index < 0 and ports and self.thread is None:
                index = 0
            self.port_box.setCurrentIndex(index)
            self.welcome_port_list.setCurrentRow(index)
        self.btn_measure.setEnabled(index >= 0)
        if self.thread is None:
            selected = self.port_box.currentText()
            if not current or selected != current or self._ports.get(selected) != previous_usb_serial:
                self.load_profile(selected)

    def select_welcome_port(self, current, previous):
        if current is None:
            return
        self.port_box.setCurrentText(current.data(Qt.ItemDataRole.UserRole))

    def select_port(self, port):
        if self.thread is None:
            with QSignalBlocker(self.welcome_port_list):
                self.welcome_port_list.setCurrentRow(self.port_box.findText(port))
            self.load_profile(port)

    def load_profile(self, port):
        usb_serial = self._ports.get(port)
        key = f"boards/{usb_serial}"
        protocol = self.settings.value(f"{key}/protocol", "", type=str) if usb_serial else ""
        if protocol in BOARD_NAMES:
            self.protocol_box.setCurrentIndex(self.protocol_box.findData(protocol))
            rate = self.settings.value(f"{key}/sample_hz", 200, type=int)
            index = self.sample_mode.findData(rate)
            if index >= 0:
                self.sample_mode.setCurrentIndex(index)
            self.port_status.setText(f"{port} · Loaded saved {BOARD_NAMES[protocol]} settings.")
        elif port:
            self.port_status.setText(f"{port} · Confirm the board type before measuring.")
        else:
            self.port_status.setText("No COM ports found. Connect the sensor board and refresh.")

    def begin_measurement(self):
        if self.port_box.currentText() == "":
            QMessageBox.warning(self, "No Port", "No serial port selected.")
            return

        self.pages.setCurrentWidget(self.measurement_page)
        if self.thread is None:
            self.toggle_connection()

    def return_to_welcome(self):
        if self.thread:
            self.toggle_connection()

        self.refresh_ports()
        self.pages.setCurrentWidget(self.welcome_page)

    def setup_plot(self, axis, color):
        plot = pg.PlotWidget(background="#131c27")
        plot.setMenuEnabled(False)
        plot.hideButtons()
        plot.setMouseEnabled(x=False, y=False)
        plot.disableAutoRange()
        plot.getAxis("left").setWidth(66)
        for side in ("left", "bottom"):
            plot.getAxis(side).setTextPen(pg.mkPen("#a6b4c7"))
            plot.getAxis(side).setPen(pg.mkPen("#40536a"))
        plot.setLabel("left", f"{axis} (mT)", color=color)
        plot.showGrid(x=True, y=True, alpha=0.22)
        plot.plot_item = plot.plot(pen=pg.mkPen(color, width=1.4))
        plot.plot_item.setDownsampling(auto=True, method="peak")
        return plot

    def toggle_connection(self):
        if self.thread is not None:
            if not self._stopping:
                self.thread.stop()
                self._stopping = True
                self.btn_conn.setEnabled(False)
                self.btn_conn.setText("Disconnecting...")
            return
        port = self.port_box.currentText()
        if not port:
            QMessageBox.warning(self, "No Port", "No serial port selected.")
            return
        self.history.clear()
        self.event_markers.clear()
        self.pause_view.setChecked(False)
        self.render_plots()
        self.update_field_values()
        self._rate_total = 0
        self._rate_selected = 0
        self._rate_recorder = None
        self._rate_written = 0
        self._rate_at = time.monotonic()
        self._last_record_error = ""
        self._stopping = False
        self._snapshot = None
        self.sample_mode.setEnabled(False)
        self._active_usb_serial = self._ports.get(port)
        usb_serial = self._active_usb_serial
        self._displayed_port = port
        self._profile_saved = False
        resolver = None if not usb_serial else lambda previous: resolve_usb_port(usb_serial, previous)
        protocol = self.protocol_box.currentData()
        self.thread = Acquisition(port, protocol, sample_hz=self.sample_mode.currentData(),
                                  resolve_port=resolver)
        self.thread.start()
        self.board_status.setText(BOARD_NAMES[protocol])
        self.recovery_status.setText("Resets: 0 | Last recovery: —")
        self.protocol_box.setEnabled(False)
        self.port_box.setEnabled(False)
        self.btn_conn.setText("Disconnect")
        self.btn_conn.setEnabled(True)
        self.btn_reconnect.setEnabled(True)
        self.record_status.setText("Not recording")
        self.record_status.setToolTip("")
        self.set_style_if_changed(self.record_status, "")
        self.rate_lbl.setText("Incoming: —  |  Selected: —  |  Saved: —")

    def reconnect_sensor(self):
        if self.thread and not self._stopping:
            self.thread.event("manual_reconnect")
            self.thread.reconnect_event.set()

    def handle_recording_button(self):
        if not self.thread or self._stopping:
            return
        recorder = self.thread.recorder
        if recorder and not recorder.done.is_set():
            self.thread.stop_logging()
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Create Record File", "", "CSV Files (*.csv)")
        if fn:
            if not fn.lower().endswith(".csv"):
                fn += ".csv"
            if Path(fn).exists() and QMessageBox.question(
                self, "Replace CSV?", f"{fn} already exists. Replace it?"
            ) != QMessageBox.StandardButton.Yes:
                return
            self._last_record_error = ""
            self.thread.start_logging(fn)

    @staticmethod
    def set_style_if_changed(widget, style):
        # Qt stylesheet changes trigger repolishing and layout work.
        if widget.styleSheet() != style:
            widget.setStyleSheet(style)

    def update_field_values(self, fields=(None, None, None)):
        for label, value in zip(self.field_values, fields):
            if value is None:
                label.setText("—")
            else:
                label.setText(f"{(0.0 if abs(value) < .0005 else value):+.3f}")
        self.magnitude_value.setText("—" if None in fields else f"{math.hypot(*fields):.3f}")

    def apply_plot_settings(self):
        self.settings.setValue("plot/window_seconds", self.window_box.currentData())
        self.settings.setValue("plot/scale_mt", self.scale_box.currentData())
        self.render_plots()

    def toggle_plot_pause(self, paused):
        self.pause_view.setText("Resume plot" if paused else "Pause plot")
        self.window_box.setEnabled(not paused)
        self.scale_box.setEnabled(not paused)
        if not paused:
            self.render_plots()

    def plot_samples(self, samples):
        if not samples:
            return
        rows = []
        for elapsed, marker, x, y, z in samples:
            if marker:
                self.event_markers.append((elapsed, marker))
                rows.append((elapsed, np.nan, np.nan, np.nan))
            rows.append((elapsed, x, y, z))
        self.history.append(rows)
        self.update_field_values(samples[-1][2:])
        if not self.pause_view.isChecked():
            self.render_plots()

    def render_plots(self):
        last = self.history.latest
        left = max(0, last - self.window_box.currentData())
        data = self.history.window(left)
        peaks = np.nanmax(np.abs(data[:, 1:]), axis=0, initial=0)
        fixed = self.scale_box.currentData()
        limit = fixed or auto_limit(peaks)
        clipped = [axis for axis, peak in zip("XYZ", peaks) if peak > limit]
        self.range_warning.setText(f"Outside range: {', '.join(clipped)}" if clipped else "")

        self.pw_z.setXRange(left, max(1, last), padding=0)
        for axis, plot in enumerate(self.plots, start=1):
            plot.setYRange(-limit, limit, padding=0)
            plot.plot_item.setData(data[:, 0], data[:, axis], connect="finite")

        earliest = max(left, data[0, 0]) if len(data) else last
        markers = [(elapsed, label) for elapsed, label in self.event_markers if elapsed >= earliest][-20:]
        for marker in self.plot_markers.keys() - set(markers):
            for plot, line in zip(self.plots, self.plot_markers.pop(marker)):
                plot.removeItem(line)
        for elapsed, label in markers:
            key = (elapsed, label)
            if key not in self.plot_markers:
                self.plot_markers[key] = self.add_plot_marker(elapsed, label)

    def add_plot_marker(self, elapsed, label):
        lines = []
        for i, plot in enumerate(self.plots):
            line = pg.InfiniteLine(pos=elapsed, movable=False,
                                   pen=pg.mkPen("#ffd18c", style=Qt.PenStyle.DashLine),
                                   label=label if i == 0 else None,
                                   labelOpts={"color": "#ffd18c", "position": 0.84})
            plot.addItem(line, ignoreBounds=True)
            lines.append(line)
        return lines

    def refresh_ui(self):
        if self.thread is None:
            return
        snap = self.thread.snapshot()
        self._snapshot = snap
        for event in snap["events"]:
            LOG.info("%s", event)
        if snap["port"] != self._displayed_port:
            self._displayed_port = snap["port"]
            self.board_status.setText(BOARD_NAMES[self.thread.protocol])
            self.refresh_ports()
        age = time.monotonic() - snap["last_sample"] if snap["last_sample"] else None
        fresh = snap["connected"] and age is not None and age < 3 and self.thread.is_alive()
        self.stream_status.setText(
            f'{snap["status"]} | Last measurement: '
            + (f"{age:.1f} s ago" if age is not None else "none received")
        )
        self.set_style_if_changed(self.stream_status, "color: #55e88a;" if fresh else "color: #ffbb55;")
        reports_errors = self.thread.protocol == "w2b6"
        missing = snap["missing"] if reports_errors else "—"
        sensor_errors = snap["sensor_errors"] if reports_errors else "—"
        self.bad_lbl.setText(f'Discarded bytes: {snap["bad_bytes"]}  ·  Missing frames: {missing}'
                             f'  ·  Sensor errors: {sensor_errors}')
        recovery = snap["last_recovery"]
        local_time = datetime.fromisoformat(recovery).astimezone().strftime("%H:%M:%S") if recovery else "—"
        self.recovery_status.setText(f"Resets: {snap['resets']}  ·  Last recovery: {local_time}")
        samples = snap["timeline"]
        if samples:
            if self._active_usb_serial and not self._profile_saved:
                key = f"boards/{self._active_usb_serial}"
                self.settings.setValue(f"{key}/protocol", self.thread.protocol)
                self.settings.setValue(f"{key}/sample_hz", self.thread.sample_hz)
                self.settings.setValue("last_usb_serial", self._active_usb_serial)
                self.settings.sync()
                self._profile_saved = True
            self.plot_samples(samples)
        elif not fresh:
            self.update_field_values()

        recorder = snap["recorder"]
        pending = recorder is not None and not recorder.done.is_set()
        if recorder:
            if recorder.error:
                self.record_status.setText(recorder.error + f" | Rows written: {recorder.written:,}")
                self.set_style_if_changed(self.record_status, "color: #ff6666;")
                if self._last_record_error != recorder.error:
                    LOG.error("%s (%s)", recorder.error, recorder.path)
                    self._last_record_error = recorder.error
            else:
                phase = ("Recording" if recorder.ready else "Opening recording") if recorder.accepting else (
                    "Saving" if pending else "Saved")
                if recorder.accepting and not fresh:
                    phase += " - waiting for measurements"
                self.record_status.setText(
                    f"{phase}  ·  {recorder.written:,} rows  ·  {Path(recorder.path).name}")
                self.record_status.setToolTip(recorder.path)
                self.set_style_if_changed(self.record_status, "color: #ffb9b4;" if recorder.accepting else "")
        accepting = pending and recorder.accepting
        self.btn_log.setText("Stop recording" if accepting else ("Saving…" if pending else "Start recording"))
        self.btn_log.setEnabled(not self._stopping and (accepting or (fresh and not pending)))
        self.set_style_if_changed(self.btn_log,
            "QPushButton:enabled { background: #ffaaa4; color: #391a18; border-color: #ffaaa4; }"
            if accepting else "")
        if self._stopping:
            self.stream_status.setText("Disconnecting; waiting for acquisition and CSV saving to finish")
        if not self.thread.is_alive() and not pending:
            if not self._stopping:
                LOG.error("Acquisition ended: %s", snap["status"])
            else:
                self.stream_status.setText("Disconnected")
            self.thread = None
            self._stopping = False
            self.sample_mode.setEnabled(True)
            self.protocol_box.setEnabled(True)
            self.port_box.setEnabled(True)
            self.btn_conn.setEnabled(True)
            self.btn_conn.setText("Connect")
            self.btn_reconnect.setEnabled(False)
            self.btn_log.setEnabled(False)
            self.rate_lbl.setText("Incoming: —  |  Selected: —  |  Saved: —")
            self.update_field_values()
            if self._closing:
                self.close()

    def refresh_hz(self):
        if self.thread is None or self._snapshot is None:
            return
        now = time.monotonic()
        total, selected = self._snapshot["total"], self._snapshot["output_total"]
        interval = max(now - self._rate_at, 0.001)
        incoming_rate = (total - self._rate_total) / interval
        selected_rate = (selected - self._rate_selected) / interval
        recorder = self._snapshot["recorder"]
        saved = "—"
        written = recorder.written if recorder else 0
        if recorder and recorder.ready and recorder.accepting:
            duration = interval if recorder is self._rate_recorder else max(now - recorder.started_at, .001)
            previous = self._rate_written if recorder is self._rate_recorder else 0
            saved = f"{(written - previous) / duration:,.0f} rows/s"
        self._rate_total, self._rate_selected, self._rate_at = total, selected, now
        self._rate_recorder, self._rate_written = recorder, written
        self.rate_lbl.setText(f"Incoming: {incoming_rate:,.0f} packets/s | Selected: {selected_rate:,.0f} samples/s | Saved: {saved}")

    def closeEvent(self, event):
        if self.thread:
            self._closing = True
            if not self._stopping:
                self.toggle_connection()
            event.ignore()
        else:
            event.accept()


if __name__ == "__main__":
    log_listener, log_path = configure_logging()
    app = QApplication(sys.argv)
    def report_exception(kind, value, tb):
        LOG.error("Unhandled GUI exception", exc_info=(kind, value, tb))
        if "gui" in globals():
            gui.stream_status.setText(f"Application error: {value}. See {log_path}")
    sys.excepthook = report_exception

    gui = MagnetGUI()
    gui.show()

    LOG.info("Logger %s started; diagnostics: %s", VERSION, log_path)
    exit_code = app.exec()
    log_listener.stop()
    sys.exit(exit_code)

