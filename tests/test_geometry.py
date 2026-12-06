import itertools
import math
import unittest

from robot_geometry import HEIGHT, Layout, forward, interpolate, validate_line, validate_pose


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.layout = Layout()

    def test_all_transfers_fit_joint_and_radial_limits(self):
        layout = self.layout
        layout.check_fixture()
        sites = [layout.square(f+r) for r in "12345678" for f in "abcdefgh"]
        sites.extend(layout.site(f"pocket:{i}") for i in range(30))
        self.assertEqual(len(set(sites)), 94)
        for left, right in itertools.combinations(sites, 2):
            validate_line(layout.high(left), layout.high(right))
        for site in sites:
            for h in HEIGHT.values():
                pose = layout.flange(site, h)
                self.assertLess(math.dist(forward(validate_pose(pose)), pose), 1e-7)
        self.assertAlmostEqual(layout.traverse - layout.nozzle - max(HEIGHT.values())
                               - (layout.a1[2] + max(HEIGHT.values())), 12.)

    def test_cell_centers_and_clock_stroke(self):
        self.assertEqual(self.layout.square("h8"), (101.5, 413., -153.))
        dark = self.layout.clock("black")
        self.assertEqual(self.layout.flange(dark, -2), (218., 150., -77., 0.))
        with self.assertRaises(ValueError):
            validate_pose((105, 420, -17, 0))  # 30 mm pitch at the same first rank
        for f, r in (("a","1"), ("h","8")):
            with self.assertRaises(ValueError):
                self.layout.square(r+f)

    def test_teach_measured_grid_and_reject_mirrored_or_tilted_board(self):
        taught = {k: self.layout.square(k) for k in ("a1", "a8", "h1", "h8")}
        taught.update(flangeToCupMm=48, clearanceMm=12, buttonTravelMm=2)
        self.assertEqual(Layout.from_teaching(taught).park, self.layout.park)
        for invalid in (dict(taught, h8=(101.5,413,-148)), dict(taught, a8=(-101.5,7,-153))):
            with self.assertRaises(ValueError):
                Layout.from_teaching(invalid)
