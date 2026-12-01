"""
Responsible for:
    - Creating the UDP socket
    - Connecting to the Tello
    - Initializing SDK mode
    - Sending commands
    - Receiving responses
    - Closing the connection safely
"""

import socket
import threading
import time


class DroneConnection:

    TELLO_IP = "192.168.10.1"
    TELLO_PORT = 8889
    LOCAL_PORT = 8889

    def __init__(self, timeout=5):

        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or timeout <= 0
        ):
            raise ValueError("timeout must be a positive number.")

        self.timeout = float(timeout)

        self.sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM
        )

        self.sock.bind(("", self.LOCAL_PORT))
        self.sock.settimeout(self.timeout)

        self.address = (self.TELLO_IP, self.TELLO_PORT)

        self.connected = False
        self.closed = False

        # Prevent overlapping command/response exchanges.
        self.command_lock = threading.Lock()

    def connect(self):
        """Initialize Tello SDK mode exactly once."""

        if self.closed:
            print("Connection is already closed.")
            return False

        if self.connected:
            print("Drone is already connected.")
            return True

        print("Sending SDK initialization command...")

        response = self.send_command("command")

        print("SDK init response:", repr(response))

        if response == "ok":
            self.connected = True
            print("Drone SDK initialized successfully!")
            return True

        print("Failed to initialize drone SDK.")
        return False

    def _discard_pending_responses(self):
        """Discard responses already waiting before a new command."""

        try:
            self.sock.setblocking(False)

            while True:
                try:
                    self.sock.recvfrom(1024)
                except BlockingIOError:
                    break

        finally:
            if not self.closed:
                self.sock.settimeout(self.timeout)

    def send_command(self, command):
        """Send one command and wait for its Tello response."""

        with self.command_lock:

            if self.closed:
                print("Cannot send command: socket is closed.")
                return None

            try:
                # Remove packets left over from earlier exchanges.
                self._discard_pending_responses()

                self.sock.sendto(
                    command.encode("utf-8"),
                    self.address
                )

                deadline = time.monotonic() + self.timeout

                while True:

                    remaining = deadline - time.monotonic()

                    if remaining <= 0:
                        print(
                            f"Timeout waiting for command response: {command}"
                        )
                        return None

                    self.sock.settimeout(remaining)

                    response, address = self.sock.recvfrom(1024)

                    # Ignore unexpected senders without ending the wait.
                    if address != self.address:
                        print(
                            "Ignoring response from unexpected address:",
                            address
                        )
                        continue

                    decoded = response.decode(
                        "utf-8",
                        errors="replace"
                    ).strip()

                    print("Decoded response:", repr(decoded))

                    return decoded

            except socket.timeout:
                print(
                    f"Timeout waiting for command response: {command}"
                )
                return None

            except OSError as error:
                if not self.closed:
                    print("Socket error:", error)
                return None

            finally:
                if not self.closed:
                    try:
                        self.sock.settimeout(self.timeout)
                    except OSError:
                        pass

    def close(self):
        """Close the socket safely."""

        with self.command_lock:

            if not self.closed:
                self.closed = True
                self.connected = False
                self.sock.close()

                print("UDP connection closed.")