
import math
import time

from collections import deque

import numpy as np
import pyqtgraph as pg

from PySide6.QtCore import Slot, QTimer

from PySide6.QtWidgets import (
    QWidget, QLabel, QFrame,
    QVBoxLayout, QHBoxLayout,
    QGridLayout, QComboBox,
    QPushButton
)


METRICS = {
    "temperature": (
        "ТЕМПЕРАТУРА", "°C", "#E19A59"
    ),
    "humidity": (
        "ВОЛОГІСТЬ", "%", "#6BA7DC"
    ),
    "pressure_mmhg": (
        "АТМОСФЕРНИЙ ТИСК",
        "мм рт. ст.", "#9CB7CF"
    ),
    "gas_kohms": (
        "ОПІР ГАЗОВОГО СЕНСОРА",
        "кОм", "#72BC92"
    ),
    "iaq": (
        "ІНДЕКС ЯКОСТІ ПОВІТРЯ / IAQ",
        "", "#C6A0E5"
    ),
    "motion": (
        "ДАТЧИК РУХУ / AM312",
        "", "#D9C175"
    )
}


class SensorChart(QFrame):

    MAX_POINTS = 50000
    MAX_HISTORY_SECONDS = 3600

    def __init__(
        self, title, unit, color, motion=False
    ):

        super().__init__()

        self.motion = motion
        self.unit = unit
        self.color = color

        self.dirty = False

        self.timestamps = deque(
            maxlen=self.MAX_POINTS
        )

        self.values = deque(
            maxlen=self.MAX_POINTS
        )

        self.setObjectName("panel")

        layout = QVBoxLayout(self)

        layout.setContentsMargins(
            12, 10, 12, 10
        )

        layout.setSpacing(5)

        header = QHBoxLayout()

        title_label = QLabel(title)
        title_label.setObjectName("metricTitle")

        self.current_value = QLabel("--")

        self.current_value.setStyleSheet(
            f"color: {color};"
            "font-family: Consolas;"
            "font-size: 18px;"
        )

        header.addWidget(title_label)
        header.addStretch()
        header.addWidget(self.current_value)

        layout.addLayout(header)

        time_axis = pg.DateAxisItem(
            orientation="bottom"
        )

        self.plot = pg.PlotWidget(
            axisItems={"bottom": time_axis}
        )

        self.plot.setBackground("#1B1E22")
        self.plot.setMinimumHeight(145)

        self.plot.showGrid(
            x=True, y=True, alpha=0.18
        )

        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()

        self.plot.setMouseEnabled(
            x=True,
            y=not motion
        )

        self.plot.setLabel("left", unit)

        for side in ("left", "bottom"):

            axis = self.plot.getAxis(side)

            axis.setPen(
                pg.mkPen("#555B64")
            )

            axis.setTextPen(
                pg.mkPen("#9CA3AF")
            )

        self.curve = self.plot.plot(
            [],
            [],
            pen=pg.mkPen(
                color=color,
                width=1
            ),
            antialias=False
        )

        self.curve.setClipToView(True)

        if not self.motion:

            self.curve.setDownsampling(
                auto=True,
                method="peak"
            )

        if self.motion:

            self.plot.setYRange(
                -0.15, 1.15, padding=0
            )

            self.plot.getAxis("left").setTicks(
                [[(0, "0"), (1, "1")]]
            )

        layout.addWidget(self.plot)

    def add_value(self, value, timestamp):

        self.timestamps.append(timestamp)
        self.values.append(value)

        self.trim_history(timestamp)

        if self.motion:

            text = (
                "РУХ" if value == 1
                else "НЕМАЄ"
            )

            self.current_value.setText(text)

        elif self.unit:

            self.current_value.setText(
                f"{value:.1f} {self.unit}"
            )

        else:

            self.current_value.setText(
                f"{value:.0f}"
            )

        self.dirty = True

    def trim_history(self, now):

        cutoff = (
            now - self.MAX_HISTORY_SECONDS
        )

        while (
            len(self.timestamps) > 1
            and self.timestamps[1] < cutoff
        ):

            self.timestamps.popleft()
            self.values.popleft()

    def redraw(self):

        if not self.dirty:
            return

        if not self.isVisible():
            return

        self.dirty = False

        if not self.timestamps:

            self.curve.setData([], [])

            return

        x = np.asarray(
            self.timestamps,
            dtype=np.float64
        )

        y = np.asarray(
            self.values,
            dtype=np.float64
        )

        if self.motion and len(x) > 1:

            step_x = np.repeat(x, 2)[1:]
            step_y = np.repeat(y, 2)[:-1]

            self.curve.setData(
                step_x, step_y
            )

        else:

            self.curve.setData(x, y)

    def set_period(self, seconds, now=None):

        if now is None:
            now = time.time()

        self.plot.setXRange(
            now - seconds,
            now,
            padding=0
        )

    def clear_data(self):

        self.timestamps.clear()
        self.values.clear()

        self.dirty = False

        self.curve.setData([], [])
        self.current_value.setText("--")


class ChartsPage(QWidget):

    def __init__(self, mqtt_client):

        super().__init__()

        self.auto_follow = True
        self.charts = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 12, 0, 0)
        root.setSpacing(12)

        toolbar = QHBoxLayout()

        title = QLabel("LIVE TELEMETRY")
        title.setObjectName("subtitle")

        self.period_selector = QComboBox()

        periods = [
            ("Остання 1 хвилина", 60),
            ("Останні 5 хвилин", 300),
            ("Останні 15 хвилин", 900),
            ("Останні 30 хвилин", 1800),
            ("Остання 1 година", 3600)
        ]

        for label, seconds in periods:

            self.period_selector.addItem(
                label, seconds
            )

        self.period_selector.setCurrentIndex(1)

        self.period_selector.currentIndexChanged.connect(
            self.update_period
        )

        self.refresh_selector = QComboBox()
        for seconds in (1, 2, 5, 10):
            self.refresh_selector.addItem(f"{seconds} с", seconds)
        self.refresh_selector.setToolTip("Інтервал оновлення графіків; приймання MQTT не змінюється")

        self.follow_button = QPushButton(
            "LIVE: ON"
        )

        self.follow_button.clicked.connect(
            self.toggle_follow
        )

        clear_button = QPushButton(
            "Очистити графіки"
        )

        clear_button.clicked.connect(
            self.clear_charts
        )

        toolbar.addWidget(title)
        toolbar.addStretch()
        toolbar.addWidget(self.period_selector)
        toolbar.addWidget(QLabel("Оновлення:"))
        toolbar.addWidget(self.refresh_selector)
        toolbar.addWidget(self.follow_button)
        toolbar.addWidget(clear_button)

        root.addLayout(toolbar)

        grid = QGridLayout()
        grid.setSpacing(10)

        for index, (key, info) in enumerate(
            METRICS.items()
        ):

            title, unit, color = info

            chart = SensorChart(
                title,
                unit,
                color,
                motion=(key == "motion")
            )

            self.charts[key] = chart

            grid.addWidget(
                chart,
                index // 2,
                index % 2
            )

        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        root.addLayout(grid)

        self.info_label = QLabel(
            "Очікування нових вимірювань..."
        )

        self.info_label.setObjectName("footer")

        root.addWidget(self.info_label)

        self.iaq_note = QLabel(
            "IAQ: архів може містити вимірювання "
            "до переходу на Bosch BSEC."
        )

        self.iaq_note.setObjectName("footer")
        self.iaq_note.setWordWrap(True)

        root.addWidget(self.iaq_note)

        mqtt_client.data_received.connect(
            self.receive_data
        )

        self.refresh_timer = QTimer(self)

        self.refresh_timer.timeout.connect(
            self.refresh_charts
        )

        self.refresh_selector.currentIndexChanged.connect(self.update_refresh_interval)
        self.refresh_timer.start(self.refresh_selector.currentData() * 1000)

        self.update_period()

    @Slot(str, str, bool)
    def receive_data(self, topic, payload, retained):

        if retained:
            return

        if topic not in self.charts:
            return

        try:

            value = float(payload)

        except ValueError:
            return

        if not math.isfinite(value):
            return

        if topic == "motion" and value not in (0, 1):
            return

        if topic == "iaq" and not 0 <= value <= 500:
            return

        if topic == "humidity" and not 0 <= value <= 100:
            return

        timestamp = time.time()

        self.charts[topic].add_value(
            value,
            timestamp
        )

    def refresh_charts(self):

        if not self.isVisible():
            return

        now = time.time()

        for chart in self.charts.values():

            previous_count = len(
                chart.timestamps
            )

            chart.trim_history(now)

            if len(chart.timestamps) != previous_count:
                chart.dirty = True

            chart.redraw()

        if self.auto_follow:

            self.update_period()

        count = len(
            self.charts["temperature"].values
        )

        self.info_label.setText(
            f"Температурних вимірювань "
            f"у буфері: {count}"
            "  |  BSEC / LP"
            f"  |  Графіки: {self.refresh_selector.currentData()} с"
        )

    def update_refresh_interval(self, *args):
        seconds = self.refresh_selector.currentData()
        if seconds is not None:
            self.refresh_timer.start(seconds * 1000)
            self.refresh_charts()

    def update_period(self, *args):

        seconds = self.period_selector.currentData()

        if seconds is None:
            return

        now = time.time()

        for chart in self.charts.values():

            chart.set_period(
                seconds, now
            )

    def load_history(self, database):

        end_time = time.time()
        start_time = end_time - 3600

        total_loaded = 0

        for topic, chart in self.charts.items():

            rows = database.get_history(
                topic,
                start_time,
                end_time
            )

            chart.clear_data()

            valid_rows = [
                (timestamp, value)
                for timestamp, value, raw in rows
                if value is not None
                and math.isfinite(value)
            ]

            valid_rows = valid_rows[
                -chart.MAX_POINTS:
            ]

            if not valid_rows:
                continue

            for timestamp, value in valid_rows[:-1]:

                chart.timestamps.append(timestamp)
                chart.values.append(value)

            timestamp, value = valid_rows[-1]

            chart.add_value(
                value, timestamp
            )

            chart.dirty = True

            total_loaded += len(valid_rows)

        self.update_period()

        self.info_label.setText(
            f"Завантажено з SQLite: "
            f"{total_loaded} вимірювань"
        )

        print(
            f"Графіки: відновлено "
            f"{total_loaded} вимірювань"
        )

    def toggle_follow(self):

        self.auto_follow = not self.auto_follow

        if self.auto_follow:

            self.follow_button.setText("LIVE: ON")
            self.update_period()

        else:

            self.follow_button.setText("LIVE: OFF")

    def clear_charts(self):

        for chart in self.charts.values():

            chart.clear_data()

        self.info_label.setText(
            "Графіки очищено. "
            "Очікування даних..."
        )

        self.update_period()

    def showEvent(self, event):

        super().showEvent(event)

        self.refresh_charts()
