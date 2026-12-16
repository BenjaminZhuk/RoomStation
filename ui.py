
import math
import time

from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Slot

from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QFrame,
    QLabel,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QProgressBar,
    QTabWidget
)

from charts import ChartsPage


STYLESHEET = """
QWidget {
    background-color: #141619;
    color: #E5E7EB;
    font-family: "Segoe UI";
    font-size: 13px;
    border-radius: 0px;
}

QFrame#panel {
    background-color: #1B1E22;
    border: 1px solid #383C42;
}

QLabel {
    background-color: transparent;
    border: none;
}

QLabel#header {
    font-size: 24px;
    font-weight: 600;
}

QLabel#subtitle {
    color: #8E959F;
    font-size: 12px;
}

QLabel#metricTitle {
    color: #9CA3AF;
    font-size: 12px;
}

QLabel#metricValue {
    font-family: "Consolas";
    font-size: 36px;
    font-weight: 500;
}

QLabel#metricUnit {
    color: #9CA3AF;
    font-size: 13px;
}

QLabel#footer {
    color: #8E959F;
    font-size: 11px;
}

QProgressBar {
    background-color: #34373C;
    border: none;
    border-radius: 0px;
    min-height: 6px;
    max-height: 6px;
}

QProgressBar::chunk {
    background-color: #E1A45B;
    border-radius: 0px;
}

QTabWidget::pane {
    border: none;
    border-top: 1px solid #383C42;
    background-color: #141619;
}

QTabBar::tab {
    background-color: #141619;
    color: #9CA3AF;
    padding: 12px 24px;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0px;
}

QTabBar::tab:selected {
    color: #E5E7EB;
    border-bottom: 2px solid #6495C6;
}

QTabBar::tab:hover {
    background-color: #24282D;
}

QPushButton {
    background-color: #24282D;
    color: #E5E7EB;
    border: 1px solid #383C42;
    padding: 7px 14px;
    border-radius: 0px;
}

QPushButton:hover {
    background-color: #323840;
}

QPushButton:pressed {
    background-color: #3B424B;
}

QComboBox {
    background-color: #24282D;
    color: #E5E7EB;
    border: 1px solid #383C42;
    padding: 7px 12px;
    min-width: 150px;
    border-radius: 0px;
}

QComboBox QAbstractItemView {
    background-color: #24282D;
    color: #E5E7EB;
    selection-background-color: #3B424B;
    border: 1px solid #383C42;
}
"""


class MetricPanel(QFrame):

    def __init__(self, title, unit=""):

        super().__init__()

        self.setObjectName("panel")
        self.setMinimumHeight(125)

        layout = QVBoxLayout(self)

        layout.setContentsMargins(
            20, 18, 20, 18
        )

        layout.setSpacing(10)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("metricTitle")

        self.value_label = QLabel("--")
        self.value_label.setObjectName("metricValue")

        self.unit_label = QLabel(unit)
        self.unit_label.setObjectName("metricUnit")

        value_layout = QHBoxLayout()

        value_layout.addWidget(
            self.value_label,
            alignment=Qt.AlignmentFlag.AlignBaseline
        )

        value_layout.addWidget(
            self.unit_label,
            alignment=Qt.AlignmentFlag.AlignBaseline
        )

        value_layout.addStretch()

        layout.addWidget(self.title_label)
        layout.addStretch()
        layout.addLayout(value_layout)

    def set_value(self, value):

        self.value_label.setText(str(value))


class MainWindow(QMainWindow):

    def __init__(self, mqtt_client):

        super().__init__()

        self.mqtt_client = mqtt_client

        self.broker_connected = False
        self.device_status = "unknown"
        self.last_live_data = None

        self.iaq_accuracy = None
        self.iaq_accuracy_time = None
        self.iaq_category_text = ""
        self.current_iaq = None

        self.setWindowTitle(
            "Room Station — Monitoring System"
        )

        self.resize(1200, 850)
        self.setMinimumSize(900, 650)

        self.setStyleSheet(STYLESHEET)

        self.build_interface()

        self.mqtt_client.data_received.connect(
            self.update_data
        )

        self.mqtt_client.connection_changed.connect(
            self.update_connection
        )

        self.timer = QTimer(self)

        self.timer.timeout.connect(
            self.refresh_status
        )

        self.timer.start(1000)

    def build_interface(self):

        central = QWidget()
        self.setCentralWidget(central)

        root = QVBoxLayout(central)

        root.setContentsMargins(
            28, 24, 28, 20
        )

        root.setSpacing(18)

        # Заголовок

        header = QHBoxLayout()

        title = QLabel("ROOM STATION / FEI-31")
        title.setObjectName("header")

        self.device_label = QLabel(
            "ESP32: UNKNOWN"
        )

        self.device_label.setStyleSheet(
            "color: #9CA3AF;"
            "font-weight: 600;"
        )

        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.device_label)

        root.addLayout(header)

        subtitle = QLabel(
            "ENVIRONMENTAL MONITORING SYSTEM"
            "  /  BME680 + AM312 + BOSCH BSEC"
        )

        subtitle.setObjectName("subtitle")

        root.addWidget(subtitle)
        root.addWidget(self.create_line())

        # Основні показники

        grid = QGridLayout()
        grid.setSpacing(12)

        self.panels = {
            "temperature": MetricPanel(
                "ТЕМПЕРАТУРА", "°C"
            ),
            "humidity": MetricPanel(
                "ВОЛОГІСТЬ", "%"
            ),
            "pressure_mmhg": MetricPanel(
                "АТМОСФЕРНИЙ ТИСК", "мм рт. ст."
            ),
            "gas_kohms": MetricPanel(
                "ОПІР ГАЗОВОГО СЕНСОРА", "кОм"
            )
        }

        grid.addWidget(
            self.panels["temperature"], 0, 0
        )

        grid.addWidget(
            self.panels["humidity"], 0, 1
        )

        grid.addWidget(
            self.panels["pressure_mmhg"], 1, 0
        )

        grid.addWidget(
            self.panels["gas_kohms"], 1, 1
        )

        # Якість повітря Bosch BSEC

        iaq_panel = QFrame()
        iaq_panel.setObjectName("panel")
        iaq_panel.setMinimumHeight(205)

        iaq_layout = QVBoxLayout(iaq_panel)

        iaq_layout.setContentsMargins(
            20, 18, 20, 18
        )

        iaq_layout.setSpacing(8)

        iaq_title = QLabel(
            "ІНДЕКС ЯКОСТІ ПОВІТРЯ / BSEC"
        )

        iaq_title.setObjectName("metricTitle")

        self.iaq_value = QLabel("--")
        self.iaq_value.setObjectName("metricValue")

        self.iaq_category = QLabel(
            "Очікування даних"
        )

        self.iaq_category.setTextFormat(
            Qt.TextFormat.PlainText
        )

        self.iaq_category.setWordWrap(True)

        self.iaq_bar = QProgressBar()

        self.iaq_bar.setRange(0, 500)
        self.iaq_bar.setValue(0)
        self.iaq_bar.setTextVisible(False)

        scale_layout = QHBoxLayout()

        scale_layout.addWidget(QLabel("0"))
        scale_layout.addStretch()
        scale_layout.addWidget(QLabel("500"))

        self.iaq_accuracy_label = QLabel(
            "Калібрування BSEC: очікування даних"
        )

        self.iaq_accuracy_label.setObjectName(
            "subtitle"
        )

        self.iaq_accuracy_label.setWordWrap(True)

        self.accuracy_bar = QProgressBar()

        self.accuracy_bar.setRange(0, 3)
        self.accuracy_bar.setValue(0)
        self.accuracy_bar.setTextVisible(False)

        iaq_layout.addWidget(iaq_title)
        iaq_layout.addWidget(self.iaq_value)
        iaq_layout.addWidget(self.iaq_bar)
        iaq_layout.addLayout(scale_layout)
        iaq_layout.addWidget(self.iaq_category)

        iaq_layout.addWidget(self.create_line())

        iaq_layout.addWidget(
            self.iaq_accuracy_label
        )

        iaq_layout.addWidget(
            self.accuracy_bar
        )

        # Датчик руху

        motion_panel = QFrame()
        motion_panel.setObjectName("panel")

        motion_layout = QVBoxLayout(
            motion_panel
        )

        motion_layout.setContentsMargins(
            20, 18, 20, 18
        )

        motion_title = QLabel(
            "ДАТЧИК РУХУ / AM312"
        )

        motion_title.setObjectName(
            "metricTitle"
        )

        self.motion_label = QLabel("--")

        self.motion_label.setStyleSheet(
            "font-size: 26px;"
        )

        self.motion_state = QLabel(
            "Стан: невідомий"
        )

        self.motion_state.setObjectName("subtitle")

        motion_layout.addWidget(motion_title)
        motion_layout.addStretch()
        motion_layout.addWidget(self.motion_label)
        motion_layout.addWidget(self.motion_state)
        motion_layout.addStretch()

        grid.addWidget(iaq_panel, 2, 0)
        grid.addWidget(motion_panel, 2, 1)

        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        # Вкладка моніторингу

        monitoring_page = QWidget()

        monitoring_layout = QVBoxLayout(
            monitoring_page
        )

        monitoring_layout.setContentsMargins(
            0, 12, 0, 0
        )

        monitoring_layout.addLayout(grid)
        monitoring_layout.addStretch()

        # Вкладки

        self.tabs = QTabWidget()

        self.tabs.addTab(
            monitoring_page,
            "Моніторинг"
        )

        self.charts_page = ChartsPage(
            self.mqtt_client
        )

        self.tabs.addTab(
            self.charts_page,
            "Графіки"
        )

        root.addWidget(self.tabs, 1)

        # Нижня панель

        root.addWidget(self.create_line())

        footer = QHBoxLayout()

        self.broker_label = QLabel(
            "MQTT: підключення..."
        )

        self.broker_label.setObjectName("footer")

        self.update_label = QLabel(
            "Оновлення: --"
        )

        self.update_label.setObjectName("footer")

        footer.addWidget(self.broker_label)
        footer.addStretch()
        footer.addWidget(self.update_label)

        root.addLayout(footer)

    def create_line(self):

        line = QFrame()
        line.setFixedHeight(1)

        line.setStyleSheet(
            "background-color: #383C42;"
        )

        return line

    def refresh_iaq_display(self):

        accuracy = self.iaq_accuracy

        fresh = (
            self.iaq_accuracy_time is not None
            and time.monotonic()
            - self.iaq_accuracy_time <= 15
        )

        if accuracy is None or not fresh:

            self.iaq_accuracy_label.setText(
                "Калібрування BSEC: "
                "очікування актуальних даних"
            )

            self.iaq_accuracy_label.setStyleSheet(
                "color: #9CA3AF; font-size: 12px;"
            )

            self.accuracy_bar.setValue(0)

            self.iaq_category.setText(
                "Оцінка ще не підтверджена"
            )

            color = "#9CA3AF"

        else:

            states = {
                0: ("Стабілізація", "#E07878"),
                1: ("Низька точність", "#E1A45B"),
                2: ("Середня точність", "#D4BC65"),
                3: ("Висока точність", "#72BC92")
            }

            label, accuracy_color = states[accuracy]

            self.iaq_accuracy_label.setText(
                f"Калібрування BSEC: "
                f"{accuracy}/3 — {label}"
            )

            self.iaq_accuracy_label.setStyleSheet(
                f"color: {accuracy_color};"
                "font-size: 12px;"
            )

            self.accuracy_bar.setValue(accuracy)

            self.accuracy_bar.setStyleSheet(
                "QProgressBar::chunk {"
                f"background-color: {accuracy_color};"
                "border-radius: 0px;"
                "}"
            )

            if accuracy < 2:

                self.iaq_category.setText(
                    "Попередня оцінка — "
                    "триває калібрування"
                )

                color = "#9CA3AF"

            else:

                self.iaq_category.setText(
                    self.iaq_category_text
                    or "Очікування категорії"
                )

                value = self.current_iaq

                if value is None:
                    color = "#9CA3AF"
                elif value <= 50:
                    color = "#72BC92"
                elif value <= 100:
                    color = "#9FBE70"
                elif value <= 150:
                    color = "#D4BC65"
                elif value <= 200:
                    color = "#E1A45B"
                else:
                    color = "#E07878"

        self.iaq_value.setStyleSheet(
            f"color: {color};"
        )

        self.iaq_bar.setStyleSheet(
            "QProgressBar::chunk {"
            f"background-color: {color};"
            "border-radius: 0px;"
            "}"
        )

    @Slot(str, str, bool)
    def update_data(self, topic, payload, retained):

        if topic in self.panels:

            try:
                value = float(payload)
            except ValueError:
                return

            if not math.isfinite(value):
                return

            self.panels[topic].set_value(
                f"{value:.1f}"
            )

        elif topic == "iaq":

            try:
                number = float(payload)
            except ValueError:
                return

            if not math.isfinite(number):
                return

            if not 0 <= number <= 500:
                return

            self.current_iaq = number

            value = int(number)

            self.iaq_value.setText(str(value))
            self.iaq_bar.setValue(value)

            self.refresh_iaq_display()

        elif topic == "iaq_accuracy":

            try:
                accuracy = int(payload)
            except ValueError:
                return

            if accuracy not in (0, 1, 2, 3):
                return

            self.iaq_accuracy = accuracy

            if not retained:

                self.iaq_accuracy_time = (
                    time.monotonic()
                )

            self.refresh_iaq_display()

        elif topic == "iaq_category":

            self.iaq_category_text = payload

            self.refresh_iaq_display()

        elif topic == "motion":

            if payload == "1":

                self.motion_label.setText(
                    "Виявлено рух"
                )

                self.motion_label.setStyleSheet(
                    "color: #E1A45B;"
                    "font-size: 26px;"
                )

                self.motion_state.setText("Стан: 1")

            elif payload == "0":

                self.motion_label.setText(
                    "Немає руху"
                )

                self.motion_label.setStyleSheet(
                    "color: #72BC92;"
                    "font-size: 26px;"
                )

                self.motion_state.setText("Стан: 0")

            else:
                return

        elif topic == "status":

            self.device_status = payload.lower()

            if (
                self.device_status == "offline"
                or not retained
            ):

                self.iaq_accuracy = None
                self.iaq_accuracy_time = None

        else:

            return

        if not retained and topic == "temperature":

            self.last_live_data = time.monotonic()

            current_time = datetime.now().strftime(
                "%H:%M:%S"
            )

            self.update_label.setText(
                f"Остання телеметрія: {current_time}"
            )

        elif retained and self.last_live_data is None:

            self.update_label.setText(
                "Отримано збережені дані"
            )

        self.refresh_status()

    @Slot(bool)
    def update_connection(self, connected):

        self.broker_connected = connected

        if connected:

            self.broker_label.setText(
                "MQTT: CONNECTED"
                " / test.mosquitto.org:1883"
            )

            self.broker_label.setStyleSheet(
                "color: #72BC92;"
            )

        else:

            self.last_live_data = None

            self.iaq_accuracy = None
            self.iaq_accuracy_time = None

            self.broker_label.setText(
                "MQTT: DISCONNECTED"
            )

            self.broker_label.setStyleSheet(
                "color: #E07878;"
            )

        self.refresh_status()

    def refresh_status(self):

        if not self.broker_connected:

            status = "ESP32: UNKNOWN"
            color = "#9CA3AF"

        elif self.device_status == "offline":

            status = "ESP32: OFFLINE"
            color = "#E07878"

        elif self.last_live_data is None:

            status = "ESP32: WAITING FOR DATA"
            color = "#E1A45B"

        elif time.monotonic() - self.last_live_data > 15:

            status = "ESP32: NO TELEMETRY"
            color = "#E1A45B"

        else:

            status = "ESP32: ONLINE"
            color = "#72BC92"

        self.device_label.setText(status)

        self.device_label.setStyleSheet(
            f"color: {color}; font-weight: 600;"
        )

        self.refresh_iaq_display()

    def closeEvent(self, event):

        self.timer.stop()

        if hasattr(self, "alerts_page"):
            self.alerts_page.timer.stop()

        self.mqtt_client.stop()

        event.accept()
