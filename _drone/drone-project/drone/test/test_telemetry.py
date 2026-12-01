
import socket
import unittest
from unittest.mock import MagicMock, patch

from drone.telemetry import DroneTelemetry


class DroneTelemetryTests(unittest.TestCase):

    def setUp(self):
        self.telemetry = DroneTelemetry.__new__(DroneTelemetry)
        self.telemetry.closed = False
        self.telemetry.sock = MagicMock()
        self.telemetry.sock.gettimeout.return_value = 1

    def test_accepts_valid_tello_telemetry(self):
        packet = (
            b"pitch:0;roll:0;yaw:90;"
            b"vgx:0;vgy:0;vgz:0;h:50;bat:54;"
        )

        self.telemetry.sock.recvfrom.return_value = (
            packet,
            ("192.168.10.1", 8890)
        )

        result = self.telemetry.receive_telemetry()

        self.assertIsNotNone(result)
        self.assertEqual(result["yaw"], 90)
        self.assertEqual(result["h"], 50)
        self.assertEqual(result["bat"], 54)
        self.assertEqual(result["_source"], "192.168.10.1")
        self.assertIn("_received_at", result)

    def test_ignores_unexpected_sender(self):
        packet = b"pitch:0;roll:0;yaw:90;bat:54;"

        self.telemetry.sock.recvfrom.return_value = (
            packet,
            ("192.168.10.99", 8890)
        )

        result = self.telemetry.receive_telemetry()

        self.assertIsNone(result)
        self.telemetry.sock.recvfrom.assert_called_once()

    def test_receives_valid_packet_after_rejected_packet(self):
        packet = b"pitch:0;roll:0;yaw:90;bat:54;"

        self.telemetry.sock.recvfrom.side_effect = [
            (packet, ("192.168.10.99", 8890)),
            (packet, ("192.168.10.1", 8890)),
        ]

        first = self.telemetry.receive_telemetry()
        second = self.telemetry.receive_telemetry()

        self.assertIsNone(first)
        self.assertIsNotNone(second)
        self.assertEqual(second["_source"], "192.168.10.1")

    def test_returns_none_on_timeout(self):
        self.telemetry.sock.recvfrom.side_effect = socket.timeout

        result = self.telemetry.receive_telemetry()

        self.assertIsNone(result)

    def test_returns_none_for_malformed_packet(self):
        self.telemetry.sock.recvfrom.return_value = (
            b"this is not valid telemetry",
            ("192.168.10.1", 8890)
        )

        result = self.telemetry.receive_telemetry()

        self.assertIsNone(result)

    def test_closed_listener_returns_none(self):
        self.telemetry.closed = True

        result = self.telemetry.receive_telemetry()

        self.assertIsNone(result)
        self.telemetry.sock.recvfrom.assert_not_called()

    def test_parse_telemetry_converts_numeric_values(self):
        result = DroneTelemetry.parse_telemetry(
            "pitch:0;roll:-2;yaw:90;bat:54;baro:133.9"
        )

        self.assertEqual(result["pitch"], 0)
        self.assertEqual(result["roll"], -2)
        self.assertEqual(result["yaw"], 90)
        self.assertEqual(result["bat"], 54)
        self.assertAlmostEqual(result["baro"], 133.9)


if __name__ == "__main__":
    unittest.main()
