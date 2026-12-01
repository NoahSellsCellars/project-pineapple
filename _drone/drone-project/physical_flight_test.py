
"""
AgriFlight - Supervised Physical Tello Movement Test

One short takeoff, one 20 cm forward movement, and one landing.
Streams real Tello telemetry to the terminal and Java dashboard.
Never automatically retries flight commands.
"""

import time

from drone.connection import DroneConnection
from drone.telemetry import DroneTelemetry
from drone import api_client


MINIMUM_BATTERY = 50
ASCENT_TIMEOUT = 12
ASCENT_HEIGHT_CM = 20
LANDING_TIMEOUT = 20
HOVER_SECONDS = 3
MOVE_DISTANCE_CM = 20


def read_packet(telemetry):
    data = telemetry.receive_telemetry()

    if not data or "h" not in data or "bat" not in data:
        return None

    return data



def publish_telemetry(data):
    """Send actual Tello telemetry using the dashboard's expected keys."""
    payload = {
        "bat": data.get("bat"),
        "h": data.get("h"),
        "yaw": data.get("yaw"),
        "pitch": data.get("pitch"),
        "roll": data.get("roll"),
        "temph": data.get("temph"),
        "vgx": data.get("vgx"),
        "vgy": data.get("vgy"),
        "vgz": data.get("vgz"),
    }

    # Do not send missing or internal telemetry values.
    payload = {
        key: value
        for key, value in payload.items()
        if value is not None
    }

    response = api_client.report_physical_telemetry(payload)

    if response is None:
        print("WARNING: Java dashboard telemetry update failed.")



def monitor(telemetry, duration):
    """Print and publish fresh telemetry throughout a time interval."""
    deadline = time.monotonic() + duration
    last_publish = 0

    while time.monotonic() < deadline:
        data = read_packet(telemetry)

        if data is None:
            continue

        now = time.monotonic()

        if now - last_publish >= 0.5:
            print(
                f"BAT {data['bat']}% | "
                f"ALT {data['h']} cm | "
                f"YAW {data.get('yaw', 'N/A')} | "
                f"V=({data.get('vgx', 0)}, "
                f"{data.get('vgy', 0)}, "
                f"{data.get('vgz', 0)})"
            )

            publish_telemetry(data)
            last_publish = now

    return True


def wait_for_ascent(telemetry):
    deadline = time.monotonic() + ASCENT_TIMEOUT

    while time.monotonic() < deadline:
        data = read_packet(telemetry)

        if data is None:
            continue

        print(f"Live altitude: {data['h']} cm")
        publish_telemetry(data)

        if float(data["h"]) >= ASCENT_HEIGHT_CM:
            return True

    return False


def wait_for_landing(telemetry):
    deadline = time.monotonic() + LANDING_TIMEOUT
    grounded_samples = 0
    last_publish = 0

    while time.monotonic() < deadline:
        data = read_packet(telemetry)

        if data is None:
            continue

        height = float(data["h"])
        now = time.monotonic()

        if now - last_publish >= 0.5:
            print(f"Landing telemetry: {height} cm")
            publish_telemetry(data)
            last_publish = now

        if height <= 10:
            grounded_samples += 1
            if grounded_samples >= 3:
                return True
        else:
            grounded_samples = 0

    return False


def main():
    connection = None
    telemetry = None

    try:
        print("\n=== AGRIFLIGHT PHYSICAL MOVEMENT TEST ===")
        print("Physical Tello: CONNECTED TEST")
        print("Movement: 20 cm forward")
        print("Keep the aircraft in sight.")
        print("Use only a clear, open flight area.")

        telemetry = DroneTelemetry(timeout=1)
        connection = DroneConnection(timeout=5)

        print("\nInitializing Tello SDK...")

        if not connection.connect():
            raise RuntimeError("Tello SDK initialization failed.")

        battery_response = connection.send_command("battery?")

        if not battery_response or not battery_response.isdigit():
            raise RuntimeError("Could not verify battery.")

        battery = int(battery_response)
        print(f"Battery: {battery}%")

        if battery < MINIMUM_BATTERY:
            raise RuntimeError("Battery below minimum threshold.")

        print("\nWaiting for fresh grounded telemetry...")

        grounded = False

        for _ in range(12):
            data = read_packet(telemetry)

            if data is not None:
                print(
                    f"Battery: {data['bat']}% | "
                    f"Altitude: {data['h']} cm | "
                    f"Yaw: {data.get('yaw', 'N/A')}"
                )

                publish_telemetry(data)

                if float(data["h"]) <= 10:
                    grounded = True
                    break

        if not grounded:
            raise RuntimeError("Could not verify grounded state.")

        print("\nPreflight checks passed.")

        confirmation = input(
            'Type TAKEOFF to authorize takeoff: '
        ).strip()

        if confirmation != "TAKEOFF":
            print("Takeoff cancelled.")
            return

        telemetry.discard_pending()

        print("\nSending one takeoff command...")
        response = connection.send_command("takeoff")
        print("Takeoff acknowledgment:", repr(response))

        if response is None:
            print("No acknowledgment. Monitoring telemetry; no retry.")

        print("\nWaiting for actual ascent...")
        airborne = wait_for_ascent(telemetry)

        if not airborne:
            print("\nWARNING: Ascent was NOT confirmed.")
            print("Check the aircraft visually.")

            decision = input(
                "If the drone is airborne, type LAND. "
                "If it is grounded, type GROUNDED: "
            ).strip()

            if decision == "LAND":
                telemetry.discard_pending()
                land_response = connection.send_command("land")
                print("Landing acknowledgment:", repr(land_response))

                if wait_for_landing(telemetry):
                    print("\nLANDING CONFIRMED.")
                else:
                    print("\nWARNING: Landing not confirmed.")

            elif decision == "GROUNDED":
                print("Operator reports that the drone is grounded.")

            else:
                print("No command sent. Check the aircraft immediately.")

            return

        print("\nTAKEOFF CONFIRMED.")
        print("Streaming live telemetry during hover...")
        monitor(telemetry, HOVER_SECONDS)

        movement = input(
            "\nType MOVE to authorize one 20 cm forward movement: "
        ).strip()

        if movement != "MOVE":
            print("Movement cancelled. Proceeding to landing.")
        else:
            print("\nSending one forward 20 command...")
            telemetry.discard_pending()

            move_response = connection.send_command("forward 20")
            print("Movement acknowledgment:", repr(move_response))

            if move_response is None:
                print(
                    "No acknowledgment. Do NOT retry. "
                    "Check the aircraft and monitor telemetry."
                )

            print("\nMonitoring live telemetry after movement...")
            monitor(telemetry, 2)

        print("\nSending one landing command...")
        telemetry.discard_pending()

        land_response = connection.send_command("land")
        print("Landing acknowledgment:", repr(land_response))

        print("\nVerifying landing with live telemetry...")
        landed = wait_for_landing(telemetry)

        if landed:
            print("\nLANDING CONFIRMED.")
        else:
            print("\nWARNING: Landing not confirmed.")
            print("Keep the aircraft in sight.")
            print("Use physical controls if it is still airborne.")

    except KeyboardInterrupt:
        print("\nInterrupted. Check the aircraft immediately.")
        print("Use physical controls if it is airborne.")

    except Exception as error:
        print("\nFLIGHT TEST ERROR:", error)
        print("Check the aircraft's physical state.")

    finally:
        if connection:
            connection.close()

        if telemetry:
            telemetry.close()

        print("\nFlight test finished.")


if __name__ == "__main__":
    main()
