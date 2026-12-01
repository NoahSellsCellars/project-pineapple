
"""
AgriFlight - Supervised First Flight Test

Purpose:
    Verify physical DJI Tello takeoff, stationary hover, and landing.
    Publish live physical telemetry to the Java dashboard.

No horizontal movement is commanded.
Flight commands are never automatically retried.
"""

import time

from drone.connection import DroneConnection
from drone.telemetry import DroneTelemetry
from drone import api_client


MINIMUM_BATTERY = 50
ASCENT_TIMEOUT = 8
ASCENT_HEIGHT_CM = 20
HOVER_SECONDS = 3
LANDING_TIMEOUT = 15


def publish_telemetry(data):
    """Send real Tello telemetry to the Java dashboard."""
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

    payload = {
        key: value
        for key, value in payload.items()
        if value is not None
    }

    try:
        response = api_client.report_physical_telemetry(payload)

        if response is None:
            print("WARNING: Java dashboard telemetry update failed.")

    except Exception as error:
        print(f"WARNING: Telemetry publishing error: {error}")


def read_height(telemetry):
    """Return a valid live Tello telemetry packet."""
    data = telemetry.receive_telemetry()

    if not data or "h" not in data or "bat" not in data:
        return None

    return data


def wait_for_ascent(telemetry):
    """Wait until live telemetry confirms the drone has lifted off."""
    deadline = time.monotonic() + ASCENT_TIMEOUT

    while time.monotonic() < deadline:
        data = read_height(telemetry)

        if data is None:
            continue

        publish_telemetry(data)

        height = float(data["h"])

        print(
            f"Ascending | Battery: {data['bat']}% | "
            f"Altitude: {height} cm | "
            f"Yaw: {data.get('yaw', 'N/A')}"
        )

        if height >= ASCENT_HEIGHT_CM:
            return True

    return False


def hover(telemetry, duration):
    """Monitor and publish live telemetry during stationary hover."""
    deadline = time.monotonic() + duration

    print("\nHovering. No horizontal movement will be commanded.")

    while time.monotonic() < deadline:
        data = read_height(telemetry)

        if data is None:
            continue

        publish_telemetry(data)

        print(
            f"Hover | Battery: {data['bat']}% | "
            f"Altitude: {data['h']} cm | "
            f"Yaw: {data.get('yaw', 'N/A')}"
        )


def wait_for_landing(telemetry):
    """Require two consecutive grounded telemetry readings."""
    deadline = time.monotonic() + LANDING_TIMEOUT
    grounded_samples = 0

    while time.monotonic() < deadline:
        data = read_height(telemetry)

        if data is None:
            continue

        publish_telemetry(data)

        height = float(data["h"])

        print(
            f"Landing | Battery: {data['bat']}% | "
            f"Altitude: {height} cm"
        )

        if height <= 10:
            grounded_samples += 1

            if grounded_samples >= 2:
                return True
        else:
            grounded_samples = 0

    return False


def main():
    connection = None
    telemetry = None

    try:
        print("\n=== AGRIFLIGHT FIRST FLIGHT TEST ===")
        print("Aircraft: Physical DJI Tello")
        print("Flight: Takeoff, stationary hover, landing")
        print("Horizontal movement: NONE")
        print("\nKeep the drone in sight.")
        print("Use a clear, level indoor flight area.")
        print("Keep people and pets away from the propellers.")

        telemetry = DroneTelemetry(timeout=1)
        connection = DroneConnection(timeout=5)

        print("\nInitializing Tello SDK...")

        if not connection.connect():
            raise RuntimeError("Tello SDK initialization failed.")

        print("Tello SDK initialized.")

        print("\nChecking battery...")

        battery_response = connection.send_command("battery?")

        if not battery_response or not battery_response.isdigit():
            raise RuntimeError("Could not verify battery level.")

        battery = int(battery_response)
        print(f"Battery: {battery}%")

        if battery < MINIMUM_BATTERY:
            raise RuntimeError(
                f"Battery is below the {MINIMUM_BATTERY}% minimum."
            )

        print("\nChecking grounded telemetry...")

        grounded = False

        for _ in range(12):
            data = read_height(telemetry)

            if data is None:
                continue

            publish_telemetry(data)

            height = float(data["h"])

            print(
                f"Battery: {data['bat']}% | "
                f"Altitude: {height} cm | "
                f"Yaw: {data.get('yaw', 'N/A')}"
            )

            if height <= 10:
                grounded = True
                break

        if not grounded:
            raise RuntimeError(
                "Could not confirm the drone is grounded."
            )

        print("\nPreflight checks passed.")

        confirmation = input(
            "\nType TAKEOFF to authorize the first flight: "
        ).strip()

        if confirmation != "TAKEOFF":
            print("Takeoff cancelled.")
            return

        telemetry.discard_pending()

        print("\nSending one takeoff command...")

        response = connection.send_command("takeoff")

        print("Takeoff acknowledgment:", repr(response))

        if response is None:
            print(
                "No acknowledgment received. "
                "Do not resend the takeoff command."
            )

        print("\nWaiting for live telemetry to confirm ascent...")

        airborne = wait_for_ascent(telemetry)

        if not airborne:
            print("\nWARNING: Ascent was not confirmed by telemetry.")
            print("Check the aircraft visually.")

            decision = input(
                "If the drone is airborne, type LAND to send one "
                "landing command. If it is already grounded, type "
                "GROUNDED: "
            ).strip()

            if decision == "LAND":
                telemetry.discard_pending()
                land_response = connection.send_command("land")
                print("Landing acknowledgment:", repr(land_response))

                if wait_for_landing(telemetry):
                    print("\nLANDING CONFIRMED.")
                else:
                    print("\nWARNING: Landing is not confirmed.")

            elif decision == "GROUNDED":
                print("Operator reports that the drone is grounded.")

            else:
                print("No command sent. Check the aircraft immediately.")

            return

        print("\nTAKEOFF CONFIRMED.")

        hover(telemetry, HOVER_SECONDS)

        print("\nSending one landing command...")

        telemetry.discard_pending()

        land_response = connection.send_command("land")

        print("Landing acknowledgment:", repr(land_response))

        if land_response is None:
            print(
                "No landing acknowledgment. "
                "Do not automatically resend the command."
            )

        print("\nVerifying landing with live telemetry...")

        if wait_for_landing(telemetry):
            print("\nLANDING CONFIRMED.")
            print("First flight test completed successfully.")
        else:
            print("\nWARNING: Landing was not confirmed.")
            print("Keep the aircraft in sight.")
            print("Check its physical state immediately.")

    except KeyboardInterrupt:
        print("\nTest interrupted.")
        print("Check the aircraft immediately.")

    except Exception as error:
        print("\nFIRST FLIGHT TEST ERROR:", error)
        print("Check the aircraft's physical state.")

    finally:
        if connection is not None:
            connection.close()

        if telemetry is not None:
            telemetry.close()

        print("\nFirst flight test finished.")


if __name__ == "__main__":
    main()
