import time

from drone.connection import DroneConnection
from drone.commands import DroneCommands
from drone.telemetry import DroneTelemetry

print("=== AgriFlight Tello Connection Test ===")
print("Flight commands are disabled for this test.")

telemetry = None
connection = None

try:
    # Start listening for telemetry before initializing SDK mode.
    telemetry = DroneTelemetry(timeout=1)
    connection = DroneConnection(timeout=5)
    commands = DroneCommands(connection)

    print("\n1. Initializing Tello SDK...")
    if not connection.connect():
        print("FAILED: Could not initialize Tello SDK.")
        raise SystemExit(1)

    print("\n2. Querying battery...")
    battery = commands.execute("battery?")
    print("Battery response:", repr(battery))

    print("\n3. Listening for telemetry (up to 10 seconds)...")
    deadline = time.monotonic() + 10
    received = False

    while time.monotonic() < deadline:
        data = telemetry.receive_telemetry()

        if data:
            source = data.get("_source")
            print("Telemetry source:", source)

            if source != DroneConnection.TELLO_IP:
                print("Ignoring telemetry from unexpected source.")
                continue

            print("Telemetry received:")
            for key, value in data.items():
                if not key.startswith("_"):
                    print(f"  {key}: {value}")

            received = True
            break

    if received:
        print("\nSUCCESS: Tello connection and telemetry verified.")
    else:
        print("\nPARTIAL SUCCESS: SDK connected, but no valid telemetry received.")

except OSError as error:
    print("\nNETWORK ERROR:", error)
    print("Check whether another process is using UDP ports 8889 or 8890.")

finally:
    if connection:
        connection.close()
    if telemetry:
        telemetry.close()

    print("\nDiagnostic finished. No flight commands were issued.")
