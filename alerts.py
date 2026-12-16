
import math
import time
import sqlite3

from datetime import datetime

from PySide6.QtCore import (
    Qt, QTimer, QSettings, Signal, Slot, QObject, QEvent
)

from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QDoubleSpinBox,
    QCheckBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QMessageBox
)

from PySide6.QtGui import QColor

from history import HISTORY_STYLE


DEFAULT_LIMITS = {
    "temperature": (
        "Температура", "°C", 18.0, 28.0
    ),
    "humidity": (
        "Вологість", "%", 30.0, 70.0
    ),
    "pressure_mmhg": (
        "Атмосферний тиск",
        "мм рт. ст.", 720.0, 780.0
    ),
    "iaq": (
        "Індекс якості повітря BSEC",
        "", 0.0, 150.0
    )
}


ALERT_STYLE = """
QDoubleSpinBox {
    background-color: #24282D;
    color: #E5E7EB;
    border: 1px solid #383C42;
    border-radius: 0px;
    padding: 6px;
}

QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border: 1px solid #555B64;
    border-radius: 0px;
    background-color: #24282D;
}

QCheckBox::indicator:checked {
    background-color: #6495C6;
}
"""


class AlertToasts(QObject):
    """Non-modal notifications attached to the main application window."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.cards = []
        window.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.window and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.reposition()
        return False

    def reposition(self):
        y = 16
        for card in self.cards:
            width = min(350, max(180, self.window.width() - 32))
            card.setFixedWidth(width)
            card.adjustSize()
            card.move(max(0, self.window.width() - width - 16), y)
            card.raise_()
            y += card.height() + 8

    def dismiss(self, card):
        if card in self.cards:
            self.cards.remove(card)
            card.hide()
            card.deleteLater()
            self.reposition()

    def show_alert(self, title, message, advice):
        while len(self.cards) >= 3:
            self.dismiss(self.cards[-1])
        card = QFrame(self.window)
        card.setObjectName("criticalToast")
        card.setStyleSheet("""
            QFrame#criticalToast { background: #292D33; border: 1px solid #5C4448;
                border-left: 4px solid #E07878; border-radius: 8px; }
            QLabel { color: #E5E7EB; background: transparent; border: none; }
            QPushButton { color: #A9AFB8; background: transparent; border: none; padding: 0; }
            QPushButton:hover { color: white; background: #454A52; border-radius: 4px; }
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 9, 10, 10)
        layout.setSpacing(5)
        header = QHBoxLayout()
        heading = QLabel(title)
        heading.setWordWrap(True)
        heading.setStyleSheet("font-weight: 700; color: #F2A0A0;")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        close = QPushButton("×")
        close.setFixedSize(24, 24)
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.setToolTip("Закрити сповіщення")
        close.clicked.connect(lambda: self.dismiss(card))
        header.addWidget(heading, 1)
        header.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)
        for text in (message, advice):
            label = QLabel(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            if text == advice:
                label.setStyleSheet("color: #A9AFB8;")
            layout.addWidget(label)
        self.cards.insert(0, card)
        self.reposition()
        card.show()
        card.raise_()
        timer = QTimer(card)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self.dismiss(card))
        timer.start(9000)


TOAST_TEXT = {
    "temperature": ("Температура вийшла з-під контролю!", "Перевірте опалення або охолодження."),
    "humidity": ("Вологість поза комфортом!", "Перевірте вентиляцію та вологість."),
    "pressure_mmhg": ("Тиск змінився!", "Перевірте показники датчика."),
    "iaq": ("Повітря просить уваги!", "Перевірте вентиляцію приміщення."),
    "device": ("ESP32 зник з радарів!", "Перевірте живлення та підключення пристрою."),
    "mqtt": ("MQTT втратив зв’язок!", "Перевірте мережу та брокер MQTT."),
}


class AlertsPage(QWidget):

    active_count_changed = Signal(int)

    def __init__(self, database, mqtt_client):

        super().__init__()

        self.database = database
        self.mqtt_client = mqtt_client

        self.settings = QSettings(
            "FEI31", "RoomStation"
        )

        self.limits = {}
        self.inputs = {}

        self.active_alerts = {}
        self._toasts = None

        self.broker_connected = False
        self.ever_connected = False

        self.device_offline = False
        self.last_telemetry = None
        self.connection_time = None

        self.start_time = time.monotonic()

        self.motion_enabled = True

        # Bosch BSEC

        self.iaq_accuracy = None
        self.iaq_accuracy_time = None

        self.pending_iaq = None
        self.pending_iaq_time = None

        self.setStyleSheet(
            HISTORY_STYLE + ALERT_STYLE
        )

        self.create_event_table()
        self.load_settings()
        self.build_interface()
        self.load_events()

        mqtt_client.data_received.connect(
            self.receive_data
        )

        mqtt_client.connection_changed.connect(
            self.connection_changed
        )

        self.timer = QTimer(self)

        self.timer.timeout.connect(
            self.check_connection
        )

        self.timer.start(1000)

    def create_event_table(self):

        self.database.connection.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL
            )
        """)

        self.database.connection.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_events_timestamp
            ON events(timestamp)
        """)

        self.database.connection.commit()

    def load_settings(self):

        for key, info in DEFAULT_LIMITS.items():

            name, unit, default_min, default_max = info

            minimum = self.settings.value(
                f"limits/{key}/min",
                default_min,
                type=float
            )

            maximum = self.settings.value(
                f"limits/{key}/max",
                default_max,
                type=float
            )

            if minimum >= maximum:

                minimum = default_min
                maximum = default_max

            self.limits[key] = (
                minimum, maximum
            )

        self.motion_enabled = self.settings.value(
            "motion_enabled",
            True,
            type=bool
        )

    def build_interface(self):

        root = QVBoxLayout(self)

        root.setContentsMargins(
            0, 12, 0, 0
        )

        root.setSpacing(12)

        title = QLabel(
            "THRESHOLD CONFIGURATION"
        )

        title.setObjectName("subtitle")

        root.addWidget(title)

        # Налаштування порогів

        settings_panel = QFrame()
        settings_panel.setObjectName("panel")

        grid = QGridLayout(settings_panel)

        grid.setContentsMargins(
            16, 12, 16, 12
        )

        grid.setSpacing(10)

        grid.addWidget(QLabel("Показник"), 0, 0)
        grid.addWidget(QLabel("MIN"), 0, 1)
        grid.addWidget(QLabel("MAX"), 0, 2)

        for index, (key, info) in enumerate(
            DEFAULT_LIMITS.items(),
            start=1
        ):

            name, unit, _, _ = info

            minimum, maximum = self.limits[key]

            label = QLabel(
                f"{name}, {unit}" if unit
                else name
            )

            min_input = QDoubleSpinBox()
            max_input = QDoubleSpinBox()

            for field in (min_input, max_input):

                field.setDecimals(1)
                field.setSingleStep(0.5)

                if key == "temperature":
                    field.setRange(-40, 85)

                elif key == "humidity":
                    field.setRange(0, 100)

                elif key == "pressure_mmhg":
                    field.setRange(200, 900)

                elif key == "iaq":

                    field.setRange(0, 500)
                    field.setDecimals(0)
                    field.setSingleStep(5)

            min_input.setValue(minimum)
            max_input.setValue(maximum)

            if key == "iaq":

                min_input.setValue(0)
                min_input.setEnabled(False)

            self.inputs[key] = (
                min_input, max_input
            )

            grid.addWidget(label, index, 0)
            grid.addWidget(min_input, index, 1)
            grid.addWidget(max_input, index, 2)

        root.addWidget(settings_panel)

        # Стан калібрування BSEC

        self.bsec_label = QLabel(
            "BSEC: очікування актуального "
            "стану калібрування"
        )

        self.bsec_label.setObjectName("subtitle")
        self.bsec_label.setWordWrap(True)

        root.addWidget(self.bsec_label)

        # Кнопки налаштувань

        controls = QHBoxLayout()

        self.motion_checkbox = QCheckBox(
            "Сповіщення про рух"
        )

        self.motion_checkbox.setChecked(
            self.motion_enabled
        )

        save_button = QPushButton(
            "Зберегти налаштування"
        )

        save_button.clicked.connect(
            self.save_settings
        )

        reset_button = QPushButton(
            "Стандартні пороги"
        )

        reset_button.clicked.connect(
            self.reset_settings
        )

        controls.addWidget(self.motion_checkbox)
        controls.addStretch()
        controls.addWidget(save_button)
        controls.addWidget(reset_button)

        root.addLayout(controls)

        # Активні сповіщення

        active_panel = QFrame()
        active_panel.setObjectName("panel")

        active_layout = QVBoxLayout(
            active_panel
        )

        self.active_title = QLabel(
            "АКТИВНІ СПОВІЩЕННЯ: 0"
        )

        self.active_title.setStyleSheet(
            "color: #72BC92;"
            "font-weight: 600;"
        )

        self.active_label = QLabel(
            "Немає активних сповіщень"
        )

        self.active_label.setTextFormat(
            Qt.TextFormat.PlainText
        )

        self.active_label.setWordWrap(True)

        active_layout.addWidget(
            self.active_title
        )

        active_layout.addWidget(
            self.active_label
        )

        root.addWidget(active_panel)

        # Журнал подій

        log_header = QHBoxLayout()

        log_title = QLabel("EVENT LOG / SQLITE")
        log_title.setObjectName("subtitle")

        refresh_button = QPushButton(
            "Оновити журнал"
        )

        refresh_button.clicked.connect(
            self.load_events
        )

        log_header.addWidget(log_title)
        log_header.addStretch()
        log_header.addWidget(refresh_button)

        root.addLayout(log_header)

        self.table = QTableWidget()
        self.table.setColumnCount(3)

        self.table.setHorizontalHeaderLabels([
            "Дата та час",
            "Тип",
            "Повідомлення"
        ])

        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(False)
        self.table.setWordWrap(False)

        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )

        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )

        self.table.verticalHeader().setVisible(False)

        self.table.verticalHeader().setDefaultSectionSize(
            28
        )

        header = self.table.horizontalHeader()

        header.setSectionResizeMode(
            0, QHeaderView.ResizeMode.Fixed
        )

        header.setSectionResizeMode(
            1, QHeaderView.ResizeMode.Fixed
        )

        header.setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )

        self.table.setColumnWidth(0, 180)
        self.table.setColumnWidth(1, 100)

        root.addWidget(self.table, 1)

        self.footer = QLabel(
            "Журнал подій зберігається в SQLite"
        )

        self.footer.setObjectName("footer")

        root.addWidget(self.footer)

    def save_settings(self):

        new_limits = {}

        for key, fields in self.inputs.items():

            min_input, max_input = fields

            minimum = min_input.value()
            maximum = max_input.value()

            if minimum >= maximum:

                QMessageBox.warning(
                    self,
                    "Некоректні налаштування",
                    f"{DEFAULT_LIMITS[key][0]}: "
                    "MIN повинен бути меншим за MAX."
                )

                return

            new_limits[key] = (
                minimum, maximum
            )

        self.limits = new_limits

        for key, values in self.limits.items():

            minimum, maximum = values

            self.settings.setValue(
                f"limits/{key}/min", minimum
            )

            self.settings.setValue(
                f"limits/{key}/max", maximum
            )

        self.motion_enabled = (
            self.motion_checkbox.isChecked()
        )

        self.settings.setValue(
            "motion_enabled",
            self.motion_enabled
        )

        self.settings.sync()

        if not self.motion_enabled:

            self.set_condition(
                "motion",
                False,
                "",
                "Сповіщення про рух вимкнено"
            )

        self.log_event(
            "INFO",
            "Налаштування порогів оновлено"
        )

        self.footer.setText(
            "Налаштування збережено. "
            "Очікування нових вимірювань."
        )

    def reset_settings(self):

        for key, info in DEFAULT_LIMITS.items():

            _, _, minimum, maximum = info

            min_input, max_input = (
                self.inputs[key]
            )

            min_input.setValue(minimum)
            max_input.setValue(maximum)

        self.motion_checkbox.setChecked(True)

        self.save_settings()

    def log_event(self, level, message):

        try:

            self.database.connection.execute("""
                INSERT INTO events (
                    timestamp,
                    level,
                    message
                )
                VALUES (?, ?, ?)
            """, (
                time.time(),
                level,
                message
            ))

            self.database.connection.commit()

            print(
                f"EVENT [{level}]: {message}"
            )

            self.load_events()

        except sqlite3.Error as error:

            self.database.connection.rollback()

            self.footer.setText(
                f"Помилка журналу: {error}"
            )

    def set_condition(
        self,
        key,
        active,
        message,
        recovery_message,
        level="WARNING"
    ):

        if active:

            previous = self.active_alerts.get(key)

            self.active_alerts[key] = message

            if previous is None:

                self.log_event(
                    level, message
                )
                if level == "WARNING":
                    window = self.window()
                    if self._toasts is None:
                        self._toasts = AlertToasts(window)
                    title, advice = TOAST_TEXT.get(key, (
                        "Критичне сповіщення", "Перевірте стан системи."
                    ))
                    self._toasts.show_alert(title, message, advice)

        elif key in self.active_alerts:

            del self.active_alerts[key]

            self.log_event(
                "INFO", recovery_message
            )

        self.update_active_alerts()

    def update_active_alerts(self):

        count = len(self.active_alerts)

        self.active_title.setText(
            f"АКТИВНІ СПОВІЩЕННЯ: {count}"
        )

        if count:

            self.active_title.setStyleSheet(
                "color: #E07878;"
                "font-weight: 600;"
            )

            self.active_label.setText(
                "\n".join(
                    self.active_alerts.values()
                )
            )

        else:

            self.active_title.setStyleSheet(
                "color: #72BC92;"
                "font-weight: 600;"
            )

            self.active_label.setText(
                "Немає активних сповіщень"
            )

        self.active_count_changed.emit(count)

    # Перевірка калібрування Bosch BSEC

    def reset_bsec(self, reason):

        self.iaq_accuracy = None
        self.iaq_accuracy_time = None

        self.pending_iaq = None
        self.pending_iaq_time = None

        self.bsec_label.setText(
            f"BSEC: {reason}"
        )

        self.bsec_label.setStyleSheet(
            "color: #9CA3AF;"
        )

        self.set_condition(
            "iaq",
            False,
            "",
            f"Контроль IAQ призупинено: {reason}"
        )

    def process_iaq(self, payload):

        try:

            value = float(payload)

        except ValueError:

            self.pending_iaq = None
            self.pending_iaq_time = None

            return

        if not math.isfinite(value):
            self.pending_iaq = None
            self.pending_iaq_time = None
            return

        if not 0 <= value <= 500:
            self.pending_iaq = None
            self.pending_iaq_time = None
            return

        self.pending_iaq = value

        self.pending_iaq_time = (
            time.monotonic()
        )

    def process_accuracy(self, payload):

        try:

            accuracy = int(payload)

        except ValueError:

            self.reset_bsec(
                "Некоректний стан калібрування"
            )

            return

        if accuracy not in (0, 1, 2, 3):

            self.reset_bsec(
                "Некоректний стан калібрування"
            )

            return

        self.iaq_accuracy = accuracy

        now = time.monotonic()

        self.iaq_accuracy_time = now

        value = self.pending_iaq
        value_time = self.pending_iaq_time

        self.pending_iaq = None
        self.pending_iaq_time = None

        if accuracy < 2:

            self.bsec_label.setText(
                f"BSEC: {accuracy}/3 — "
                "калібрування. "
                "Сповіщення IAQ призупинено."
            )

            self.bsec_label.setStyleSheet(
                "color: #E1A45B;"
            )

            self.set_condition(
                "iaq",
                False,
                "",
                "Контроль IAQ призупинено: "
                "недостатня точність BSEC"
            )

            return

        self.bsec_label.setText(
            f"BSEC: {accuracy}/3 — "
            "контроль IAQ активний"
        )

        self.bsec_label.setStyleSheet(
            "color: #72BC92;"
        )

        if value is None or value_time is None:
            return

        # Перевіряємо, що IAQ і точність
        # отримані майже одночасно.

        if now - value_time > 2:
            return

        _, maximum = self.limits["iaq"]

        self.set_condition(
            "iaq",
            value > maximum,
            f"IAQ BSEC: {value:.0f}. "
            f"Перевищено поріг {maximum:.0f}. "
            f"Точність: {accuracy}/3",
            "IAQ BSEC: повернення "
            "в допустимі межі"
        )

    # Отримання MQTT-повідомлень

    @Slot(str, str, bool)
    def receive_data(
        self, topic, payload, retained
    ):

        if retained:
            return

        if topic == "iaq":

            self.process_iaq(payload)

            return

        if topic == "iaq_accuracy":

            self.process_accuracy(payload)

            return

        if topic == "status":

            if payload.lower() == "offline":

                self.device_offline = True

                self.reset_bsec(
                    "ESP32 відключено"
                )

                self.set_condition(
                    "device",
                    True,
                    "ESP32 повідомив про відключення",
                    "Телеметрію ESP32 відновлено"
                )

            elif payload.lower() == "online":

                self.device_offline = False
                self.last_telemetry = None

                self.connection_time = (
                    time.monotonic()
                )

                self.reset_bsec(
                    "Очікування нового калібрування"
                )

            return

        if topic == "motion":

            if payload not in ("0", "1"):
                return

            if self.motion_enabled:

                self.set_condition(
                    "motion",
                    payload == "1",
                    "Виявлено рух у приміщенні",
                    "Рух припинився",
                    level="EVENT"
                )

            return

        if topic not in self.limits:
            return

        try:

            value = float(payload)

        except ValueError:
            return

        if not math.isfinite(value):
            return

        if topic == "humidity":

            if not 0 <= value <= 100:
                return

        if topic == "temperature":

            # Початок нового циклу телеметрії

            self.pending_iaq = None
            self.pending_iaq_time = None

            self.last_telemetry = (
                time.monotonic()
            )

            self.device_offline = False

            self.set_condition(
                "device",
                False,
                "",
                "Телеметрію ESP32 відновлено"
            )

        minimum, maximum = self.limits[topic]

        name, unit, _, _ = DEFAULT_LIMITS[topic]

        if value < minimum:

            message = (
                f"{name}: {value:.1f} {unit}. "
                f"Нижче порога {minimum:.1f}"
            )

            active = True

        elif value > maximum:

            message = (
                f"{name}: {value:.1f} {unit}. "
                f"Вище порога {maximum:.1f}"
            )

            active = True

        else:

            message = ""
            active = False

        self.set_condition(
            topic,
            active,
            message,
            f"{name}: повернення "
            "в допустимі межі"
        )

    @Slot(bool)
    def connection_changed(self, connected):

        self.broker_connected = connected

        if connected:

            self.connection_time = time.monotonic()
            self.last_telemetry = None
            self.device_offline = False

            self.reset_bsec(
                "Очікування актуальних даних"
            )

            if "mqtt" in self.active_alerts:

                self.set_condition(
                    "mqtt",
                    False,
                    "",
                    "З'єднання MQTT відновлено"
                )

            elif not self.ever_connected:

                self.log_event(
                    "INFO",
                    "MQTT підключено"
                )

            self.ever_connected = True

        else:

            self.last_telemetry = None

            self.reset_bsec(
                "Втрачено з'єднання MQTT"
            )

            if self.ever_connected:

                self.set_condition(
                    "mqtt",
                    True,
                    "Втрачено з'єднання з MQTT",
                    "З'єднання MQTT відновлено"
                )

    def check_connection(self):

        now = time.monotonic()

        # Контроль актуальності калібрування

        if self.iaq_accuracy_time is not None:

            if now - self.iaq_accuracy_time > 15:

                self.reset_bsec(
                    "Дані калібрування застаріли"
                )

        if not self.broker_connected:

            if now - self.start_time > 15:

                self.set_condition(
                    "mqtt",
                    True,
                    "Немає з'єднання з MQTT",
                    "З'єднання MQTT відновлено"
                )

            return

        if self.device_offline:
            return

        reference = self.last_telemetry

        if reference is None:
            reference = self.connection_time

        if reference is not None:

            if now - reference > 15:

                self.set_condition(
                    "device",
                    True,
                    "ESP32: телеметрія "
                    "відсутня понад 15 секунд",
                    "Телеметрію ESP32 відновлено"
                )

    def load_events(self):

        cursor = self.database.connection.execute("""
            SELECT timestamp, level, message
            FROM events
            ORDER BY timestamp DESC, id DESC
            LIMIT 500
        """)

        rows = cursor.fetchall()

        colors = {
            "INFO": "#72BC92",
            "WARNING": "#E07878",
            "EVENT": "#D9C175"
        }

        self.table.setUpdatesEnabled(False)

        try:

            self.table.clearContents()
            self.table.setRowCount(len(rows))

            for index, row in enumerate(rows):

                timestamp, level, message = row

                date_text = datetime.fromtimestamp(
                    timestamp
                ).strftime(
                    "%d.%m.%Y %H:%M:%S"
                )

                for column, text in enumerate(
                    [date_text, level, message]
                ):

                    item = QTableWidgetItem(text)

                    if column == 1:

                        item.setForeground(
                            QColor(
                                colors.get(
                                    level,
                                    "#E5E7EB"
                                )
                            )
                        )

                        item.setTextAlignment(
                            Qt.AlignmentFlag.AlignCenter
                        )

                    self.table.setItem(
                        index,
                        column,
                        item
                    )

        finally:

            self.table.setUpdatesEnabled(True)

        self.footer.setText(
            f"Подій у журналі: {len(rows)} "
            "(останні 500 записів)"
        )
