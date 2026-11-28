"""Represent observed Relate properties in JSON without changing their rule inputs."""

from dataclasses import fields, is_dataclass
from datetime import date, time
import hashlib
import json
import math

from relate import Duration, Point, Temporal, Vector


def json_value(value):
    if value is None or type(value) in (str, int, bool):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        kind, data = "float", str(value)
    elif isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    elif isinstance(value, dict):
        return {key: json_value(item) for key, item in value.items()}
    elif is_dataclass(value):
        return {f.name: json_value(getattr(value, f.name)) for f in fields(value)}
    elif isinstance(value, (date, time)):
        kind, data = type(value).__name__, value.isoformat()
    elif isinstance(value, Temporal):
        kind, data = value.kind, value.text
    elif isinstance(value, Duration):
        kind = "duration"
        data = {key: getattr(value, key) for key in ("months", "days", "seconds", "nanoseconds")}
    elif isinstance(value, Point):
        kind, data = "point", {key: getattr(value, key) for key in ("srid", "x", "y", "z")}
    elif isinstance(value, Vector):
        kind, data = "vector", {"coordinate_type": value.coordinate_type, "values": value.values}
    elif isinstance(value, bytes):
        kind, data = "bytes", value.hex()
    else:
        raise TypeError(f"Unsupported graph value: {type(value).__name__}")
    return {"$relate": kind, "value": json_value(data)}


def canonical(value: object) -> str:
    return json.dumps(json_value(value), sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def display(value: object) -> str:
    return value if isinstance(value, str) else canonical(value)
