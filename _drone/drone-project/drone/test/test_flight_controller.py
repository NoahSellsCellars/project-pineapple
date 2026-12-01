
import unittest
import time

from drone.flight_controller import (
    FlightController,
    FlightState,
)


class FakeConnection:
    def __init__(self):
        self.connected = True
        self.commands = []

    def send_command(self, command):
        self.commands.append(command)
        return "ok"

class FakeTelemetry:
    def __init__(self, data):
        self.data = data

    def receive_telemetry(self):
        return self.data


class FlightControllerTests(unittest.TestCase):

    def setUp(self):
        self.connection = FakeConnection()

        self.drone = FlightController(
            connection=self.connection,
            dry_run=True,
            cm_per_pixel=0.5,
            start_x=400,
            start_y=300,
            start_z=0,
        )

    def make_physical_test_drone(self, telemetry_data):
        telemetry = FakeTelemetry(telemetry_data)

        return FlightController(
            connection=self.connection,
            telemetry=telemetry,
            dry_run=False,
            allow_physical_test=False,
        )

    def valid_telemetry(self):
        return {
            "bat": 80,
            "h": 20,
            "yaw": 45,
            "_received_at": time.monotonic(),
            "_source": "192.168.10.1",
        }

    def test_initial_state_is_grounded(self):
        self.assertEqual(self.drone.state, FlightState.GROUNDED)

    def test_valid_waypoint(self):
        x, y, z = self.drone._validate_waypoint(
            {"x": 450, "y": 350, "z": 25}
        )

        self.assertEqual(x, 450)
        self.assertEqual(y, 350)
        self.assertEqual(z, 25)

    def test_waypoint_defaults_to_zero_altitude(self):
        x, y, z = self.drone._validate_waypoint(
            {"x": 450, "y": 350}
        )

        self.assertEqual((x, y, z), (450, 350, 0.0))

    def test_invalid_waypoint_rejected(self):
        with self.assertRaises(ValueError):
            self.drone._validate_waypoint(
                {"x": 450, "y": 300, "z": 151}
            )

    def test_negative_altitude_rejected(self):
        with self.assertRaises(ValueError):
            self.drone._validate_waypoint(
                {"x": 450, "y": 300, "z": -1}
            )

    def test_non_numeric_waypoint_rejected(self):
        with self.assertRaises(ValueError):
            self.drone._validate_waypoint(
                {"x": "invalid", "y": 300, "z": 0}
            )

    def test_duplicate_waypoint_is_safe(self):
        plan = self.drone._plan_waypoint(
            400,
            300,
            {"x": 400, "y": 300, "z": 0},
            0,
        )

        self.assertEqual(plan["segments"], [])
        self.assertIsNone(plan["target_yaw"])
        self.assertEqual(plan["actual_x"], 400)
        self.assertEqual(plan["actual_y"], 300)
        self.assertEqual(plan["actual_z"], 0)

    def test_movement_segmentation(self):
        total, segments = self.drone._movement_segments(250)

        self.assertEqual(total, 250)
        self.assertEqual(sum(segments), 250)
        self.assertTrue(
            all(20 <= segment <= 100 for segment in segments)
        )

    def test_movement_below_minimum_rejected(self):
        with self.assertRaises(ValueError):
            self.drone._movement_segments(10)

    def test_movement_above_maximum_rejected(self):
        with self.assertRaises(ValueError):
            self.drone._movement_segments(600)

    def test_invalid_route_rejected_before_commands(self):
        route = [
            {"x": 450, "y": 300, "z": 0},
            {"x": 450, "y": 300, "z": 151},
        ]

        with self.assertRaises(ValueError):
            self.drone.validate_route(route)

        self.assertEqual(self.drone.command_log, [])
        self.assertEqual(self.drone.state, FlightState.GROUNDED)

    def test_takeoff_changes_dry_run_state(self):
        self.drone.takeoff()

        self.assertEqual(self.drone.state, FlightState.FLYING)
        self.assertIn("takeoff", self.drone.command_log)

    def test_landing_changes_dry_run_state(self):
        self.drone.takeoff()
        result = self.drone.land()

        self.assertTrue(result)
        self.assertEqual(self.drone.state, FlightState.GROUNDED)
        self.assertEqual(self.drone.command_log[-1], "land")

    def test_emergency_landing_in_dry_run(self):
        self.drone.takeoff()

        result = self.drone.emergency_land()

        self.assertTrue(result)
        self.assertEqual(self.drone.state, FlightState.GROUNDED)
        self.assertEqual(self.drone.command_log[-1], "land")

    def test_valid_route_executes_in_dry_run(self):
        route = [
            {"x": 450, "y": 300, "z": 0},
            {"x": 450, "y": 350, "z": 0},
            {"x": 400, "y": 350, "z": 0},
        ]

        self.drone.validate_route(route)
        self.drone.takeoff()
        self.drone.execute_route(route)
        self.drone.land()

        self.assertEqual(self.drone.state, FlightState.GROUNDED)
        self.assertAlmostEqual(self.drone.x, 400, delta=1)
        self.assertAlmostEqual(self.drone.y, 350, delta=1)
        self.assertAlmostEqual(self.drone.z, 0, delta=1)

    def test_3d_waypoint_updates_altitude(self):
        route = [
            {"x": 450, "y": 300, "z": 50},
        ]

        self.drone.takeoff()
        self.drone.execute_route(route)

        self.assertAlmostEqual(self.drone.x, 450, delta=1)
        self.assertAlmostEqual(self.drone.y, 300, delta=1)
        self.assertAlmostEqual(self.drone.z, 50, delta=1)

    def test_vertical_only_ascent(self):
        self.drone.takeoff()

        self.drone.execute_route([
            {"x": 400, "y": 300, "z": 50}
        ])

        self.assertEqual(
            self.drone.command_log,
            ["takeoff", "up 50"],
        )
        self.assertAlmostEqual(self.drone.x, 400)
        self.assertAlmostEqual(self.drone.y, 300)
        self.assertAlmostEqual(self.drone.z, 50)

    def test_vertical_only_descent(self):
        drone = FlightController(
            connection=self.connection,
            dry_run=True,
            start_x=400,
            start_y=300,
            start_z=50,
        )

        drone.takeoff()

        drone.execute_route([
            {"x": 400, "y": 300, "z": 0}
        ])

        self.assertEqual(
            drone.command_log,
            ["takeoff", "down 50"],
        )
        self.assertAlmostEqual(drone.x, 400)
        self.assertAlmostEqual(drone.y, 300)
        self.assertAlmostEqual(drone.z, 0)

    def test_vertical_movement_does_not_rotate(self):
        self.drone.takeoff()

        self.drone.execute_route([
            {"x": 400, "y": 300, "z": 50}
        ])

        movement_commands = self.drone.command_log[1:]

        self.assertFalse(
            any(
                command.startswith(("cw ", "ccw "))
                for command in movement_commands
            )
        )

    def test_combined_horizontal_and_vertical_movement(self):
        self.drone.takeoff()

        self.drone.execute_route([
            {"x": 450, "y": 300, "z": 50}
        ])

        self.assertEqual(
            self.drone.command_log,
            ["takeoff", "forward 50", "up 50"],
        )

        self.assertAlmostEqual(self.drone.x, 450)
        self.assertAlmostEqual(self.drone.y, 300)
        self.assertAlmostEqual(self.drone.z, 50)

    def test_horizontal_distance_below_minimum_rejected_even_with_valid_altitude(self):
        route = [
            {"x": 415, "y": 300, "z": 50}
        ]

        with self.assertRaises(ValueError):
            self.drone.validate_route(route)

    def test_vertical_distance_below_minimum_rejected_even_with_valid_horizontal_distance(self):
        route = [
            {"x": 450, "y": 300, "z": 15}
        ]

        with self.assertRaises(ValueError):
            self.drone.validate_route(route)

    def test_physical_flight_locked_by_default(self):
        physical_drone = FlightController(
            connection=self.connection,
            dry_run=False,
        )

        with self.assertRaises(RuntimeError):
            physical_drone.takeoff()

        self.assertEqual(
            physical_drone.state,
            FlightState.GROUNDED,
        )

        self.assertEqual(self.connection.commands, [])

    def test_physical_route_execution_is_blocked(self):
        physical_drone = FlightController(
            connection=self.connection,
            dry_run=False,
        )

        physical_drone.state = FlightState.FLYING

        with self.assertRaises(RuntimeError):
            physical_drone.execute_route([
                {"x": 450, "y": 300, "z": 0}
            ])

        self.assertEqual(self.connection.commands, [])

    def test_invalid_scale_rejected(self):
        with self.assertRaises(ValueError):
            FlightController(
                connection=self.connection,
                cm_per_pixel=0,
            )

    def test_building_waypoint_hovers(self):
        self.drone.building_hover_seconds = 0.05

        self.drone.takeoff()

        start = time.monotonic()

        self.drone.execute_route([
            {
                "x": 450,
                "y": 300,
                "z": 0,
                "role": "building",
            }
        ])

        elapsed = time.monotonic() - start

        self.assertGreaterEqual(elapsed, 0.05)
        self.assertEqual(self.drone.state, FlightState.FLYING)

    def test_landing_request_interrupts_building_hover(self):
        self.drone.building_hover_seconds = 5.0

        def request_landing(waypoint):
            if waypoint.get("role") == "building":
                self.drone.request_land()

        self.drone.waypoint_callback = request_landing
        self.drone.takeoff()

        start = time.monotonic()

        result = self.drone.execute_route([
            {
                "x": 450,
                "y": 300,
                "z": 0,
                "role": "building",
            }
        ])

        elapsed = time.monotonic() - start

        self.assertTrue(result["cancelled"])
        self.assertLess(elapsed, 2.0)
        self.assertEqual(self.drone.state, FlightState.GROUNDED)

    def test_valid_physical_telemetry_passes_safety_check(self):
        drone = self.make_physical_test_drone(
            self.valid_telemetry()
        )

        data = drone._check_safety()

        self.assertEqual(data["bat"], 80)
        self.assertEqual(drone.estimated_yaw, 45)

    def test_nan_battery_rejected(self):
        data = self.valid_telemetry()
        data["bat"] = float("nan")

        drone = self.make_physical_test_drone(data)

        with self.assertRaises(RuntimeError):
            drone._check_safety()

    def test_infinite_altitude_rejected(self):
        data = self.valid_telemetry()
        data["h"] = float("inf")

        drone = self.make_physical_test_drone(data)

        with self.assertRaises(RuntimeError):
            drone._check_safety()

    def test_nan_yaw_rejected(self):
        data = self.valid_telemetry()
        data["yaw"] = float("nan")

        drone = self.make_physical_test_drone(data)

        with self.assertRaises(RuntimeError):
            drone._check_safety()

    def test_string_battery_rejected(self):
        data = self.valid_telemetry()
        data["bat"] = "80"

        drone = self.make_physical_test_drone(data)

        with self.assertRaises(RuntimeError):
            drone._check_safety()

    def test_invalid_telemetry_source_rejected(self):
        data = self.valid_telemetry()
        data["_source"] = "127.0.0.1"

        drone = self.make_physical_test_drone(data)

        with self.assertRaises(RuntimeError):
            drone._check_safety()

    def test_battery_below_minimum_rejected(self):
        data = self.valid_telemetry()
        data["bat"] = 10

        drone = self.make_physical_test_drone(data)

        with self.assertRaises(RuntimeError):
            drone._check_safety()

    def test_altitude_above_limit_rejected(self):
        data = self.valid_telemetry()
        data["h"] = 200

        drone = self.make_physical_test_drone(data)

        with self.assertRaises(RuntimeError):
            drone._check_safety()


if __name__ == "__main__":
    unittest.main(verbosity=2)
