
import paho.mqtt.client as mqtt

from uuid import uuid4
from PySide6.QtCore import QObject, Signal

from config import (
    MQTT_BROKER,
    MQTT_PORT,
    MQTT_TOPIC,
    MQTT_KEEPALIVE,
    TOPIC_PREFIX
)


class MQTTClient(QObject):

    data_received = Signal(str, str, bool)
    connection_changed = Signal(bool)

    def __init__(self):
        super().__init__()

        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"monitor-{uuid4().hex[:12]}"
        )

        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.client.on_disconnect = self.on_disconnect

        self.client.reconnect_delay_set(
            min_delay=1,
            max_delay=30
        )

    def on_connect(
        self, client, userdata, flags,
        reason_code, properties
    ):
        if reason_code == 0:
            client.subscribe(MQTT_TOPIC)

            self.connection_changed.emit(True)

            print("MQTT: підключено")

        else:
            self.connection_changed.emit(False)

            print(f"MQTT: помилка {reason_code}")

    def on_message(self, client, userdata, msg):

        if not msg.topic.startswith(TOPIC_PREFIX):
            return

        topic = msg.topic[len(TOPIC_PREFIX):]

        payload = msg.payload.decode(
            "utf-8",
            errors="replace"
        ).strip()

        self.data_received.emit(
            topic,
            payload,
            msg.retain
        )

        print(f"{topic}: {payload}")

    def on_disconnect(
        self, client, userdata, disconnect_flags,
        reason_code, properties
    ):
        self.connection_changed.emit(False)

        print("MQTT: з'єднання втрачено")

    def start(self):

        self.client.connect_async(
            MQTT_BROKER,
            MQTT_PORT,
            MQTT_KEEPALIVE
        )

        self.client.loop_start()

    def stop(self):

        self.client.disconnect()
        self.client.loop_stop()
