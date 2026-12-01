
"""
AgriFlight flight coordinator.

Coordinates dashboard commands and background flight execution.

Responsibilities:
    - Accept validated application commands.
    - Prevent overlapping flight operations.
    - Execute operations on a dedicated worker thread.
    - Give landing requests priority over active routes.
    - Track active commands and flight status.

This module does not directly communicate with the Tello.
"""

import queue
import threading
import time


class FlightCoordinator:

    VALID_COMMANDS = {
        "scan",
        "visit",
        "return_home",
        "land",
    }

    def __init__(self, execute_command, request_land=None):
        """
        Args:
            execute_command:
                Callable receiving a command dictionary.
                Performs the actual operation using FlightController.

            request_land:
                Optional callable that requests cancellation and landing
                from the active FlightController route.
        """

        if not callable(execute_command):
            raise TypeError("execute_command must be callable.")

        if request_land is not None and not callable(request_land):
            raise TypeError("request_land must be callable.")

        self.execute_command = execute_command
        self.request_land_callback = request_land

        self._queue = queue.Queue(maxsize=1)
        self._lock = threading.RLock()

        self._worker = None
        self._running = False
        self._accepting_commands = False

        self._active_command = None
        self._pending_command = None
        self._landing_requested = False

        self._flight_state = "GROUNDED"
        self._last_error = None
        self._last_result = None
        self._last_command_at = None

    def start(self):
        """Start the background command worker."""

        with self._lock:
            if self._running:
                return

            self._running = True
            self._accepting_commands = True
            self._landing_requested = False

            self._worker = threading.Thread(
                target=self._worker_loop,
                name="AgriFlightWorker",
                daemon=True,
            )

            self._worker.start()

        print("AgriFlight flight coordinator started.")

    def handle_command(self, command):
        """Accept a command from the HTTP server."""

        if not isinstance(command, dict):
            raise ValueError("Command must be a dictionary.")

        action = command.get("action")

        if action not in self.VALID_COMMANDS:
            raise ValueError("Unsupported flight command.")

        if action == "visit":
            target_id = command.get("target_id")

            if not isinstance(target_id, str) or not target_id.strip():
                raise ValueError("Visit requires a valid target ID.")

        with self._lock:
            if not self._running or not self._accepting_commands:
                raise ValueError("Flight coordinator is not running.")

            # Priority landing: interrupt the active route instead of
            # queueing a competing landing operation.
            if action == "land" and self._active_command is not None:
                if self._landing_requested:
                    raise ValueError("A landing request is already active.")

                if self.request_land_callback is None:
                    raise ValueError(
                        "Cannot interrupt the active operation: "
                        "no landing callback is configured."
                    )

                accepted = self.request_land_callback()

                if not accepted:
                    raise ValueError(
                        "The controller did not accept the landing request."
                    )

                self._landing_requested = True
                self._last_command_at = time.time()
                self._last_error = None

                return {
                    "accepted": True,
                    "command": "land",
                    "priority": True,
                    "message": "Landing requested. Active route is being interrupted.",
                }

            # All other commands, including idle landing, require an
            # available worker.
            if (
                self._active_command is not None
                or self._pending_command is not None
            ):
                raise ValueError(
                    "Another flight operation is already active. "
                    "Wait for it to finish before submitting another command."
                )

            accepted_command = dict(command)

            self._pending_command = accepted_command
            self._last_command_at = time.time()
            self._last_error = None
            self._landing_requested = False

            try:
                self._queue.put_nowait(accepted_command)
            except queue.Full:
                self._pending_command = None
                raise ValueError("Flight command queue is full.")

        return {
            "accepted": True,
            "command": action,
            "message": f"{action} command accepted.",
        }

    def _worker_loop(self):
        """Execute accepted commands sequentially."""

        while True:
            command = self._queue.get()

            if command is None:
                self._queue.task_done()
                break

            with self._lock:
                self._pending_command = None
                self._active_command = command
                self._flight_state = "EXECUTING"

            try:
                result = self.execute_command(command)

                with self._lock:
                    self._last_result = result
                    self._last_error = None

                    if isinstance(result, dict):
                        reported_state = result.get("flight_state")

                        if isinstance(reported_state, str):
                            self._flight_state = reported_state.upper()

            except Exception as error:
                with self._lock:
                    self._last_error = str(error)
                    self._flight_state = "ERROR"

                print("Flight operation failed:", error)

            finally:
                with self._lock:
                    self._active_command = None
                    self._landing_requested = False

                    if self._flight_state == "EXECUTING":
                        self._flight_state = "GROUNDED"

                self._queue.task_done()

    def update_flight_state(self, state):
        """Update the flight state reported by the controller."""

        if not isinstance(state, str) or not state.strip():
            raise ValueError("Flight state must be a non-empty string.")

        with self._lock:
            self._flight_state = state.strip().upper()

    def get_status(self):
        """Return a thread-safe status snapshot."""

        with self._lock:
            return {
                "running": self._running,
                "accepting_commands": self._accepting_commands,
                "flight_state": self._flight_state,
                "busy": (
                    self._active_command is not None
                    or self._pending_command is not None
                ),
                "active_command": (
                    self._active_command.get("action")
                    if self._active_command
                    else None
                ),
                "pending_command": (
                    self._pending_command.get("action")
                    if self._pending_command
                    else None
                ),
                "landing_requested": self._landing_requested,
                "last_error": self._last_error,
                "last_result": self._last_result,
                "last_command_at": self._last_command_at,
            }

    def stop(self, timeout=5):
        """
        Stop accepting commands and shut down the worker.

        If a route is active, request landing before shutting down.
        """

        with self._lock:
            if not self._running:
                return

            self._accepting_commands = False

            if self._active_command is not None:
                if self.request_land_callback is None:
                    self._accepting_commands = True
                    raise RuntimeError(
                        "Cannot safely stop while a flight operation "
                        "is active without a landing callback."
                    )

                if not self._landing_requested:
                    accepted = self.request_land_callback()

                    if not accepted:
                        self._accepting_commands = True
                        raise RuntimeError(
                            "Controller did not accept shutdown landing request."
                        )

                    self._landing_requested = True

            if self._pending_command is not None:
                try:
                    self._queue.get_nowait()
                    self._queue.task_done()
                except queue.Empty:
                    pass

                self._pending_command = None

            self._queue.put(None)
            worker = self._worker

        if worker is not None and worker.is_alive():
            worker.join(timeout=timeout)

        with self._lock:
            if worker is not None and worker.is_alive():
                print(
                    "WARNING: Flight worker is still running. "
                    "Do not assume the aircraft is grounded."
                )
                return

            self._running = False
            self._worker = None
            self._landing_requested = False

        print("AgriFlight flight coordinator stopped.")
