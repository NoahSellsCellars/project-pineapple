
import threading
import time
import unittest

from drone.flight_coordinator import FlightCoordinator


class FlightCoordinatorTests(unittest.TestCase):

    def setUp(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.executed = []
        self.land_requests = []

        def execute(command):
            self.executed.append(command)
            self.started.set()

            if command["action"] == "scan":
                self.release.wait(timeout=3)

            return {
                "success": True,
                "flight_state": "GROUNDED",
            }

        def request_land():
            self.land_requests.append(True)
            return True

        self.coordinator = FlightCoordinator(
            execute,
            request_land=request_land,
        )
        self.coordinator.start()

    def tearDown(self):
        self.release.set()

        deadline = time.monotonic() + 3

        while time.monotonic() < deadline:
            if not self.coordinator.get_status()["busy"]:
                break
            time.sleep(0.01)

        self.coordinator.stop(timeout=4)

    def wait_until_idle(self, timeout=2):
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            if not self.coordinator.get_status()["busy"]:
                return True
            time.sleep(0.01)

        return False

    def test_accepts_scan_command(self):
        result = self.coordinator.handle_command({
            "action": "scan"
        })

        self.assertTrue(result["accepted"])
        self.assertEqual(result["command"], "scan")

    def test_worker_executes_accepted_command(self):
        self.coordinator.handle_command({
            "action": "scan"
        })

        self.assertTrue(self.started.wait(timeout=2))
        self.assertEqual(self.executed[0]["action"], "scan")

    def test_rejects_overlapping_commands(self):
        self.coordinator.handle_command({
            "action": "scan"
        })

        self.assertTrue(self.started.wait(timeout=2))

        with self.assertRaises(ValueError):
            self.coordinator.handle_command({
                "action": "visit",
                "target_id": "cow-123",
            })

    def test_visit_requires_target_id(self):
        with self.assertRaises(ValueError):
            self.coordinator.handle_command({
                "action": "visit"
            })

    def test_rejects_unknown_command(self):
        with self.assertRaises(ValueError):
            self.coordinator.handle_command({
                "action": "dance"
            })

    def test_status_reports_active_operation(self):
        self.coordinator.handle_command({
            "action": "scan"
        })

        self.assertTrue(self.started.wait(timeout=2))

        status = self.coordinator.get_status()

        self.assertTrue(status["busy"])
        self.assertEqual(status["active_command"], "scan")

    def test_reports_execution_result(self):
        self.coordinator.handle_command({
            "action": "visit",
            "target_id": "cow-123",
        })

        deadline = time.monotonic() + 2

        while time.monotonic() < deadline:
            status = self.coordinator.get_status()

            if status["last_result"] is not None:
                break

            time.sleep(0.01)

        self.assertEqual(
            self.coordinator.get_status()["last_result"],
            {
                "success": True,
                "flight_state": "GROUNDED",
            },
        )

    def test_rejects_commands_after_shutdown(self):
        self.release.set()
        self.coordinator.stop(timeout=3)

        with self.assertRaises(ValueError):
            self.coordinator.handle_command({
                "action": "scan"
            })

    def test_land_interrupts_active_operation(self):
        self.coordinator.handle_command({
            "action": "scan"
        })

        self.assertTrue(self.started.wait(timeout=2))

        result = self.coordinator.handle_command({
            "action": "land"
        })

        self.assertTrue(result["accepted"])
        self.assertTrue(result["priority"])
        self.assertEqual(len(self.land_requests), 1)

        status = self.coordinator.get_status()

        self.assertTrue(status["busy"])
        self.assertEqual(status["active_command"], "scan")
        self.assertTrue(status["landing_requested"])

        # Landing must not be queued as a second operation.
        self.assertEqual(len(self.executed), 1)

        self.release.set()
        self.assertTrue(self.wait_until_idle())

        self.assertEqual(len(self.executed), 1)

    def test_rejects_duplicate_landing_request(self):
        self.coordinator.handle_command({
            "action": "scan"
        })

        self.assertTrue(self.started.wait(timeout=2))

        first = self.coordinator.handle_command({
            "action": "land"
        })

        self.assertTrue(first["accepted"])

        with self.assertRaises(ValueError):
            self.coordinator.handle_command({
                "action": "land"
            })

        self.assertEqual(len(self.land_requests), 1)

    def test_idle_landing_uses_worker(self):
        result = self.coordinator.handle_command({
            "action": "land"
        })

        self.assertTrue(result["accepted"])

        deadline = time.monotonic() + 2

        while time.monotonic() < deadline:
            if self.executed:
                break
            time.sleep(0.01)

        self.assertEqual(len(self.executed), 1)
        self.assertEqual(self.executed[0]["action"], "land")
        self.assertEqual(len(self.land_requests), 0)

    def test_shutdown_requests_landing_for_active_operation(self):
        self.coordinator.handle_command({
            "action": "scan"
        })

        self.assertTrue(self.started.wait(timeout=2))

        # Simulate the controller completing its landing request.
        original_callback = self.coordinator.request_land_callback

        def landing_callback():
            accepted = original_callback()
            self.release.set()
            return accepted

        self.coordinator.request_land_callback = landing_callback

        self.coordinator.stop(timeout=3)

        self.assertEqual(len(self.land_requests), 1)
        self.assertFalse(self.coordinator.get_status()["running"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
