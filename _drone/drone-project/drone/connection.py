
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


class DroneConnection:

    TELLO_IP = "192.168.10.1"
    TELLO_PORT = 8889
    LOCAL_PORT = 8889

    def __init__(self, timeout=5):
        self.sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM
        )

        self.sock.bind(("", self.LOCAL_PORT))
        self.sock.settimeout(timeout)

        self.address = (self.TELLO_IP, self.TELLO_PORT)

        self.connected = False
        self.closed = False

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

    def send_command(self, command):
        """Send a UDP command and receive its response."""

        if self.closed:
            print("Cannot send command: socket is closed.")
            return None

        try:
            self.sock.sendto(
                command.encode("utf-8"),
                self.address
            )

            response, address = self.sock.recvfrom(1024)

            print("Received packet from:", address)
            print("Raw packet bytes:", response)
            print("Packet hex:", response.hex())

            if address[0] != self.TELLO_IP:
                print("Ignoring response from unexpected IP.")
                return None

            if address[1] != self.TELLO_PORT:
                print("Ignoring response from unexpected port.")
                return None

            decoded = response.decode(
                "utf-8",
                 errors="replace"
            ).strip()

            print("Decoded response:", repr(decoded))

            return decoded

        except socket.timeout:
            print(f"Timeout waiting for command response: {command}")
            return None

        except OSError as error:
            print(f"Socket error: {error}")
            return None

    def close(self):
        """Close the UDP socket safely."""

        if not self.closed:
            self.sock.close()
            self.connected = False
            self.closed = True
            print("UDP connection closed.")
