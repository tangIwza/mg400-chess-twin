"""Read the planner's nominal fixture for the independent Three.js mesh audit."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from robot_geometry import HEIGHT, Layout, RACK_COUNT

layout = Layout()
locations = [f+r for f in "abcdefgh" for r in "12345678"] + [f"pocket:{i}" for i in range(RACK_COUNT)]
print(json.dumps({"sites": [{"id": key, "xyz": layout.site(key)} for key in locations],
                  "heights": HEIGHT, "layout": layout.snapshot(), "park": layout.park}))
