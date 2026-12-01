
"""
AgriFlight Java API client.

Python owns drone control.
Java owns the farm model and dashboard.
This module sends telemetry and inspection results to Java.
"""

import json
import urllib.error
import urllib.request


API = "http://127.0.0.1:8080/api"
TIMEOUT = 5


def call(method, path, data=None):
    url = API + path

    headers = {
        "Content-Type": "application/json",
    }

    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            response_body = response.read()

            if not response_body:
                return {}

            return json.loads(response_body.decode("utf-8"))

    except urllib.error.HTTPError as error:
        message = error.read().decode("utf-8", errors="replace")
        print(f"Java API HTTP error ({error.code}): {message}")
        return None

    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        json.JSONDecodeError,
    ) as error:
        print(f"Java API connection error: {error}")
        return None


def get_farm():
    return call("GET", "/farm")


def get_drone():
    return call("GET", "/drone")

def report_physical_telemetry(telemetry):
    if not isinstance(telemetry, dict):
        raise ValueError("Physical telemetry must be a dictionary.")

    if not telemetry:
        raise ValueError("Physical telemetry must not be empty.")

    # Exclude internal Python metadata.
    payload = {
        key: value
        for key, value in telemetry.items()
        if not key.startswith("_")
    }

    if not payload:
        raise ValueError("No sensor readings to report.")

    return call(
        "POST",
        "/drone/physical-telemetry",
        payload,
    )


def get_physical_telemetry():
    return call("GET", "/drone/physical-telemetry")


def report_position(x, y, z=0.0):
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
    return call(
        "POST",
        "/drone/status",
        {
            "status": status,
        },
    )


def reset_inspections():
    return call("POST", "/drone/inspections/reset")


def report_inspection(report):
    if not isinstance(report, dict):
        raise ValueError("Inspection report must be a dictionary.")

    if not isinstance(report.get("buildingName"), str):
        raise ValueError("Inspection report needs a buildingName.")

    if not isinstance(report.get("contents"), list):
        raise ValueError("Inspection report needs a contents list.")

    return call(
        "POST",
        "/drone/inspection",
        report,
    )


def get_inspections():
    return call("GET", "/drone/inspections")
