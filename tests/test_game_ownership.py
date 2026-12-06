from email.message import Message
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from game_ownership import StationInUse, own_station
from server import local_command


ROOT = Path(__file__).resolve().parents[1]


class OwnershipTests(unittest.TestCase):
    def test_state_and_controller_are_exclusive_until_owner_exits(self):
        with TemporaryDirectory() as directory:
            state = Path(directory) / "game.json"
            other = Path(directory) / "second.json"
            script = (
                "from game_ownership import own_station\n"
                "import sys\n"
                "with own_station(sys.argv[1], '127.0.0.1'):\n"
                "    print('ready', flush=True)\n"
                "    sys.stdin.readline()\n"
            )
            with subprocess.Popen([sys.executable, "-c", script, str(state)], cwd=ROOT,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as owner:
                try:
                    self.assertEqual(owner.stdout.readline().strip(), "ready")
                    with self.assertRaises(StationInUse), own_station(other, "127.0.0.1"):
                        self.fail("Controller was acquired by a second process")
                    duplicate = subprocess.run([sys.executable, "server.py", "--state-file", str(state),
                                                "--port", "0"], capture_output=True, text=True, cwd=ROOT, timeout=8)
                    self.assertEqual(duplicate.returncode, 2)
                    self.assertIn("Another process owns", duplicate.stderr)
                    with own_station(other, "192.0.2.10"):
                        pass
                finally:
                    owner.terminate()
                    owner.wait(5)
            with own_station(state, "127.0.0.1"):
                pass

    def test_loopback_host_and_origin_allowlist(self):
        cases = [
            ("127.0.0.1:8020", None, True),
            ("localhost:8020", "http://localhost:8020", True),
            ("127.0.0.1:8020", "http://localhost:5173", True),
            ("localhost:5173", "http://localhost:5173", True),
            ("localhost:8020", "http://example.test", False),
            ("example.test:8020", "http://example.test:8020", False),
            ("example.test:8020", None, False),
            ("localhost:8020", "null", False),
            ("localhost:8020", "http://localhost:9001", False),
            ("localhost:9001", None, False),
        ]
        for host, origin, accepted in cases:
            with self.subTest(host=host, origin=origin):
                headers = Message()
                headers["Host"] = host
                if origin:
                    headers["Origin"] = origin
                self.assertEqual(local_command(headers, 8020), accepted)
        headers = Message()
        headers["Host"] = "localhost:8020"
        headers["Host"] = "example.test"
        self.assertFalse(local_command(headers, 8020))
