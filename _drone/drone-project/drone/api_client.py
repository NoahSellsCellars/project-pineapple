
"""
AgriFlight Java API client.

Python is the sole authority for drone movement and flight state.

This module:
    - Retrieves farm data from Java.
    - Retrieves dashboard/home information.
    - Reports Python-controlled drone position.
    - Reports flight status.

It does NOT start or control Java flight simulations.
"""

import json
import math
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


API = "http://127.0.0.1:8080/api"
REQUEST_TIMEOUT = 5


def call(method, path, body=None):
    """
    Send one HTTP request to the Java farm API.

    Returns:
        Parsed JSON response, or None if the request fails.
    """

    data = None

    if body is not None:
        data = json.dumps(body).encode("utf-8")

    request = Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )

    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            result = response.read()

            if not result:
                return {}

            return json.loads(result.decode("utf-8"))

    except HTTPError as error:
        details = error.read().decode("utf-8", errors="replace")
        print(f"Java API error ({error.code}): {details}")

    except URLError as error:
        print("Could not connect to AgriFlight Java API:", error)

    except TimeoutError:
        print("AgriFlight Java API request timed out.")

    except json.JSONDecodeError as error:
        print("Invalid JSON received from Java API:", error)

    except OSError as error:
        print("Java API communication error:", error)

    return None


def get_farm():
    """Retrieve the latest farm hierarchy from Java."""
    return call("GET", "/farm")


def get_drone():
    """Retrieve the current dashboard drone information."""
    return call("GET", "/drone")


def report_position(x, y, z=0.0):
    """
    Report the Python-controlled drone position to Java.

    Coordinates are farm-map coordinates.
    Altitude is expressed in centimeters.
    """

    coordinates = (x, y, z)

    try:
        coordinates = tuple(float(value) for value in coordinates)
    except (TypeError, ValueError):
        raise ValueError("Drone position must contain numeric coordinates.")

    if not all(math.isfinite(value) for value in coordinates):
        raise ValueError("Drone position must contain finite coordinates.")

    x, y, z = coordinates

    return call(
        "PUT",
        "/drone/position",
        {
            "x": x,
            "y": y,
            "z": z,
        },
    )


def report_status(status):
    """Report the current Python flight status to Java."""

    if not isinstance(status, str) or not status.strip():
        raise ValueError("Flight status must be a non-empty string.")

    return call(
        "POST",
        "/drone/status",
        {
            "status": status.strip(),
        },
    )
