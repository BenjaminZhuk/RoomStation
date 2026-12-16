
import math
import csv

from datetime import datetime

from PySide6.QtCore import (
    QDateTime, Qt, QObject, Signal,
    Slot, QRunnable, QThreadPool
)

from PySide6.QtWidgets import (
    QWidget, QLabel, QFrame,
    QVBoxLayout, QHBoxLayout,
    QComboBox, QPushButton,
    QDateTimeEdit, QTableWidget,
    QTableWidgetItem, QHeaderView,
    QAbstractItemView, QMessageBox,
    QFileDialog
)

from database import Database


TOPIC_NAMES = {
    "temperature": ("Температура", "°C"),
    "humidity": ("Вологість", "%"),
    "pressure_mmhg": ("Тиск", "мм рт. ст."),
    "gas_kohms": ("Опір газового сенсора", "кОм"),
    "iaq": ("Індекс якості повітря", ""),
    "iaq_accuracy": ("Калібрування BSEC", ""),
    "iaq_category": ("Категорія IAQ", ""),
    "motion": ("Рух", ""),
    "status": ("Статус ESP32", "")
}


HISTORY_STYLE = """
QTableWidget {
    background-color: #1B1E22;
    alternate-background-color: #20242A;
    color: #E5E7EB;
    gridline-color: #383C42;
    border: 1px solid #383C42;
    selection-background-color: #35485C;
    selection-color: #FFFFFF;
    border-radius: 0px;
}

QHeaderView::section {
    background-color: #24282D;
    color: #9CA3AF;
    padding: 8px;
    border: none;
    border-bottom: 1px solid #383C42;
    border-right: 1px solid #383C42;
}

QDateTimeEdit {
    background-color: #24282D;
    color: #E5E7EB;
    border: 1px solid #383C42;
    border-radius: 0px;
    padding: 7px;
}

QPushButton:disabled {
    color: #60656C;
    background-color: #1B1E22;
}
"""


class HistorySignals(QObject):

    finished = Signal(object)
    error = Signal(str)


class HistoryWorker(QRunnable):

    def __init__(self, args):
        super().__init__()

        self.args = args
        self.signals = HistorySignals()

    @Slot()
    def run(self):

        try:

            result = Database.read_history_page(
                *self.args
            )

            self.signals.finished.emit(result)

        except Exception as error:

            self.signals.error.emit(str(error))


class HistoryPage(QWidget):

    PAGE_SIZE = 100

    def __init__(self, database):
        super().__init__()

        self.database = database
        self.page = 0
        self.total_records = 0
        self.active_filter = None

        self.loading = False
        self.thread_pool = QThreadPool.globalInstance()
        self.worker = None

        self.setStyleSheet(HISTORY_STYLE)

        self.build_interface()
        self.apply_filters()

    def build_interface(self):

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 12, 0, 0)
        root.setSpacing(12)

        header = QHBoxLayout()

        title = QLabel("TELEMETRY HISTORY / SQLITE")
        title.setObjectName("subtitle")

        self.total_label = QLabel("Записів у базі: --")
        self.total_label.setObjectName("footer")

        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.total_label)

        root.addLayout(header)

        # Фільтри

        filters = QHBoxLayout()

        now = QDateTime.currentDateTime()

        self.start_date = QDateTimeEdit(
            now.addSecs(-3600)
        )

        self.end_date = QDateTimeEdit(now)

        for field in (
            self.start_date, self.end_date
        ):

            field.setCalendarPopup(True)
            field.setDisplayFormat(
                "dd.MM.yyyy HH:mm:ss"
            )

        start_layout = QVBoxLayout()
        start_layout.addWidget(QLabel("Від"))
        start_layout.addWidget(self.start_date)

        end_layout = QVBoxLayout()
        end_layout.addWidget(QLabel("До"))
        end_layout.addWidget(self.end_date)

        self.topic_selector = QComboBox()

        self.topic_selector.addItem(
            "Усі показники", ""
        )

        for topic, info in TOPIC_NAMES.items():

            self.topic_selector.addItem(
                info[0], topic
            )

        topic_layout = QVBoxLayout()
        topic_layout.addWidget(QLabel("Показник"))
        topic_layout.addWidget(self.topic_selector)

        filters.addLayout(start_layout)
        filters.addLayout(end_layout)
        filters.addLayout(topic_layout)
        filters.addStretch()

        root.addLayout(filters)

        # Кнопки

        controls = QHBoxLayout()

        self.apply_button = QPushButton(
            "Застосувати фільтри"
        )

        self.apply_button.clicked.connect(
            self.apply_filters
        )

        self.refresh_button = QPushButton(
            "Оновити до поточного часу"
        )

        self.refresh_button.clicked.connect(
            self.refresh_to_now
        )

        self.reset_button = QPushButton(
            "Скинути фільтри"
        )

        self.reset_button.clicked.connect(
            self.reset_filters
        )

        self.export_button = QPushButton(
            "Експорт CSV"
        )

        self.export_button.setStyleSheet("""
            QPushButton {
                background-color: #294C3C;
                color: #A5D6B8;
                border: 1px solid #48785E;
                border-radius: 0px;
                padding: 7px 14px;
            }
            QPushButton:hover {
                background-color: #35634D;
            }
            QPushButton:disabled {
                background-color: #1B1E22;
                color: #60656C;
                border-color: #383C42;
            }
        """)

        self.export_button.clicked.connect(
            self.export_csv
        )

        controls.addWidget(self.apply_button)
        controls.addWidget(self.refresh_button)
        controls.addWidget(self.reset_button)
        controls.addWidget(self.export_button)
        controls.addStretch()

        root.addLayout(controls)

        # Статистика

        stats_layout = QHBoxLayout()

        min_panel, self.min_label = (
            self.create_stat_panel("MIN")
        )

        max_panel, self.max_label = (
            self.create_stat_panel("MAX")
        )

        avg_panel, self.avg_label = (
            self.create_stat_panel("AVG")
        )

        stats_layout.addWidget(min_panel)
        stats_layout.addWidget(max_panel)
        stats_layout.addWidget(avg_panel)

        root.addLayout(stats_layout)

        self.stats_info = QLabel(
            "Для статистики вибери один "
            "числовий показник."
        )

        self.stats_info.setObjectName("footer")
        self.stats_info.setWordWrap(True)

        root.addWidget(self.stats_info)

        # Таблиця

        self.table = QTableWidget()
        self.table.setColumnCount(5)

        self.table.setHorizontalHeaderLabels([
            "ID",
            "Дата та час",
            "Показник",
            "Значення",
            "Одиниця"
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

        self.table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Fixed
        )

        header = self.table.horizontalHeader()

        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        header.setSectionResizeMode(
            0, QHeaderView.ResizeMode.Fixed
        )

        header.setSectionResizeMode(
            4, QHeaderView.ResizeMode.Fixed
        )

        self.table.setColumnWidth(0, 85)
        self.table.setColumnWidth(4, 110)

        root.addWidget(self.table, 1)

        # Навігація між сторінками

        pagination = QHBoxLayout()

        self.previous_button = QPushButton("Попередня")
        self.previous_button.clicked.connect(
            self.previous_page
        )

        self.next_button = QPushButton("Наступна")
        self.next_button.clicked.connect(
            self.next_page
        )

        self.page_label = QLabel("Сторінка 1 / 1")
        self.page_label.setObjectName("footer")

        self.result_label = QLabel(
            "Знайдено записів: 0"
        )

        self.result_label.setObjectName("footer")

        pagination.addWidget(self.result_label)
        pagination.addStretch()
        pagination.addWidget(self.previous_button)
        pagination.addWidget(self.page_label)
        pagination.addWidget(self.next_button)

        root.addLayout(pagination)

    def create_stat_panel(self, title):

        panel = QFrame()
        panel.setObjectName("panel")

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 12, 16, 12)

        title_label = QLabel(title)
        title_label.setObjectName("metricTitle")

        value_label = QLabel("--")

        value_label.setStyleSheet(
            "font-family: Consolas;"
            "font-size: 24px;"
        )

        layout.addWidget(title_label)
        layout.addWidget(value_label)

        return panel, value_label

    def set_loading(self, loading):

        self.loading = loading

        self.apply_button.setEnabled(not loading)
        self.refresh_button.setEnabled(not loading)
        self.reset_button.setEnabled(not loading)

        self.start_date.setEnabled(not loading)
        self.end_date.setEnabled(not loading)
        self.topic_selector.setEnabled(not loading)

        self.export_button.setEnabled(
            not loading and self.total_records > 0
        )

        if loading:

            self.previous_button.setEnabled(False)
            self.next_button.setEnabled(False)

            self.result_label.setText(
                "Завантаження..."
            )

        else:

            self.update_pagination()

    def apply_filters(self):

        if self.loading:
            return

        start_time = (
            self.start_date.dateTime()
            .toMSecsSinceEpoch() / 1000
        )

        end_time = (
            self.end_date.dateTime()
            .toMSecsSinceEpoch() / 1000
        )

        if start_time > end_time:

            QMessageBox.warning(
                self,
                "Некоректний період",
                "Початкова дата повинна бути "
                "раніше кінцевої."
            )

            return

        self.active_filter = (
            self.topic_selector.currentData(),
            start_time,
            end_time
        )

        self.page = 0

        self.load_history()

    def load_history(self):

        if self.active_filter is None or self.loading:
            return

        topic, start_time, end_time = self.active_filter

        self.set_loading(True)

        self.worker = HistoryWorker((
            str(self.database.db_path),
            topic,
            start_time,
            end_time,
            self.PAGE_SIZE,
            self.page * self.PAGE_SIZE
        ))

        self.worker.signals.finished.connect(
            self.show_history_result
        )

        self.worker.signals.error.connect(
            self.history_error
        )

        self.thread_pool.start(self.worker)

    @Slot(str)
    def history_error(self, message):

        self.total_records = 0
        self.page = 0

        self.table.setRowCount(0)

        self.min_label.setText("--")
        self.max_label.setText("--")
        self.avg_label.setText("--")

        self.stats_info.setText(
            "Не вдалося завантажити статистику."
        )

        self.set_loading(False)

        self.result_label.setText(
            "Помилка завантаження"
        )

        QMessageBox.warning(
            self, "SQLite", message
        )

    @Slot(object)
    def show_history_result(self, result):

        rows, statistics, total = result

        topic = self.active_filter[0]

        count, minimum, maximum, average = statistics

        self.total_records = count

        self.table.setUpdatesEnabled(False)

        try:

            self.table.clearContents()
            self.table.setRowCount(len(rows))

            for row_index, row in enumerate(rows):

                record_id, timestamp, key, value, raw = row

                name, unit = TOPIC_NAMES.get(
                    key, (key, "")
                )

                date_text = datetime.fromtimestamp(
                    timestamp
                ).strftime("%d.%m.%Y %H:%M:%S")

                if key == "motion":

                    display_value = (
                        "Є рух" if raw == "1"
                        else "Немає руху"
                    )

                elif key == "status":

                    display_value = raw.upper()

                elif key == "iaq_accuracy":

                    display_value = f"{raw}/3"

                else:

                    display_value = raw

                values = [
                    str(record_id),
                    date_text,
                    name,
                    display_value,
                    unit
                ]

                for column, text in enumerate(values):

                    item = QTableWidgetItem(text)

                    if column in (0, 3, 4):

                        item.setTextAlignment(
                            Qt.AlignmentFlag.AlignCenter
                        )

                    self.table.setItem(
                        row_index,
                        column,
                        item
                    )

        finally:

            self.table.setUpdatesEnabled(True)

        self.total_label.setText(
            f"Записів у базі: {total}"
        )

        self.result_label.setText(
            f"Знайдено записів: {count}"
        )

        if topic and minimum is not None:

            name, unit = TOPIC_NAMES.get(
                topic, (topic, "")
            )

            suffix = f" {unit}" if unit else ""

            self.min_label.setText(
                f"{minimum:.2f}{suffix}"
            )

            self.max_label.setText(
                f"{maximum:.2f}{suffix}"
            )

            self.avg_label.setText(
                f"{average:.2f}{suffix}"
            )

            if topic == "iaq":

                self.stats_info.setText(
                    "Архів IAQ може містити дані "
                    "різних алгоритмів. "
                    "Враховуй дату переходу на BSEC."
                )

            else:

                self.stats_info.setText(
                    f"Статистика за період: {name}"
                )

        else:

            self.min_label.setText("--")
            self.max_label.setText("--")
            self.avg_label.setText("--")

            self.stats_info.setText(
                "Вибери один числовий показник "
                "із наявними вимірюваннями."
            )

        self.set_loading(False)

        print(
            f"SQLite: завантажено історію. "
            f"Записів: {count}, "
            f"сторінка: {self.page + 1}"
        )

    def update_pagination(self):

        total_pages = max(
            1,
            math.ceil(
                self.total_records / self.PAGE_SIZE
            )
        )

        self.page_label.setText(
            f"Сторінка {self.page + 1} / {total_pages}"
        )

        self.previous_button.setEnabled(
            not self.loading and self.page > 0
        )

        self.next_button.setEnabled(
            not self.loading
            and self.page + 1 < total_pages
        )

    def previous_page(self):

        if self.loading:
            return

        if self.page > 0:

            self.page -= 1
            self.load_history()

    def next_page(self):

        if self.loading:
            return

        if (
            (self.page + 1) * self.PAGE_SIZE
            < self.total_records
        ):

            self.page += 1
            self.load_history()

    def refresh_to_now(self):

        if self.loading:
            return

        self.end_date.setDateTime(
            QDateTime.currentDateTime()
        )

        self.apply_filters()

    def reset_filters(self):

        if self.loading:
            return

        now = QDateTime.currentDateTime()

        self.start_date.setDateTime(
            now.addSecs(-3600)
        )

        self.end_date.setDateTime(now)

        self.topic_selector.setCurrentIndex(0)

        self.apply_filters()

    def export_csv(self):

        if self.loading or self.active_filter is None:
            return

        if self.total_records == 0:

            QMessageBox.warning(
                self,
                "Експорт CSV",
                "Немає даних для експорту."
            )

            return

        topic, start_time, end_time = self.active_filter

        current_date = datetime.now().strftime(
            "%Y-%m-%d_%H-%M-%S"
        )

        default_name = (
            f"telemetry_{current_date}.csv"
        )

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Зберегти історію вимірювань",
            default_name,
            "CSV файли (*.csv)"
        )

        if not file_path:
            return

        if not file_path.lower().endswith(".csv"):
            file_path += ".csv"

        try:

            rows = self.database.get_export_data(
                topic, start_time, end_time
            )

            exported_count = 0

            with open(
                file_path,
                "w",
                newline="",
                encoding="utf-8-sig"
            ) as file:

                writer = csv.writer(
                    file,
                    delimiter=";"
                )

                writer.writerow([
                    "ID",
                    "Дата та час",
                    "Показник",
                    "Значення",
                    "Одиниця вимірювання"
                ])

                for row in rows:

                    record_id, timestamp, key, value, raw = row

                    name, unit = TOPIC_NAMES.get(
                        key, (key, "")
                    )

                    date_text = datetime.fromtimestamp(
                        timestamp
                    ).strftime("%d.%m.%Y %H:%M:%S")

                    if value is not None:

                        display_value = str(value).replace(
                            ".", ","
                        )

                    else:

                        display_value = raw

                        if display_value.lstrip().startswith(
                            ("=", "+", "-", "@")
                        ):

                            display_value = "'" + display_value

                    writer.writerow([
                        record_id,
                        date_text,
                        name,
                        display_value,
                        unit
                    ])

                    exported_count += 1

            QMessageBox.information(
                self,
                "Експорт завершено",
                f"Експортовано записів: "
                f"{exported_count}\n\n"
                f"Файл:\n{file_path}"
            )

            print(
                f"CSV: експортовано "
                f"{exported_count} записів"
            )

        except Exception as error:

            QMessageBox.critical(
                self,
                "Помилка експорту",
                str(error)
            )
