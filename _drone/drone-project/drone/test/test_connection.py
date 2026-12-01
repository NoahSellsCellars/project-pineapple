import socket
import unittest
from unittest.mock import patch

from drone.connection import DroneConnection


class FakeSocket:

    def __init__(self):
        self.packets = []
        self.responses_on_send = []
        self.timeout = None
        self.closed = False
        self.sent_commands = []

    def bind(self, address):
        self.bound_address = address

    def settimeout(self, timeout):
        self.timeout = timeout

    def setblocking(self, enabled):
        self.blocking = enabled

    def sendto(self, data, address):
        self.sent_commands.append((data, address))
        self.packets.extend(self.responses_on_send)

    def recvfrom(self, size):
        if self.packets:
            return self.packets.pop(0)

        if self.blocking is False:
            raise BlockingIOError()

        raise socket.timeout()

    def close(self):
        self.closed = True


class DroneConnectionTests(unittest.TestCase):

    def setUp(self):
        self.fake_socket = FakeSocket()

        self.socket_patcher = patch(
            "drone.connection.socket.socket",
            return_value=self.fake_socket
        )

        self.socket_patcher.start()
        self.addCleanup(self.socket_patcher.stop)

        self.drone = DroneConnection(timeout=0.1)

    def test_accepts_valid_tello_response(self):
        self.fake_socket.responses_on_send = [
            (b"ok", ("192.168.10.1", 8889))
        ]

        response = self.drone.send_command("command")

        self.assertEqual(response, "ok")

    def test_ignores_unexpected_sender(self):
        self.fake_socket.responses_on_send = [
            (b"fake response", ("192.168.1.10", 8889)),
            (b"ok", ("192.168.10.1", 8889))
        ]

        response = self.drone.send_command("command")

        self.assertEqual(response, "ok")

    def test_ignores_wrong_port(self):
        self.fake_socket.responses_on_send = [
            (b"fake response", ("192.168.10.1", 9999)),
            (b"ok", ("192.168.10.1", 8889))
        ]

        response = self.drone.send_command("command")

        self.assertEqual(response, "ok")

    def test_timeout_returns_none(self):
        response = self.drone.send_command("battery?")

        self.assertIsNone(response)

    def test_discards_stale_packets(self):
        self.fake_socket.packets = [
            (b"old response", ("192.168.10.1", 8889))
        ]

        self.fake_socket.responses_on_send = [
            (b"ok", ("192.168.10.1", 8889))
        ]

        response = self.drone.send_command("command")

        self.assertEqual(response, "ok")

    def test_closed_connection_rejects_commands(self):
        self.drone.close()

        response = self.drone.send_command("battery?")

        self.assertIsNone(response)

    def test_close_is_safe_when_called_twice(self):
        self.drone.close()
        self.drone.close()

        self.assertTrue(self.drone.closed)
        self.assertTrue(self.fake_socket.closed)
        self.assertFalse(self.drone.connected)

    def test_connect_sets_connected_after_ok(self):
        self.fake_socket.responses_on_send = [
            (b"ok", ("192.168.10.1", 8889))
        ]

        result = self.drone.connect()

        self.assertTrue(result)
        self.assertTrue(self.drone.connected)

    def test_connect_fails_without_ok(self):
        self.fake_socket.responses_on_send = [
            (b"error", ("192.168.10.1", 8889))
        ]

        result = self.drone.connect()

        self.assertFalse(result)
        self.assertFalse(self.drone.connected)


if __name__ == "__main__":
    unittest.main()