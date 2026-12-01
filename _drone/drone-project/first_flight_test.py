
"""
AgriFlight - Supervised Tello Flight Test

- Sends one takeoff command.
- Does not interpret a command timeout as proof of failure.
- Monitors telemetry for actual ascent.
- Hovers briefly after ascent is confirmed.
- Sends one landing command.
- Never automatically retries flight commands.
"""

import time

from drone.connection import DroneConnection
from drone.telemetry import DroneTelemetry


MINIMUM_BATTERY = 50
ASCENT_TIMEOUT = 8
ASCENT_HEIGHT_CM = 20
HOVER_SECONDS = 3
LANDING_TIMEOUT = 15


def read_height(telemetry):
    """Read one fresh telemetry packet containing height."""
    data = telemetry.receive_telemetry()

    if data is None or "h" not in data:
        return None

    return float(data["h"])


def wait_for_ascent(telemetry):
    """Wait for telemetry to confirm the drone has climbed."""
    deadline = time.monotonic() + ASCENT_TIMEOUT

    while time.monotonic() < deadline:
        height = read_height(telemetry)

        if height is None:
            continue

        print(f"Current height: {height:.1f} cm")

        if height >= ASCENT_HEIGHT_CM:
            return True

    return False


def wait_for_landing(telemetry):
    """Look for two consecutive low-height telemetry readings."""
    deadline = time.monotonic() + LANDING_TIMEOUT
    grounded_samples = 0

    while time.monotonic() < deadline:
        height = read_height(telemetry)

        if height is None:
            continue

        print(f"Current height: {height:.1f} cm")

        if height <= 10:
            grounded_samples += 1

            if grounded_samples >= 2:
                return True
        else:
            grounded_samples = 0

    return False


def hover_briefly(telemetry):
    """Keep monitoring telemetry during a short stationary hover."""
    deadline = time.monotonic() + HOVER_SECONDS

    while time.monotonic() < deadline:
        height = read_height(telemetry)

        if height is not None:
            print(f"Hovering at {height:.1f} cm")


def main():
    connection = None
    telemetry = None
    landing_confirmed = False

    try:
        print("\n=== AGRIFLIGHT SUPERVISED FLIGHT TEST ===")
        print("Keep the drone in sight throughout the test.")
        print("Be ready to use the physical controls.")

        telemetry = DroneTelemetry(timeout=1)
        connection = DroneConnection(timeout=2)

        print("\nInitializing Tello SDK...")

        if not connection.connect():
            raise RuntimeError("SDK initialization failed.")

        battery_response = connection.send_command("battery?")

        if not battery_response or not battery_response.isdigit():
            raise RuntimeError("Battery query failed.")

        battery = int(battery_response)
        print(f"Battery: {battery}%")

        if battery < MINIMUM_BATTERY:
            raise RuntimeError("Battery below minimum threshold.")

        print("\nChecking grounded telemetry...")

        grounded = False

        for _ in range(8):
            data = telemetry.receive_telemetry()

            if data and "h" in data and "bat" in data:
                height = float(data["h"])
                print(f"Height: {height:.1f} cm")

                if height <= 10:
                    grounded = True
                    break

        if not grounded:
            raise RuntimeError(
                "Could not verify that the drone is grounded."
            )

        print("\nPreflight checks passed.")

        confirmation = input(
            'Type TAKEOFF to authorize one takeoff command: '
        ).strip()

        if confirmation != "TAKEOFF":
            print("Takeoff cancelled.")
            return

        telemetry.discard_pending()

        print("\nSending exactly one takeoff command...")

        # A timeout does NOT prove the command was not executed.
        response = connection.send_command("takeoff")

        print("Takeoff acknowledgment:", repr(response))

        if response is None:
            print(
                "No acknowledgment received. "
                "Continuing to monitor telemetry; NOT retrying."
            )

        print("\nMonitoring for actual ascent...")

        airborne = wait_for_ascent(telemetry)

        if airborne:
            print("\nAscent confirmed by telemetry.")
            print("Beginning short stationary hover.")

            hover_briefly(telemetry)

            print("\nSending one landing command...")
            land_response = connection.send_command("land")
            print("Landing acknowledgment:", repr(land_response))

            print("\nMonitoring descent...")
            landing_confirmed = wait_for_landing(telemetry)

        else:
            print("\nTelemetry did not confirm ascent.")
            print("Look at the aircraft before choosing an action.")

            decision = input(
                "If it is STILL AIRBORNE, type LAND. "
                "If it has landed, type LANDED: "
            ).strip().upper()

            if decision == "LAND":
                print("\nSending one landing command...")
                land_response = connection.send_command("land")
                print("Landing acknowledgment:", repr(land_response))

                print("\nMonitoring descent...")
                landing_confirmed = wait_for_landing(telemetry)

            elif decision == "LANDED":
                landing_confirmed = True

            else:
                print("Unrecognized response. Check the aircraft.")

        if landing_confirmed:
            print("\nLanding confirmed by telemetry or visual check.")
        else:
            print("\nWARNING: Landing has NOT been confirmed.")
            print("Keep the aircraft in sight.")
            print("Use the physical controls if it is still airborne.")
            print("Do not start another test.")

    except KeyboardInterrupt:
        print("\nTest interrupted.")
        print("Check the aircraft immediately.")
        print("Use the physical controls if it is airborne.")

    except Exception as error:
        print("\nTEST ERROR:", error)
        print("Check the aircraft's physical state.")

    finally:
        if connection:
            connection.close()

        if telemetry:
            telemetry.close()

        print("\nTest finished.")


if __name__ == "__main__":
    main()
