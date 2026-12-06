"""A replaceable board observation source. Real cameras publish frames atomically."""
import json
import math
import time
from pathlib import Path


class VisionError(RuntimeError):
    pass


class SimulatedCamera:
    name = "simulated"

    def observe(self, pieces):
        return {"timestamp": time.time(), "pieces": [
            {"location": p["location"], "color": p["color"], "type": p["type"],
             "x": p["position"][0], "y": p["position"][1], "confidence": 1.}
            for p in pieces if p["location"] != "tool"]}


class FrameFileCamera:
    name = "external"

    def __init__(self, path):
        self.path = Path(path)

    def observe(self, pieces):
        try:
            frame = json.loads(self.path.read_text(encoding="utf-8"))
            age = time.time() - float(frame["timestamp"])
            if not -0.2 <= age <= 1.5 or not isinstance(frame["pieces"], list):
                raise ValueError("stale frame")
            return frame
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise VisionError(f"Camera frame unavailable: {exc}") from exc


def match(frame, expected, nominal):
    hits = [p for p in frame["pieces"] if p.get("location") == expected["location"]]
    if len(hits) != 1:
        raise VisionError(f"Expected one piece at {expected['location']}")
    hit = hits[0]
    if hit.get("color") != expected["color"] or hit.get("type") != expected["type"]:
        raise VisionError(f"Camera piece differs at {expected['location']}")
    try:
        x, y, confidence = float(hit["x"]), float(hit["y"]), float(hit["confidence"])
    except (KeyError, TypeError, ValueError) as exc:
        raise VisionError("Camera missing XY or confidence") from exc
    if not 0.85 <= confidence <= 1 or not math.dist((x, y), nominal[:2]) <= 1.0:
        raise VisionError(f"Low confidence or off-center piece at {expected['location']}")
    return x, y, nominal[2]


def compare_position(frame, expected, layout):
    located = {p["location"]:p for p in expected if p["location"] != "tool"}
    if len(frame["pieces"]) != len(located):
        raise VisionError("Camera count differs from board and capture rack")
    for location, piece in located.items():
        match(frame, piece, layout.site(location))
