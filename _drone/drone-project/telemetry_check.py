
"""
AgriFlight - Physical Tello Telemetry Check

Connects to the physical Tello, reads battery and live telemetry,
and publishes telemetry to the Java dashboard.

This script NEVER sends takeoff, movement, or landing commands.
"""

import time

from drone.connection import DroneConnection
from drone.telemetry import DroneTelemetry
from drone import api_client


def main():
    connection = None
    telemetry = None

    try:
        print("\n=== AGRIFLIGHT TELEMETRY CHECK ===")
        print("Flight commands: NONE")
        print("Connecting to physical Tello...")

        telemetry = DroneTelemetry(timeout=1)
        connection = DroneConnection(timeout=5)

        if not connection.connect():
            raise RuntimeError("Tello SDK initialization failed.")

        battery = connection.send_command("battery?")

        if not battery or not battery.isdigit():
            raise RuntimeError("Could not read Tello battery.")

        print(f"Tello battery: {battery}%")

        print("\nListening for live telemetry for 15 seconds...")

        deadline = time.monotonic() + 15
        packet_count = 0
        last_publish = 0

        while time.monotonic() < deadline:
            data = telemetry.receive_telemetry()

            if not data or "bat" not in data or "h" not in data:
                continue

            packet_count += 1

            print(
                f"Battery: {data['bat']}% | "
                f"Altitude: {data['h']} cm | "
                f"Yaw: {data.get('yaw', 'N/A')} | "
                f"Pitch: {data.get('pitch', 'N/A')} | "
                f"Roll: {data.get('roll', 'N/A')}"
            )

            now = time.monotonic()

            if now - last_publish >= 0.5:
                keys = (
                    "bat", "h", "yaw", "pitch", "roll",
                    "temph", "vgx", "vgy", "vgz"
                )

                payload = {
                    key: data[key]
                    for key in keys
                    if key in data
                }

                response = api_client.report_physical_telemetry(
                    payload
                )

                if response is None:
                    print("WARNING: Dashboard update failed.")

                last_publish = now

        print(f"\nTelemetry packets received: {packet_count}")

        if packet_count == 0:
            print("ERROR: No live telemetry received.")
        else:
            print("Telemetry check completed.")

    except KeyboardInterrupt:
        print("\nTelemetry check interrupted.")

    except Exception as error:
        print("\nTELEMETRY CHECK ERROR:", error)

    finally:
        if connection is not None:
            connection.close()

        if telemetry is not None:
            telemetry.close()

        print("\nTelemetry check finished. No flight commands were sent.")


if __name__ == "__main__":
    main()
