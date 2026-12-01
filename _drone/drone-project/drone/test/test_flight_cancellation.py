
import threading
import time
import unittest

from drone.flight_controller import (
    FlightController,
    FlightState,
)


class FlightCancellationTests(unittest.TestCase):

    def setUp(self):
        self.drone = FlightController(
            connection=None,
            dry_run=True,
            start_x=150,
            start_y=470,
            simulation_speed=10,
            update_interval=0.05,
        )

    def test_landing_request_interrupts_active_route(self):
        self.drone.takeoff()

        route_finished = threading.Event()
        result = {}

        def execute():
            result["value"] = self.drone.execute_route([
                {"x": 400, "y": 470, "z": 0},
            ])
            route_finished.set()

        worker = threading.Thread(target=execute)
        worker.start()

        deadline = time.monotonic() + 2

        while (
            self.drone.x == 150
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)

        self.assertTrue(self.drone.request_land())

        worker.join(timeout=3)

        self.assertTrue(route_finished.is_set())
        self.assertFalse(worker.is_alive())
        self.assertTrue(result["value"]["cancelled"])
        self.assertEqual(self.drone.state, FlightState.GROUNDED)

        self.assertEqual(
            self.drone.command_log.count("land"),
            1,
        )

    def test_landing_request_when_grounded_is_rejected(self):
        self.assertFalse(self.drone.request_land())

    def test_completed_route_does_not_report_cancellation(self):
        self.drone.simulation_speed = 10000
        self.drone.takeoff()

        result = self.drone.execute_route([
            {"x": 200, "y": 470, "z": 0},
        ])

        self.assertTrue(result["completed"])
        self.assertFalse(result["cancelled"])
        self.assertEqual(self.drone.state, FlightState.FLYING)


if __name__ == "__main__":
    unittest.main(verbosity=2)
