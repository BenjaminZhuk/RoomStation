
import sqlite3
import time
import math
import sys

from pathlib import Path
from PySide6.QtCore import QObject, Slot

from config import DATABASE_NAME


class Database(QObject):

    NUMERIC_TOPICS = {
        "temperature",
        "humidity",
        "pressure_mmhg",
        "gas_kohms",
        "iaq",
        "iaq_accuracy",
        "motion"
    }

    TEXT_TOPICS = {
        "iaq_category",
        "status"
    }

    def __init__(self):
        super().__init__()

        if getattr(sys, "frozen", False):
            base_path = Path(
                sys.executable
            ).resolve().parent
        else:
            base_path = Path(
                __file__
            ).resolve().parent

        self.db_path = base_path / DATABASE_NAME

        self.connection = sqlite3.connect(
            self.db_path,
            timeout=5
        )

        self.connection.execute(
            "PRAGMA journal_mode=WAL"
        )

        self.connection.execute(
            "PRAGMA synchronous=NORMAL"
        )

        self.create_tables()

        print("SQLite: базу даних відкрито")
        print(f"SQLite: {self.db_path}")

    def create_tables(self):

        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                topic TEXT NOT NULL,
                value REAL,
                raw_value TEXT NOT NULL
            )
        """)

        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL
            )
        """)

        self.connection.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_telemetry_timestamp
            ON telemetry(timestamp)
        """)

        self.connection.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_telemetry_topic_timestamp
            ON telemetry(topic, timestamp)
        """)

        self.connection.execute("""
            CREATE INDEX IF NOT EXISTS
            idx_events_timestamp
            ON events(timestamp)
        """)

        self.connection.commit()

    @Slot(str, str, bool)
    def save_data(self, topic, payload, retained):

        if retained:
            return

        value = None

        if topic in self.NUMERIC_TOPICS:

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

            if topic == "iaq_accuracy":
                if value not in (0, 1, 2, 3):
                    return

            if topic == "humidity" and not 0 <= value <= 100:
                return

        elif topic not in self.TEXT_TOPICS:
            return

        try:

            self.connection.execute("""
                INSERT INTO telemetry (
                    timestamp,
                    topic,
                    value,
                    raw_value
                )
                VALUES (?, ?, ?, ?)
            """, (
                time.time(),
                topic,
                value,
                payload
            ))

            self.connection.commit()

            print(f"SQLite: збережено {topic}")

        except sqlite3.Error as error:

            self.connection.rollback()

            print(f"SQLite: помилка запису: {error}")

    def get_count(self):

        return self.connection.execute("""
            SELECT COUNT(*) FROM telemetry
        """).fetchone()[0]

    def get_history(
        self, topic, start_time, end_time
    ):

        return self.connection.execute("""
            SELECT timestamp, value, raw_value
            FROM telemetry
            WHERE topic = ?
            AND timestamp BETWEEN ? AND ?
            ORDER BY timestamp ASC, id ASC
        """, (
            topic,
            start_time,
            end_time
        )).fetchall()

    @staticmethod
    def build_filter(topic, start_time, end_time):

        conditions = [
            "timestamp BETWEEN ? AND ?"
        ]

        params = [start_time, end_time]

        if topic:

            conditions.append("topic = ?")
            params.append(topic)

        return " AND ".join(conditions), params

    def get_filtered_history(
        self, topic, start_time, end_time,
        limit=100, offset=0
    ):

        where, params = self.build_filter(
            topic, start_time, end_time
        )

        rows = self.connection.execute(
            f"""
            SELECT id, timestamp, topic,
                   value, raw_value
            FROM telemetry
            WHERE {where}
            ORDER BY timestamp DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            params + [limit, offset]
        ).fetchall()

        statistics = self.connection.execute(
            f"""
            SELECT COUNT(*),
                   MIN(value),
                   MAX(value),
                   AVG(value)
            FROM telemetry
            WHERE {where}
            """,
            params
        ).fetchone()

        return rows, statistics

    @staticmethod
    def read_history_page(
        db_path, topic, start_time,
        end_time, limit, offset
    ):

        connection = sqlite3.connect(
            db_path,
            timeout=5
        )

        try:

            connection.execute(
                "PRAGMA query_only=ON"
            )

            connection.execute("BEGIN")

            where, params = Database.build_filter(
                topic, start_time, end_time
            )

            rows = connection.execute(
                f"""
                SELECT id, timestamp, topic,
                       value, raw_value
                FROM telemetry
                WHERE {where}
                ORDER BY timestamp DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                params + [limit, offset]
            ).fetchall()

            if topic:

                statistics = connection.execute(
                    f"""
                    SELECT COUNT(*),
                           MIN(value),
                           MAX(value),
                           AVG(value)
                    FROM telemetry
                    WHERE {where}
                    """,
                    params
                ).fetchone()

            else:

                count = connection.execute(
                    f"""
                    SELECT COUNT(*)
                    FROM telemetry
                    WHERE {where}
                    """,
                    params
                ).fetchone()[0]

                statistics = (
                    count, None, None, None
                )

            total = connection.execute("""
                SELECT COUNT(*) FROM telemetry
            """).fetchone()[0]

            return rows, statistics, total

        finally:

            connection.close()

    def get_export_data(
        self, topic, start_time, end_time
    ):

        where, params = self.build_filter(
            topic, start_time, end_time
        )

        return self.connection.execute(
            f"""
            SELECT id, timestamp, topic,
                   value, raw_value
            FROM telemetry
            WHERE {where}
            ORDER BY timestamp ASC, id ASC
            """,
            params
        )

    def close(self):

        if self.connection is not None:

            self.connection.commit()
            self.connection.close()
            self.connection = None

            print("SQLite: базу даних закрито")
