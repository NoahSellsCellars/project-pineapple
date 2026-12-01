
"""
Validates allowed Tello SDK commands and sends them
through the connection layer.
"""


class DroneCommands:

    INFO_COMMANDS = [
        "battery?",
        "speed?",
        "time?"
    ]

    MOVEMENT_COMMANDS = [
        "up",
        "down",
        "left",
        "right",
        "forward",
        "back"
    ]

    ROTATION_COMMANDS = [
        "cw",
        "ccw"
    ]

    OTHER_COMMANDS = [
        "takeoff",
        "land"
    ]

    def __init__(self, connection):
        self.connection = connection

    def is_valid_command(self, command):

        if not isinstance(command, str):
            return False

        parts = command.lower().strip().split()

        if not parts:
            return False

        name = parts[0]

        if name in self.INFO_COMMANDS:
            return len(parts) == 1

        if name in self.OTHER_COMMANDS:
            return len(parts) == 1

        if name in self.MOVEMENT_COMMANDS:
            if len(parts) != 2 or not parts[1].isdigit():
                return False

            distance = int(parts[1])
            return 20 <= distance <= 500

        if name in self.ROTATION_COMMANDS:
            if len(parts) != 2 or not parts[1].isdigit():
                return False

            degrees = int(parts[1])
            return 1 <= degrees <= 360

        return False

    def execute(self, command):

        command = command.lower().strip()

        if not self.is_valid_command(command):
            print("Invalid command:", command)
            return None

        if not self.connection.connected:
            print("Cannot execute command: drone is not connected.")
            return None

        return self.connection.send_command(command)
