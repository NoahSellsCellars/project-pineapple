"""
Read-only DJI Tello telemetry monitor.

Initializes SDK mode, enables telemetry, and forwards
sensor readings to the Java API.

Never issues flight or movement commands.
"""

import time

from drone import api_client
from drone.connection import DroneConnection
from drone.telemetry import DroneTelemetry


PUBLISH_INTERVAL = 1.0


def main():
    connection = DroneConnection(timeout=5.0)
    telemetry = None

    try:
        print("[TELEMETRY] Initializing Tello SDK...")

        if not connection.connect():
            print("[TELEMETRY] SDK initialization failed.")
            return

        print("[TELEMETRY] Enabling telemetry stream...")

        response = connection.send_command("streamon")

        if response != "ok":
            print("[TELEMETRY] Could not enable telemetry:", repr(response))
            return

        telemetry = DroneTelemetry(timeout=1.0)
        last_publish = 0.0

        print("[TELEMETRY] Listening for Tello sensor data.")
        print("[TELEMETRY] No flight commands will be sent.")
        print("[TELEMETRY] Press Ctrl+C to stop.")

        while True:
            readings = telemetry.receive_telemetry()

            if readings is None:
                continue

            now = time.monotonic()

            if now - last_publish < PUBLISH_INTERVAL:
                continue

            result = api_client.report_physical_telemetry(readings)

            if result is None:
                print("[TELEMETRY] Could not publish readings to Java.")
            else:
                print(
                    f"[TELEMETRY] Battery: {readings.get('bat', 'N/A')}% | "
                    f"Height: {readings.get('h', 'N/A')} cm | "
                    f"Yaw: {readings.get('yaw', 'N/A')}"
                )

            last_publish = now

    except KeyboardInterrupt:
        print("\n[TELEMETRY] Monitor stopped.")

    finally:
        if telemetry is not None:
            telemetry.close()

        connection.close()

        api_client.call("DELETE", "/drone/physical-telemetry")

        print("[TELEMETRY] Listener closed.")


if __name__ == "__main__":
    main()