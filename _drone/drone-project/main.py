
"""
AgriFlight unified Python runtime.

Python is the sole owner of flight control and flight state.
Java provides farm data and displays Python-reported telemetry.

DRY_RUN=True:
    - Does not connect to the physical Tello.
    - Generates routes from the Java farm hierarchy.
    - Simulates movement through one persistent FlightController.
    - Accepts dashboard commands through CommandServer.
    - Sends estimated position and status to Java.

Physical autonomous flight remains disabled.
"""

import json
import math

from drone import api_client
from drone.flight_controller import FlightController, FlightState
from drone.flight_coordinator import FlightCoordinator
from drone.command_server import CommandServer
from drone.connection import DroneConnection
from drone.commands import DroneCommands
from drone.telemetry import DroneTelemetry
from drone.inspection import (
    get_inspection_buildings,
    inspect_building,
    print_building_report,
    inspection_category_at,
    print_category_report,
)


# SAFETY: Keep True during integration and testing.
DRY_RUN = True

COMMAND_HOST = "127.0.0.1"
COMMAND_PORT = 8081

CM_PER_PIXEL = 0.5

DEFAULT_HOME_X = 150.0
DEFAULT_HOME_Y = 470.0

SIMULATION_SPEED = 75.0
UPDATE_INTERVAL = 0.1


class AgriFlightRuntime:
    """Owns the persistent controller, coordinator, and command server."""

    def __init__(self):
        if not DRY_RUN:
            raise RuntimeError(
                "Physical flight is locked. This runtime is currently "
                "available only in DRY_RUN mode."
            )

        self.connection = None
        self.commands = None
        self.telemetry = None

        # Updated before each operation using the latest farm response.
        self.home = {
            "x": DEFAULT_HOME_X,
            "y": DEFAULT_HOME_Y,
        }

        self.active_scan_farm = None

        self.controller = FlightController(
            connection=self.connection,
            commands=self.commands,
            telemetry=self.telemetry,
            dry_run=True,
            allow_physical_test=False,
            cm_per_pixel=CM_PER_PIXEL,
            start_x=0.0,
            start_y=0.0,
            start_z=0.0,
            position_callback=self.report_position,
            simulation_speed=SIMULATION_SPEED,
            update_interval=UPDATE_INTERVAL,
            waypoint_callback=self.report_waypoint,
        )

        self.coordinator = FlightCoordinator(
            execute_command=self.execute_command,
            request_land=self.request_land,
        )

        self.command_server = CommandServer(
            command_handler=self.coordinator.handle_command,
            status_provider=self.get_status,
            host=COMMAND_HOST,
            port=COMMAND_PORT,
        )

    def start(self):
        """Start the coordinator and dashboard command server."""

        self.coordinator.start()

        try:
            self.command_server.start()
        except Exception:
            self.coordinator.stop()
            raise

        print(
            f"Python command server listening on "
            f"http://{COMMAND_HOST}:{COMMAND_PORT}"
        )

    def stop(self):
        """Stop accepting dashboard commands, then stop the worker."""

        print("\nStopping AgriFlight runtime...")

        try:
            self.command_server.stop()
        except Exception as error:
            print("Command server shutdown warning:", error)

        try:
            self.coordinator.stop(timeout=10)
        except Exception as error:
            print("Coordinator shutdown warning:", error)

        print("AgriFlight runtime stopped.")

    # ---------------------------------------------------------
    # Dashboard status
    # ---------------------------------------------------------

    def get_status(self):
        """Provide a combined coordinator/controller status snapshot."""

        return {
            "coordinator": self.coordinator.get_status(),
            "controller": self.controller.get_status(),
            "flight_state": self.controller.state.value.upper(),
            "dry_run": DRY_RUN,
        }

    # ---------------------------------------------------------
    # Flight coordinator callbacks
    # ---------------------------------------------------------

    def request_land(self):
        """
        Request cancellation from the persistent controller.

        This callback never sends a landing command itself.
        The active route handles the actual landing.
        """

        return self.controller.request_land()

    def execute_command(self, command):
        """Execute one accepted command on the coordinator worker."""

        action = command["action"]

        print(f"\nAgriFlight executing: {action}")

        if action == "land":
            return self.execute_idle_landing()

        if action == "return_home":
            return self.execute_return_home()

        farm = api_client.get_farm()

        if farm is None:
            raise RuntimeError("Could not retrieve current farm data.")

        home_x, home_y = get_home_position(farm)

        self.home["x"] = home_x
        self.home["y"] = home_y

        print(
            f"Farm home position: "
            f"x={home_x:.2f}, y={home_y:.2f}"
        )

        if action == "scan":
            # Clear reports from the previous scan.
            reset_result = api_client.reset_inspections()

            if reset_result is None:
                raise RuntimeError(
                    "Could not reset inspection reports in Java."
                )

            route = build_scan_route(farm, home_x, home_y)

            self.active_scan_farm = farm

            try:
                return self.execute_route(farm, route, action)
            finally:
                self.active_scan_farm = None

        elif action == "visit":
            target_id = command["target_id"]
            target = find_item_by_id(farm, target_id)

            if target is None:
                raise ValueError(
                    f"Farm item ID {target_id!r} was not found."
                )

            route = build_visit_route(
                target,
                home_x,
                home_y,
            )

            return self.execute_route(farm, route, action)

        else:
            raise ValueError(f"Unsupported operation: {action}")

    def execute_idle_landing(self):
        """Handle a landing command when no route is active."""

        if self.controller.state == FlightState.GROUNDED:
            api_client.report_status("Drone already grounded")
            return {
                "completed": True,
                "flight_state": "GROUNDED",
                "message": "Drone is already grounded.",
            }

        landed = self.controller.land()

        if landed:
            self.report_status("Drone landed")

        return {
            "completed": bool(landed),
            "flight_state": self.controller.state.value.upper(),
        }

    def execute_return_home(self):
        """
        Return to the local origin if the controller is airborne.

        Normal scan and visit operations already return home and land.
        This command also safely handles an already-grounded drone.
        """

        if self.controller.state == FlightState.GROUNDED:
            self.report_status("Drone already at home")
            return {
                "completed": True,
                "flight_state": "GROUNDED",
                "message": "Drone is already grounded at its home position.",
            }

        if self.controller.state != FlightState.FLYING:
            raise RuntimeError(
                "Cannot return home while controller state is "
                f"{self.controller.state.value}."
            )

        home_route = [{
            "x": 0.0,
            "y": 0.0,
            "z": 0.0,
        }]

        self.controller.validate_route(home_route)

        result = self.controller.execute_route(home_route)

        if result.get("completed"):
            self.controller.land()

        self.report_status("Return home complete")

        return {
            **result,
            "flight_state": self.controller.state.value.upper(),
        }

    # ---------------------------------------------------------
    # Route execution
    # ---------------------------------------------------------

    def execute_route(self, farm, route, action):
        """Validate, take off, execute, and safely finish a route."""

        if self.controller.state != FlightState.GROUNDED:
            raise RuntimeError(
                "Cannot start a new route while the controller is "
                f"{self.controller.state.value}."
            )

        if not route:
            raise ValueError("The generated route is empty.")

        print("\nGenerated farm-map route:")

        for index, point in enumerate(route, start=1):
            print(
                f"Waypoint {index}: "
                f"x={point['x']:.2f}, "
                f"y={point['y']:.2f}"
            )

        local_route = convert_route_to_local(
            route,
            self.home["x"],
            self.home["y"],
        )

        print("\nConverted local route:")

        for index, point in enumerate(local_route, start=1):
            print(
                f"Waypoint {index}: "
                f"x={point['x']:.2f}, "
                f"y={point['y']:.2f}, "
                f"z={point['z']:.2f}"
            )

        # Validate the complete route before takeoff.
        self.controller.validate_route(local_route)

        print("\nRoute validation successful.")
        print("Controller starting position: (0, 0, 0)")

        self.report_status(
            "Scanning farm" if action == "scan"
            else "Visiting selected farm item"
        )

        self.controller.takeoff()

        result = self.controller.execute_route(local_route)

        # execute_route() already lands after cancellation.
        # Do not send a second landing command in that case.
        if result.get("completed"):
            self.controller.land()

        elif result.get("cancelled"):
            print("\nRoute cancelled. Landing was handled by the controller.")

        self.report_position(
            self.controller.x,
            self.controller.y,
            self.controller.z,
        )

        if result.get("completed"):
            self.report_status("Flight complete. Drone at home.")
            print("\nAgriFlight operation completed.")

        return {
            **result,
            "flight_state": self.controller.state.value.upper(),
            "estimated_position": self.controller.get_status()[
                "estimated_position"
            ],
        }

    # ---------------------------------------------------------
    # Telemetry and inspection reporting
    # ---------------------------------------------------------

    def report_position(self, local_x, local_y, local_z):
        """Convert local controller coordinates to Java map coordinates."""

        farm_x, farm_y = local_to_farm(
            local_x,
            local_y,
            self.home["x"],
            self.home["y"],
        )

        result = api_client.report_position(
            farm_x,
            farm_y,
            local_z,
        )

        if result is None:
            print("Warning: Could not report position to Java.")

    def report_status(self, status):
        result = api_client.report_status(status)

        if result is None:
            print("Warning: Could not report status to Java.")

        print(f"\nDASHBOARD: {status}")

    def report_waypoint(self, waypoint):
        """Report arrival and inspect a building when reached."""

        if "status" in waypoint:
            self.report_status(waypoint["status"])
            return

        # A building waypoint means the drone has arrived
        # and should immediately inspect that building.
        if waypoint.get("role") == "building":
            farm = self.active_scan_farm

            if farm is None:
                print("Warning: No active scan farm available.")
                return

            building_id = waypoint.get("buildingId")
            building = find_item_by_id(farm, building_id)

            if building is None:
                print(
                    f"Warning: Could not find building "
                    f"{building_id!r}."
                )
                return

            building_name = building.get("name", "Unknown Building")

            self.report_status(f"Inspecting {building_name}")

            # Recursively inspect every descendant:
            # containers, items, and nested containers.
            report = inspect_building(building)

            print_building_report(report)

            # Immediately send this building's report to Java.
            result = api_client.report_inspection(report)

            if result is None:
                print(
                    f"WARNING: Could not send inspection for "
                    f"{building_name} to Java."
                )
            else:
                print(
                    f"Inspection successfully sent to Java: "
                    f"{building_name}"
                )

            return

        # Nothing needs to be inspected when the drone reaches home.
        if waypoint.get("role") == "home":
            return

        # Preserve the existing behavior for ordinary visit waypoints.
        local_x = float(waypoint["x"])
        local_y = float(waypoint["y"])

        farm_x, farm_y = local_to_farm(
            local_x,
            local_y,
            self.home["x"],
            self.home["y"],
        )

        farm = api_client.get_farm()

        if farm is None:
            return

        category = inspection_category_at(
            farm,
            farm_x,
            farm_y,
        )

        if category == "livestock":
            self.report_status("Scanning Livestock")
            print_category_report(farm, "livestock")

        elif category == "crops":
            self.report_status("Scanning Crops")
            print_category_report(farm, "crops")


# =============================================================
# Farm hierarchy and route planning
# =============================================================

def _number(value, field_name):
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be numeric.")

    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field_name} must be numeric.")

    if not math.isfinite(result):
        raise ValueError(f"{field_name} must be finite.")

    return result


def item_center(item):
    """Return the center of a farm item using Java's map convention."""

    if not isinstance(item, dict):
        raise ValueError("Farm item must be a dictionary.")

    x = _number(item.get("x"), "item x")
    y = _number(item.get("y"), "item y")
    length = _number(item.get("length"), "item length")
    width = _number(item.get("width"), "item width")

    if length < 0 or width < 0:
        raise ValueError("Farm item dimensions cannot be negative.")

    return {
        "x": x + length / 2,
        "y": y + width / 2,
    }


def get_home_position(farm):
    """
    Find Command Center -> Drone in the latest farm hierarchy.

    The home position is the center of the Drone item.
    """

    if not isinstance(farm, dict):
        raise ValueError("Invalid farm hierarchy.")

    command_center = None

    for child in farm.get("children", []):
        if (
            isinstance(child, dict)
            and child.get("type") == "container"
            and str(child.get("name", "")).strip().lower()
            == "command center"
        ):
            command_center = child
            break

    if command_center is None:
        raise ValueError("Command Center was not found in the farm.")

    drone = None

    for child in command_center.get("children", []):
        if (
            isinstance(child, dict)
            and child.get("type") == "item"
            and str(child.get("name", "")).strip().lower() == "drone"
        ):
            drone = child
            break

    if drone is None:
        raise ValueError("Drone was not found inside the Command Center.")

    return tuple(item_center(drone).values())


def collect_scan_targets(node, targets):
    """
    Reproduce FarmMap.collectInspectionTargets().

    Matching names:
        livestock
        crop
        soy

    Once a matching node is found, add its center and do not
    descend into its children. Preserve farm-tree traversal order.
    """

    if not isinstance(node, dict):
        return

    name = str(node.get("name", "")).lower()

    livestock = "livestock" in name
    crops = "crop" in name or "soy" in name

    if livestock or crops:
        center = item_center(node)

        targets.append({
            "x": center["x"],
            "y": center["y"],
            "name": node.get("name", ""),
            "id": node.get("id"),
        })

        return

    for child in node.get("children", []):
        collect_scan_targets(child, targets)


def build_scan_route(farm, home_x, home_y):
    """
    Build a route that visits every top-level building
    except Command Center, then returns home.
    """

    buildings = get_inspection_buildings(farm)

    if not buildings:
        raise ValueError(
            "No buildings available for inspection."
        )

    route = []

    for building in buildings:
        center = item_center(building)

        route.append({
            "x": center["x"],
            "y": center["y"],
            "name": building.get("name", "Unknown Building"),
            "buildingId": building.get("id"),
            "buildingName": building.get("name", "Unknown Building"),
            "role": "building",
        })

    # Always finish at home.
    route.append({
        "x": home_x,
        "y": home_y,
        "name": "Home",
        "role": "home",
    })

    print(f"\nFound {len(buildings)} buildings to inspect:")

    for building in buildings:
        print(f"  - {building.get('name')} (ID: {building.get('id')})")

    return route


def find_item_by_id(node, target_id):
    """Find an item or container by its Java API ID."""

    if not isinstance(node, dict):
        return None

    if str(node.get("id")) == str(target_id):
        return node

    for child in node.get("children", []):
        result = find_item_by_id(child, target_id)

        if result is not None:
            return result

    return None


def build_visit_route(target, home_x, home_y):
    """Build home -> selected target center -> home."""

    if not isinstance(target, dict):
        raise ValueError("Invalid visit target.")

    if target.get("type") not in ("item", "container"):
        raise ValueError("Only farm items and containers can be visited.")

    center = item_center(target)

    if (
        abs(center["x"] - home_x) < 0.001
        and abs(center["y"] - home_y) < 0.001
    ):
        raise ValueError("The selected target is already at the home position.")

    return [
        {
            "x": center["x"],
            "y": center["y"],
            "name": target.get("name", "Selected target"),
            "id": target.get("id"),
        },
        {
            "x": home_x,
            "y": home_y,
            "name": "Home",
        },
    ]


# =============================================================
# Coordinate conversion
# =============================================================

def farm_to_local(farm_x, farm_y, home_x, home_y):
    """Convert farm-map pixels to local simulation centimeters."""

    return (
        (farm_x - home_x) * CM_PER_PIXEL,
        (farm_y - home_y) * CM_PER_PIXEL,
    )


def local_to_farm(local_x, local_y, home_x, home_y):
    """Convert local simulation centimeters to farm-map pixels."""

    return (
        home_x + local_x / CM_PER_PIXEL,
        home_y + local_y / CM_PER_PIXEL,
    )


def convert_route_to_local(route, home_x, home_y):
    """Convert farm-map waypoints into local 3D controller waypoints."""

    if not isinstance(route, list):
        raise ValueError("Farm route must be a list.")

    local_route = []

    for index, point in enumerate(route, start=1):
        if not isinstance(point, dict):
            raise ValueError(
                f"Waypoint {index} must be a dictionary."
            )

        farm_x = _number(point.get("x"), f"waypoint {index} x")
        farm_y = _number(point.get("y"), f"waypoint {index} y")

        local_x, local_y = farm_to_local(
            farm_x,
            farm_y,
            home_x,
            home_y,
        )

        local_waypoint = {
            "x": local_x,
            "y": local_y,
            "z": 0.0,
        }

        # Preserve inspection metadata through coordinate conversion.
        for key in (
            "role",
            "buildingId",
            "buildingName",
            "name",
            "id",
            "type",
        ):
            if key in point:
                local_waypoint[key] = point[key]

        local_route.append(local_waypoint)

    # Ensure the route ends at local home.
    if local_route:
        last = local_route[-1]

        if math.sqrt(
            last["x"] ** 2
            + last["y"] ** 2
            + last["z"] ** 2
        ) > 0.001:
            local_route.append({
                "x": 0.0,
                "y": 0.0,
                "z": 0.0,
            })

    return local_route


# =============================================================
# CLI
# =============================================================

def show_help():
    print("""
AgriFlight commands
-------------------

Information:
    farm
    drone-status
    status

Flight:
    scan
    visit <item_id>
    return_home
    land

Other:
    help
    quit

All flight commands run through the same coordinator used by
the Java dashboard.
""")


def show_farm():
    farm = api_client.get_farm()

    if farm is None:
        print("Could not retrieve farm data.")
        return

    print("\nAgriFlight farm:")
    print(json.dumps(farm, indent=4))


def submit_cli_command(runtime, action, target_id=None):
    command = {"action": action}

    if target_id is not None:
        command["target_id"] = str(target_id)

    try:
        result = runtime.coordinator.handle_command(command)
        print(result.get("message", "Command accepted."))

    except (ValueError, RuntimeError) as error:
        print("Command rejected:", error)


def main():
    runtime = None

    print("\nAgriFlight drone controller")
    print("---------------------------")
    print("[DRY RUN] Physical Tello connection disabled.")

    try:
        runtime = AgriFlightRuntime()
        runtime.start()

        print("\nDrone controller ready.")
        print("Type 'help' for commands.")
        print("Type 'quit' to exit.")

        while True:
            user_command = input("\ndrone> ").strip()

            if not user_command:
                continue

            parts = user_command.split()
            action = parts[0].lower()

            if action == "quit":
                break

            elif action == "help":
                show_help()

            elif action == "farm":
                show_farm()

            elif action in ("drone-status", "status"):
                print(
                    json.dumps(
                        runtime.get_status(),
                        indent=4,
                    )
                )

            elif action == "scan":
                submit_cli_command(runtime, "scan")

            elif action == "visit":
                if len(parts) != 2:
                    print("Usage: visit <item_id>")
                    continue

                submit_cli_command(
                    runtime,
                    "visit",
                    target_id=parts[1],
                )

            elif action == "return_home":
                submit_cli_command(runtime, "return_home")

            elif action == "land":
                submit_cli_command(runtime, "land")

            else:
                print("Unknown command. Type 'help'.")

    except KeyboardInterrupt:
        print("\nController interrupted.")

    except Exception as error:
        print("\nAgriFlight startup/runtime error:", error)

    finally:
        if runtime is not None:
            runtime.stop()

        print("Controller shut down.")


if __name__ == "__main__":
    main()
