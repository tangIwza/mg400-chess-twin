"""User 0 / Tool 0 coordinates in millimetres, joint and heading angles in degrees."""
from dataclasses import dataclass
import math

PITCH = 29.0
HEIGHT = {"p": 22., "n": 28., "b": 30., "r": 26., "q": 35., "k": 38.}
JOINT_LIMITS = ((-160, 160), (-25, 85), (-25, 105), (-360, 360))
NOMINAL_A1 = (-101.5, 210., -153.)
RACK_COUNT = 30


def forward(joints):
    yaw, shoulder, elbow = map(math.radians, joints[:3])
    radius = 109.5 + 175 * (math.sin(shoulder) + math.cos(elbow))
    z = -53 + 175 * (math.cos(shoulder) - math.sin(elbow))
    return (radius * math.cos(yaw), radius * math.sin(yaw), z, joints[0] + joints[3])


def inverse(pose):
    x, y, z, r = pose
    horizontal, vertical = math.hypot(x, y) - 109.5, z + 53
    reach = math.hypot(horizontal, vertical)
    if not 0 < reach <= 350:
        raise ValueError("Outside MG400 linkage reach")
    half = math.degrees(math.acos(reach / 350))
    direction = math.degrees(math.atan2(vertical, horizontal))
    yaw = math.degrees(math.atan2(y, x))
    return (yaw, 90 - direction - half, half - direction, r - yaw)


def validate_pose(pose):
    if len(pose) != 4 or not all(math.isfinite(v) for v in pose):
        raise ValueError("Expected finite X/Y/Z/R")
    radius = math.hypot(*pose[:2])
    # Envelope for this chess fixture and the calibrated pick/traverse heights.
    if not 209.99 <= radius <= 428 or not -98 <= pose[2] <= 0:
        raise ValueError(f"Pose outside chess work envelope: {pose}")
    joints = inverse(pose)
    if not all(lo <= value <= hi for value, (lo, hi) in zip(joints, JOINT_LIMITS)):
        raise ValueError(f"MG400 joint limit at {pose}")
    return joints


def interpolate(start, end, t):
    return tuple(a + (b - a) * t for a, b in zip(start, end))


def validate_line(start, end):
    subdivisions = max(1, math.ceil(math.dist(start[:3], end[:3]) / 2))
    for i in range(subdivisions + 1):
        validate_pose(interpolate(start, end, i / subdivisions))


@dataclass(frozen=True)
class Layout:
    a1: tuple = NOMINAL_A1
    angle: float = 0.0
    nozzle: float = 48.0
    clearance: float = 12.0
    button_travel: float = 2.0

    @classmethod
    def from_teaching(cls, data):
        """Teach the four square centers on the board plane using the suction TCP."""
        a, h, t, opposite = [tuple(float(v) for v in data[name]) for name in ("a1", "h1", "a8", "h8")]
        if not all(len(p) == 3 and all(math.isfinite(v) for v in p) for p in (a, h, t, opposite)):
            raise ValueError("Teach four finite XYZ surface coordinates in User 0")
        angle = math.atan2(h[1] - a[1], h[0] - a[0])
        layout = cls(a, angle, float(data["flangeToCupMm"]), float(data["clearanceMm"]),
                     float(data["buttonTravelMm"]))
        if not (1 <= layout.nozzle <= 120 and 10 <= layout.clearance <= 30 and 0 < layout.button_travel <= 5):
            raise ValueError("Check cup length, clearance and clock travel")
        for name, measured in (("h1", h), ("a8", t), ("h8", opposite)):
            if math.dist(layout.square(name), measured) > 1.0:
                raise ValueError(f"{name} differs from the level 29 mm grid by more than 1 mm")
        return layout

    def transform(self, x, y, z):
        dx, dy = x - NOMINAL_A1[0], y - NOMINAL_A1[1]
        c, s = math.cos(self.angle), math.sin(self.angle)
        return (self.a1[0] + c*dx - s*dy, self.a1[1] + s*dx + c*dy, self.a1[2] + z - NOMINAL_A1[2])

    def square(self, name):
        if len(name) != 2 or name[0] not in "abcdefgh" or name[1] not in "12345678":
            raise ValueError(f"Unknown square {name}")
        return self.transform((ord(name[0]) - ord("a") - 3.5)*PITCH,
                              210 + (int(name[1])-1)*PITCH, -153)

    def site(self, location):
        if location.startswith("pocket:"):
            index = int(location.split(":")[1])
            if not 0 <= index < RACK_COUNT:
                raise ValueError("No free capture pocket")
            return self.transform(140 + 26*(index % 5), 210 + 26*(index // 5), -153)
        return self.square(location)

    def clock(self, side):
        return self.transform({"white":174, "black":218}[side], 150, -123)

    def flange(self, point, above=0.0):
        return (point[0], point[1], point[2] + above + self.nozzle, math.degrees(self.angle))

    @property
    def traverse(self):
        return self.a1[2] + 2*max(HEIGHT.values()) + self.clearance + self.nozzle

    def high(self, point):
        return (*point[:2], self.traverse, math.degrees(self.angle))

    @property
    def park(self):
        return self.high(self.transform(180, 240, -153))

    def snapshot(self):
        return {"a1": self.a1, "angleDeg": math.degrees(self.angle), "pitchMm": PITCH,
                "flangeToCupMm": self.nozzle, "traverseZ": self.traverse,
                "clockWhite": self.clock("white"), "clockBlack": self.clock("black"),
                "buttonTravelMm": self.button_travel}

    def check_fixture(self):
        sites = [self.square(f+r) for f in "abcdefgh" for r in "12345678"]
        sites += [self.site(f"pocket:{i}") for i in range(RACK_COUNT)]
        for p in sites:
            validate_line(self.flange(p, min(HEIGHT.values())), self.high(p))
            validate_line(self.park, self.high(p))
        for side in ("white", "black"):
            p = self.clock(side)
            validate_line(self.park, self.high(p))
            validate_line(self.high(p), self.flange(p, -self.button_travel))
