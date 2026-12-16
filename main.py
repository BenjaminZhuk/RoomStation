
import sys

from pathlib import Path
from PySide6.QtWidgets import QApplication

from mqtt_client import MQTTClient
from database import Database
from history import HistoryPage
from alerts import AlertsPage
from ui import MainWindow


def main():

    
    if getattr(sys, "frozen", False):

        log_path = (
            Path(sys.executable).resolve().parent
            / "roomstation.log"
        )

        log_file = open(
            log_path,
            "a",
            encoding="utf-8",
            buffering=1
        )

        sys.stdout = log_file
        sys.stderr = log_file

    
    app = QApplication(sys.argv)
    app.setStyle("Fusion")


    database = Database()


    mqtt_client = MQTTClient()

    mqtt_client.data_received.connect(
        database.save_data
    )


    window = MainWindow(mqtt_client)


    window.history_page = HistoryPage(
        database
    )

    window.tabs.addTab(
        window.history_page,
        "Історія"
    )


    window.alerts_page = AlertsPage(
        database,
        mqtt_client
    )

    alerts_index = window.tabs.addTab(
        window.alerts_page,
        "Сповіщення"
    )

    def update_alerts_tab(count):

        if count:

            window.tabs.setTabText(
                alerts_index,
                f"Сповіщення ({count})"
            )

        else:

            window.tabs.setTabText(
                alerts_index,
                "Сповіщення"
            )

    window.alerts_page.active_count_changed.connect(
        update_alerts_tab
    )


    window.charts_page.load_history(
        database
    )

    print(
        f"Записів у базі: "
        f"{database.get_count()}"
    )

    window.show()


    mqtt_client.start()

    try:

        exit_code = app.exec()

    finally:

        window.alerts_page.timer.stop()

        mqtt_client.stop()

        database.close()

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
