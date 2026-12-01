
"""
AgriFlight Python command server.

Accepts dashboard commands from Java over local HTTP.

Python owns flight execution. This server only validates requests
and passes accepted commands to the flight coordinator.

Endpoints:
    GET  /status
    POST /commands
"""

import json
import threading

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


HOST = "127.0.0.1"
PORT = 8081

MAX_REQUEST_SIZE = 16_384

ALLOWED_COMMANDS = {
    "scan",
    "visit",
    "return_home",
    "land",
}


class CommandServer:

    def __init__(
        self,
        command_handler,
        status_provider,
        host=HOST,
        port=PORT,
    ):
        """
        Args:
            command_handler:
                Callable receiving a validated command dictionary.

            status_provider:
                Callable returning the current flight status dictionary.
        """

        if not callable(command_handler):
            raise TypeError("command_handler must be callable.")

        if not callable(status_provider):
            raise TypeError("status_provider must be callable.")

        self.command_handler = command_handler
        self.status_provider = status_provider

        self.host = host
        self.port = port

        self.server = None
        self.thread = None
        self.started = False

        self._lock = threading.Lock()

    def start(self):
        """Start the HTTP server in a background thread."""

        with self._lock:
            if self.started:
                return

            owner = self

            class RequestHandler(BaseHTTPRequestHandler):

                def log_message(self, format_string, *args):
                    # Keep routine HTTP requests out of the console.
                    return

                def send_json(self, status_code, payload):
                    body = json.dumps(payload).encode("utf-8")

                    self.send_response(status_code)
                    self.send_header(
                        "Content-Type",
                        "application/json",
                    )
                    self.send_header(
                        "Content-Length",
                        str(len(body)),
                    )
                    self.send_header(
                        "Cache-Control",
                        "no-store",
                    )
                    self.end_headers()
                    self.wfile.write(body)

                def do_GET(self):
                    if self.path != "/status":
                        self.send_json(
                            404,
                            {"error": "Endpoint not found."},
                        )
                        return

                    try:
                        status = owner.status_provider()

                        if not isinstance(status, dict):
                            raise ValueError(
                                "Status provider must return a dictionary."
                            )

                        self.send_json(200, status)

                    except Exception as error:
                        self.send_json(
                            500,
                            {
                                "error": "Could not retrieve flight status.",
                                "details": str(error),
                            },
                        )

                def do_POST(self):
                    if self.path != "/commands":
                        self.send_json(
                            404,
                            {"error": "Endpoint not found."},
                        )
                        return

                    try:
                        content_length = int(
                            self.headers.get("Content-Length", "0")
                        )
                    except ValueError:
                        self.send_json(
                            400,
                            {"error": "Invalid Content-Length."},
                        )
                        return

                    if content_length <= 0:
                        self.send_json(
                            400,
                            {"error": "Request body is required."},
                        )
                        return

                    if content_length > MAX_REQUEST_SIZE:
                        self.send_json(
                            413,
                            {"error": "Request body is too large."},
                        )
                        return

                    try:
                        raw_body = self.rfile.read(content_length)
                        command = json.loads(raw_body.decode("utf-8"))

                    except (UnicodeDecodeError, json.JSONDecodeError):
                        self.send_json(
                            400,
                            {"error": "Invalid JSON request body."},
                        )
                        return

                    if not isinstance(command, dict):
                        self.send_json(
                            400,
                            {"error": "Command must be a JSON object."},
                        )
                        return

                    action = command.get("action")

                    if not isinstance(action, str):
                        self.send_json(
                            400,
                            {"error": "Command action is required."},
                        )
                        return

                    action = action.strip().lower()

                    if action not in ALLOWED_COMMANDS:
                        self.send_json(
                            400,
                            {"error": "Unsupported command."},
                        )
                        return

                    if action == "visit":
                        target_id = command.get("target_id")

                        if (
                            not isinstance(target_id, str)
                            or not target_id.strip()
                        ):
                            self.send_json(
                                400,
                                {
                                    "error": (
                                        "Visit command requires target_id."
                                    )
                                },
                            )
                            return

                        command["target_id"] = target_id.strip()

                    command["action"] = action

                    try:
                        result = owner.command_handler(command)

                        if not isinstance(result, dict):
                            raise ValueError(
                                "Command handler must return a dictionary."
                            )

                        self.send_json(202, result)

                    except ValueError as error:
                        self.send_json(
                            400,
                            {"error": str(error)},
                        )

                    except Exception as error:
                        self.send_json(
                            500,
                            {
                                "error": "Command handler failed.",
                                "details": str(error),
                            },
                        )

            self.server = ThreadingHTTPServer(
                (self.host, self.port),
                RequestHandler,
            )

            self.server.daemon_threads = True

            self.thread = threading.Thread(
                target=self.server.serve_forever,
                name="AgriFlightCommandServer",
                daemon=True,
            )

            self.thread.start()
            self.started = True

        print(
            f"AgriFlight Python command server running "
            f"at http://{self.host}:{self.port}"
        )

    def stop(self):
        """Stop the HTTP server safely."""

        with self._lock:
            if not self.started:
                return

            server = self.server
            thread = self.thread

            self.started = False
            self.server = None
            self.thread = None

        if server is not None:
            server.shutdown()
            server.server_close()

        if thread is not None and thread.is_alive():
            thread.join(timeout=3)

        print("AgriFlight Python command server stopped.")
