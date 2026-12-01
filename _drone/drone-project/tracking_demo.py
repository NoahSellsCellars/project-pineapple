
"""
AgriFlight - Continuous Tracking Integration Test

Sends simulated position updates from Python to the JavaFX dashboard.
This test does NOT connect to or control the physical drone.
"""

import time
from drone import api_client

START = (150, 470)

WAYPOINTS = [
    (150, 470),
    (200, 470),
    (250, 470),
    (250, 420),
    (250, 370),
    (200, 370),
    (150, 370),
    (150, 420),
    (150, 470),
]

STEPS_PER_SEGMENT = 10
UPDATE_INTERVAL = 0.15


def interpolate(start, end, steps):
    x1, y1 = start
    x2, y2 = end

    for step in range(1, steps + 1):
        fraction = step / steps

        x = x1 + (x2 - x1) * fraction
        y = y1 + (y2 - y1) * fraction

        yield round(x, 2), round(y, 2)


def main():
    print("\n=== AGRIFLIGHT CONTINUOUS TRACKING TEST ===")
    print("Mode: SIMULATED POSITION DATA")
    print("Physical drone: NOT CONNECTED")
    print("Sending position updates to Java...\n")

    current = START
    successful_updates = 0

    try:
        for waypoint in WAYPOINTS[1:]:
            for position in interpolate(
                current, waypoint, STEPS_PER_SEGMENT
            ):
                x, y = position

                response = api_client.report_position(x, y)

                if response is None:
                    raise RuntimeError(
                        "Java API failed to receive position update."
                    )

                successful_updates += 1

                print(
                    f"Update {successful_updates:03}: "
                    f"x={x}, y={y}"
                )

                time.sleep(UPDATE_INTERVAL)

            current = waypoint

        print("\nTracking test completed!")
        print("Successful updates:", successful_updates)

    except KeyboardInterrupt:
        print("\nTracking test stopped by user.")

    except Exception as error:
        print("\nTRACKING ERROR:", error)


if __name__ == "__main__":
    main()
