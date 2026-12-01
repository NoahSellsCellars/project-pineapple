
"""
Receives and parses DJI Tello state telemetry over UDP port 8890.
"""

import socket
import time


class DroneTelemetry:
    LOCAL_PORT = 8890
    TELLO_IP = "192.168.10.1"

    def __init__(self, timeout=1):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("", self.LOCAL_PORT))
        self.sock.settimeout(timeout)
        self.closed = False

    def receive_telemetry(self):
        if self.closed:
            return None

        try:
            packet, address = self.sock.recvfrom(2048)

            # Reject packets not sent by the Tello.
            if address[0] != self.TELLO_IP:
                print(
                    "Ignoring telemetry from unexpected IP:",
                    address[0]
                )
                return None

            raw = packet.decode(
                "utf-8",
                errors="replace"
            ).strip()

            data = self.parse_telemetry(raw)

            # Reject empty or malformed telemetry.
            if not data:
                return None

            data["_received_at"] = time.monotonic()
            data["_source"] = address[0]

            return data

        except socket.timeout:
            return None

        except OSError as error:
            if not self.closed:
                print("Telemetry socket error:", error)
            return None

    @staticmethod
    def parse_telemetry(raw_data):
        telemetry = {}

        for field in raw_data.split(";"):
            if not field or ":" not in field:
                continue

            key, value = field.split(":", 1)
            key = key.strip()
            value = value.strip()

            if not key:
                continue

            try:
                number = float(value)
                if not number.is_integer():
                    telemetry[key] = number
                else:
                    telemetry[key] = int(number)
            except ValueError:
                telemetry[key] = value

        return telemetry

    def discard_pending(self):
        """Discard packets already queued on the telemetry socket."""
        if self.closed:
            return

        previous_timeout = self.sock.gettimeout()

        try:
            self.sock.setblocking(False)

            while True:
                try:
                    self.sock.recvfrom(2048)
                except BlockingIOError:
                    break
        finally:
            self.sock.settimeout(previous_timeout)

    def close(self):
        if not self.closed:
            self.closed = True
            self.sock.close()
