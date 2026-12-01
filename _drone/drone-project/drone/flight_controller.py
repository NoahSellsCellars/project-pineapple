
"""
AgriFlight flight controller.

Executes Java-generated waypoints in simulation.

Physical flight safeguards:
- Disabled unless explicitly enabled for a controlled test.
- Autonomous physical routes are blocked.
- Map coordinates are pixels, not physical measurements.
- Dead reckoning is not verified localization.
"""

import math
import time
import threading
from enum import Enum


class FlightState(Enum):
    GROUNDED = "grounded"
    TAKING_OFF = "taking_off"
    FLYING = "flying"
    LANDING = "landing"
    ERROR = "error"


class FlightCancelled(Exception):
    """Raised when an active route receives a landing request."""



class FlightController:
    MAP_WIDTH = 800
    MAP_HEIGHT = 600

    MIN_MOVEMENT_CM = 20
    MAX_MOVEMENT_CM = 500

    def __init__(
        self,
        connection,
        commands=None,
        telemetry=None,
        dry_run=True,
        cm_per_pixel=0.5,
        heading_offset_deg=0.0,
        start_x=400.0,
        start_y=300.0,
        start_z=0.0,
        minimum_battery=25,
        maximum_altitude_cm=150,
        max_segment_cm=100,
        allow_physical_test=False,
        position_callback=None,
        simulation_speed=100.0,
        update_interval=0.1,
        waypoint_callback=None,
        building_hover_seconds=2.5
    ):
        self.connection = connection
        self.commands = commands
        self.telemetry = telemetry
        self.dry_run = bool(dry_run)
        self.allow_physical_test = bool(allow_physical_test)
        self.position_callback = position_callback
        self.simulation_speed = float(simulation_speed)
        self.update_interval = float(update_interval)
        self.waypoint_callback = waypoint_callback

        if (
            isinstance(building_hover_seconds, bool)
            or not isinstance(building_hover_seconds, (int, float))
            or not math.isfinite(building_hover_seconds)
            or building_hover_seconds < 0
        ):
            raise ValueError(
                "building_hover_seconds must be a finite, nonnegative number."
            )

        self.building_hover_seconds = float(building_hover_seconds)

        if not math.isfinite(self.simulation_speed) or self.simulation_speed <= 0:
            raise ValueError("simulation_speed must be positive.")

        if not math.isfinite(self.update_interval) or self.update_interval <= 0:
            raise ValueError("update_interval must be positive.")

        numeric_values = {
            "cm_per_pixel": cm_per_pixel,
            "heading_offset_deg": heading_offset_deg,
            "start_x": start_x,
            "start_y": start_y,
            "start_z": start_z,
            "minimum_battery": minimum_battery,
            "maximum_altitude_cm": maximum_altitude_cm,
            "max_segment_cm": max_segment_cm,
        }

        for name, value in numeric_values.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be numeric.")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite.")

        if cm_per_pixel <= 0:
            raise ValueError("cm_per_pixel must be positive.")

        if not 0 <= minimum_battery <= 100:
            raise ValueError("minimum_battery must be between 0 and 100.")

        if maximum_altitude_cm <= 0:
            raise ValueError("maximum_altitude_cm must be positive.")

        if not self.MIN_MOVEMENT_CM <= max_segment_cm <= self.MAX_MOVEMENT_CM:
            raise ValueError("max_segment_cm must be between 20 and 500.")

        self.cm_per_pixel = float(cm_per_pixel)
        self.heading_offset_deg = float(heading_offset_deg)
        self.minimum_battery = float(minimum_battery)
        self.maximum_altitude_cm = float(maximum_altitude_cm)
        self.max_segment_cm = int(max_segment_cm)

        # Local 3D drone coordinates.
        # The drone starts at the origin, independently of farm-map pixels.
        self.x = float(start_x)
        self.y = float(start_y)
        self.z = float(start_z)

        self.state = FlightState.GROUNDED
        self._landing_requested = threading.Event()
        self.estimated_yaw = 0.0
        self.command_log = []

        self._validate_waypoint({"x": self.x, "y": self.y, "z": self.z})

    def _log(self, message):
        print("[FlightController]", message)

    def _require_physical_test_permission(self):
        if self.dry_run:
            return

        if not self.allow_physical_test:
            raise RuntimeError(
                "Physical flight is locked. Controlled physical testing "
                "has not been explicitly enabled."
            )

    def _send(self, command):
        self.command_log.append(command)
        self._log(f"COMMAND: {command}")

        if self.dry_run:
            return "ok"

        self._require_physical_test_permission()

        if self.connection is None or not self.connection.connected:
            self.state = FlightState.ERROR
            raise RuntimeError("Drone connection is not active.")

        # Never retry a movement command automatically.
        response = self.connection.send_command(command)

        if not isinstance(response, str) or response.strip().lower() != "ok":
            self.state = FlightState.ERROR
            raise RuntimeError(
                f"Command was not acknowledged: {command}; "
                f"response={response!r}"
            )

        return response

    def _read_telemetry(self, timeout=3.0):
        if self.dry_run:
            return None

        if self.telemetry is None:
            raise RuntimeError("Physical operation requires telemetry.")

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            data = self.telemetry.receive_telemetry()

            if not isinstance(data, dict):
                continue

            # Require telemetry from the actual Tello.
            source = data.get("_source")
            if source != "192.168.10.1":
                continue

            received_at = data.get("_received_at")

            if (
                isinstance(received_at, bool)
                or not isinstance(received_at, (int, float))
                or not math.isfinite(received_at)
            ):
                raise RuntimeError("Telemetry timestamp is missing or invalid.")

            age = time.monotonic() - received_at

            # Reject timestamps from the future.
            if age < 0:
                raise RuntimeError("Telemetry timestamp is in the future.")

            # Ignore old packets and keep waiting for fresh telemetry.
            if age > 2.0:
                continue

            return data

        raise RuntimeError("Fresh telemetry was not received in time.")

    def _check_safety(self):
        if self.dry_run:
            return None

        data = self._read_telemetry()

        battery = data.get("bat")
        altitude = data.get("h")
        yaw = data.get("yaw")

        # Require actual numeric values, not strings or booleans.
        for name, value in (
            ("Battery", battery),
            ("Altitude", altitude),
            ("Heading", yaw),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise RuntimeError(
                    f"{name} telemetry is missing or invalid."
                )

        if not 0 <= battery <= 100:
            raise RuntimeError("Battery telemetry is outside 0–100%.")

        if battery < self.minimum_battery:
            raise RuntimeError(
                f"Battery too low: {battery}% "
                f"(minimum {self.minimum_battery}%)."
            )

        if altitude < 0:
            raise RuntimeError("Altitude telemetry is negative.")

        if altitude > self.maximum_altitude_cm:
            raise RuntimeError(
                f"Altitude limit exceeded: {altitude} cm."
            )

        # Tello reports yaw in the range -180 to 180 degrees.
        if not -180 <= yaw <= 180:
            raise RuntimeError("Heading telemetry is outside its valid range.")

        self.estimated_yaw = float(yaw) % 360

        return data
    
    @staticmethod
    def _normalize_angle(angle):
        return (angle + 180) % 360 - 180

    def _rotate_to(self, target_yaw):
        if self.estimated_yaw is None:
            raise RuntimeError("Current heading is unknown.")

        difference = self._normalize_angle(
            target_yaw - self.estimated_yaw
        )

        if abs(difference) < 3:
            return

        direction = "cw" if difference > 0 else "ccw"
        degrees = int(round(abs(difference)))
        degrees = max(1, min(degrees, 360))

        self._check_landing_request()
        self._send(f"{direction} {degrees}")

        if self.dry_run:
            self.estimated_yaw = target_yaw % 360
            return

        # Acknowledgment does not prove the rotation completed.
        # Wait for telemetry to report the resulting heading.
        deadline = time.monotonic() + 5.0

        while time.monotonic() < deadline:
            data = self._read_telemetry(timeout=1.0)
            yaw = data.get("yaw")

            if yaw is None:
                continue

            self.estimated_yaw = float(yaw) % 360

            remaining = abs(
                self._normalize_angle(target_yaw - self.estimated_yaw)
            )

            if remaining <= 8:
                return

        raise RuntimeError("Drone heading did not reach the target.")

    def _movement_segments(self, distance_cm):
        if not math.isfinite(distance_cm) or distance_cm < 0:
            raise ValueError("Movement distance must be finite and nonnegative.")

        total = int(math.floor(distance_cm + 0.5))

        if total == 0:
            return 0, []

        if total < self.MIN_MOVEMENT_CM:
            raise ValueError(
                f"Movement is {total} cm; Tello minimum is "
                f"{self.MIN_MOVEMENT_CM} cm."
            )

        if total > self.MAX_MOVEMENT_CM:
            raise ValueError(
                f"Movement of {total} cm exceeds the "
                f"{self.MAX_MOVEMENT_CM} cm maximum."
            )

        segment_count = math.ceil(total / self.max_segment_cm)

        if total < segment_count * self.MIN_MOVEMENT_CM:
            raise ValueError(
                f"Cannot divide {total} cm into valid movement segments."
            )

        base, remainder = divmod(total, segment_count)

        segments = [
            base + (1 if index < remainder else 0)
            for index in range(segment_count)
        ]

        return total, segments

    def _move_forward(self, segments):
        for segment in segments:
            self._check_landing_request()
            self._check_safety()
            self._send(f"forward {segment}")

    def _move_vertical(self, segments, direction):
        if direction not in ("up", "down"):
            raise ValueError("Vertical direction must be 'up' or 'down'.")

        for segment in segments:
            self._check_landing_request()
            self._check_safety()
            self._send(f"{direction} {segment}")

    def _validate_waypoint(self, waypoint):
        if not isinstance(waypoint, dict):
            raise ValueError("Each waypoint must be a dictionary.")

        if not all(key in waypoint for key in ("x", "y")):
            raise ValueError("Waypoint must contain x and y.")

        try:
            x = float(waypoint["x"])
            y = float(waypoint["y"])
            z = float(waypoint.get("z", 0.0))
        except (TypeError, ValueError):
            raise ValueError("Waypoint coordinates must be numeric.")

        if not all(math.isfinite(value) for value in (x, y, z)):
            raise ValueError("Waypoint coordinates must be finite.")

        if not 0 <= z <= self.maximum_altitude_cm:
            raise ValueError(
                f"Waypoint altitude must be between 0 and "
                f"{self.maximum_altitude_cm} cm."
            )

        return x, y, z

    def _plan_waypoint(self, current_x, current_y, waypoint, current_z=0.0):
        target_x, target_y, target_z = self._validate_waypoint(waypoint)

        dx = target_x - current_x
        dy = target_y - current_y
        dz = target_z - current_z

        horizontal_distance = math.hypot(dx, dy)
        vertical_distance = abs(dz)

        if horizontal_distance < 1e-9 and vertical_distance < 1e-9:
            return {
                "target_x": target_x,
                "target_y": target_y,
                "target_z": target_z,
                "target_yaw": None,
                "horizontal_distance": 0.0,
                "vertical_distance": 0.0,
                "segments": [],
                "vertical_segments": [],
                "vertical_direction": None,
                "actual_x": current_x,
                "actual_y": current_y,
                "actual_z": current_z,
            }

        horizontal_total, horizontal_segments = self._movement_segments(
            horizontal_distance
        )

        vertical_total, vertical_segments = self._movement_segments(
            vertical_distance
        )

        target_yaw = None

        if horizontal_distance > 1e-9:
            map_bearing = math.degrees(math.atan2(dy, dx))
            target_yaw = (
                self.heading_offset_deg + map_bearing
            ) % 360

        actual_distance = (
            horizontal_total / horizontal_distance
            if horizontal_distance > 1e-9
            else 0.0
        )

        actual_z = current_z

        if vertical_distance > 1e-9:
            actual_z += math.copysign(vertical_total, dz)

        return {
            "target_x": target_x,
            "target_y": target_y,
            "target_z": target_z,
            "target_yaw": target_yaw,
            "horizontal_distance": horizontal_distance,
            "vertical_distance": vertical_distance,
            "segments": horizontal_segments,
            "vertical_segments": vertical_segments,
            "vertical_direction": (
                "up" if dz > 0 else "down"
            ) if vertical_distance > 1e-9 else None,
            "actual_x": current_x + dx * actual_distance,
            "actual_y": current_y + dy * actual_distance,
            "actual_z": actual_z,
        }

    def validate_route(self, route):
        if not isinstance(route, list):
            raise ValueError("Route must be a list.")

        simulated_x = self.x
        simulated_y = self.y
        simulated_z = self.z
        plans = []

        for index, waypoint in enumerate(route):
            try:
                plan = self._plan_waypoint(
                    simulated_x,
                    simulated_y,
                    waypoint,
                    simulated_z
                )
            except (ValueError, TypeError) as error:
                raise ValueError(
                    f"Invalid waypoint {index + 1}: {error}"
                ) from error

            plans.append(plan)
            simulated_x = plan["actual_x"]
            simulated_y = plan["actual_y"]
            simulated_z = plan["actual_z"]

        self._log(f"Route validated: {len(plans)} waypoints.")
        return plans

    def takeoff(self):
        if self.state != FlightState.GROUNDED:
            raise RuntimeError(
                f"Cannot take off while state is {self.state.value}."
            )

        if not self.dry_run:
            self._require_physical_test_permission()
            self._check_safety()

        self._landing_requested.clear()
        self.state = FlightState.TAKING_OFF

        try:
            self._send("takeoff")

            if self.dry_run:
                self.state = FlightState.FLYING
                self._log("Simulated takeoff complete.")
                return

            # Verify altitude change; "ok" alone is insufficient.
            deadline = time.monotonic() + 8.0

            while time.monotonic() < deadline:
                data = self._read_telemetry(timeout=1.0)

                if data.get("h", 0) > 10:
                    self.state = FlightState.FLYING
                    self.estimated_yaw = float(data["yaw"]) % 360
                    self._log("Takeoff verified by altitude telemetry.")
                    return

            self.state = FlightState.ERROR
            raise RuntimeError(
                "Takeoff was acknowledged, but altitude increase "
                "was not verified. Do not assume the drone is grounded."
            )

        except Exception:
            if self.state == FlightState.TAKING_OFF:
                self.state = FlightState.ERROR
            raise

    def land(self):
        if self.state == FlightState.GROUNDED:
            return True

        self.state = FlightState.LANDING

        try:
            self._send("land")

            if self.dry_run:
                self._landing_requested.clear()
                self.state = FlightState.GROUNDED
                self._log("Simulated landing complete.")
                return True

            deadline = time.monotonic() + 12.0

            while time.monotonic() < deadline:
                data = self._read_telemetry(timeout=1.0)

                if data.get("h", 999) <= 10:
                    self._landing_requested.clear()
                    self.state = FlightState.GROUNDED
                    self._log("Landing verified by altitude telemetry.")
                    return True

            self.state = FlightState.ERROR
            raise RuntimeError(
                "Landing was acknowledged, but grounded altitude "
                "was not verified."
            )

        except Exception:
            self.state = FlightState.ERROR
            raise

    def emergency_land(self):
        self._log("EMERGENCY LANDING REQUESTED")

        if self.dry_run:
            self.command_log.append("land")
            self.state = FlightState.GROUNDED
            return True

        if self.connection is None or not self.connection.connected:
            self.state = FlightState.ERROR
            self._log("Cannot send emergency landing: no active connection.")
            return False

        # Do not retry. A timeout leaves the physical state uncertain.
        try:
            self.command_log.append("land")
            response = self.connection.send_command("land")

            if isinstance(response, str) and response.strip().lower() == "ok":
                self.state = FlightState.LANDING
                self._log(
                    "Landing command acknowledged; touchdown is unverified."
                )
                return True

            self.state = FlightState.ERROR
            self._log(f"Emergency landing response: {response!r}")
            return False

        except Exception as error:
            self.state = FlightState.ERROR
            self._log(f"Emergency landing failed: {error}")
            return False

    def _report_position(self):
        if self.position_callback is None:
            return

        try:
            self.position_callback(self.x, self.y, self.z)
        except Exception as error:
            self._log(f"Position reporting failed: {error}")

    def _simulate_movement(self, target_x, target_y, target_z):
        start_x = self.x
        start_y = self.y
        start_z = self.z

        dx = target_x - start_x
        dy = target_y - start_y
        dz = target_z - start_z

        distance = math.sqrt(dx * dx + dy * dy + dz * dz)

        if distance == 0:
            self._report_position()
            return

        duration = distance / self.simulation_speed
        steps = max(1, math.ceil(duration / self.update_interval))

        
        for step in range(1, steps + 1):
            self._check_landing_request()

            progress = step / steps

            self.x = start_x + dx * progress
            self.y = start_y + dy * progress
            self.z = start_z + dz * progress

            self._report_position()

            if step < steps:
                interrupted = self._landing_requested.wait(
                    duration / steps
                )

                if interrupted:
                    self._check_landing_request()


    def move_to_waypoint(self, waypoint):
        if self.state != FlightState.FLYING:
            raise RuntimeError("Drone must be flying to navigate.")

        self._check_landing_request()

        if not self.dry_run:
            raise RuntimeError(
                "Physical waypoint navigation is disabled. "
                "It requires calibrated localization and obstacle avoidance."
            )

        plan = self._plan_waypoint(
            self.x,
            self.y,
            waypoint,
            self.z
        )

        if (
            not plan["segments"]
            and not plan["vertical_segments"]
        ):
            self._log("Skipping duplicate waypoint.")
            self._report_position()
            return

        # Phase 1: horizontal movement.
        if plan["segments"]:
            if plan["target_yaw"] is not None:
                self._check_landing_request()
                self._rotate_to(plan["target_yaw"])

            self._check_landing_request()
            self._move_forward(plan["segments"])

            self._simulate_movement(
                plan["actual_x"],
                plan["actual_y"],
                self.z
            )

        # Phase 2: vertical movement.
        if plan["vertical_segments"]:
            direction = plan["vertical_direction"]

            self._check_landing_request()
            self._move_vertical(
                plan["vertical_segments"],
                direction
            )

            self._simulate_movement(
                self.x,
                self.y,
                plan["actual_z"]
            )

        self._log(
            f"Estimated position: "
            f"x={self.x:.2f}, y={self.y:.2f}, z={self.z:.2f}"
        )

    def _hover_at_building(self):
        """Hold position at a building, while remaining interruptible."""

        deadline = time.monotonic() + self.building_hover_seconds

        while True:
            self._check_landing_request()

            remaining = deadline - time.monotonic()

            if remaining <= 0:
                return

            interrupted = self._landing_requested.wait(
                min(remaining, self.update_interval)
            )

            if interrupted:
                self._check_landing_request()
    

    def execute_route(self, route):
        if self.state != FlightState.FLYING:
            raise RuntimeError("Take off before executing a route.")

        if not self.dry_run:
            raise RuntimeError(
                "Autonomous physical routes are disabled. "
                "The current system has no verified localization "
                "or obstacle avoidance."
            )

        try:
            # Validate every waypoint before executing any movement.
            self.validate_route(route)

            for index, waypoint in enumerate(route):
                self._check_landing_request()

                self._log(
                    f"Waypoint {index + 1}/{len(route)}"
                )

                if (
                    index == len(route) - 1
                    and self.waypoint_callback is not None
                ):
                    self.waypoint_callback({
                        "status": "Returning Home"
                    })

                self.move_to_waypoint(waypoint)
                self._check_landing_request()

                if self.waypoint_callback is not None:
                    try:
                        self.waypoint_callback(waypoint)
                    except Exception as error:
                        self._log(
                            f"Inspection report failed: {error}"
                        )
                if waypoint.get("role") == "building":
                    self._log(
                        f"Hovering at building for "
                        f"{self.building_hover_seconds:.1f} seconds."
                    )
                    self._hover_at_building()

            self._log("Simulated route completed.")

            return {
                "completed": True,
                "cancelled": False,
            }

        except FlightCancelled:
            self._log(
                "Route interrupted. Performing requested landing."
            )

            # The active worker performs exactly one landing.
            self.land()

            return {
                "completed": False,
                "cancelled": True,
                "message": "Route interrupted and landing completed.",
            }

        except Exception:
            self._log(
                "Route failed. Attempting emergency landing."
            )

            self.emergency_land()
            raise

   
    def get_status(self):
        return {
            "state": self.state.value,
            "dry_run": self.dry_run,
            "estimated_position": {
                "x": self.x,
                "y": self.y,
                "z": self.z,
            },
            "estimated_yaw": self.estimated_yaw,
            "commands_sent": len(self.command_log),
        }

    def request_land(self):
        """
        Request landing from another thread.

        The active route detects the request and performs landing.
        This method never sends a flight command itself.
        """

        if self.state != FlightState.FLYING:
            return False

        self._landing_requested.set()
        self._log("Landing request received.")
        return True

    def _check_landing_request(self):
        if self._landing_requested.is_set():
            raise FlightCancelled("Landing requested during route execution.")
