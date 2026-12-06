"""End-to-end chess HTTP commands, actual transfer planner and clock contact."""
import json
import threading
import time
import unittest
from urllib.request import Request, urlopen

import chess

from game import Game
from robot import Station
from server import make_server


class OpeningReply:
    def choose(self, board):
        return board.parse_uci("e7e5")


class RealStationGameTests(unittest.TestCase):
    def test_full_round_from_clicks_to_both_clock_contacts(self):
        station = Station(speed=3200)
        game = Game(station, OpeningReply())
        server = make_server(("127.0.0.1", 0), game)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/api/"
        def api(action, data=None):
            request = Request(url + action)
            if data is not None:
                request = Request(url + action, json.dumps(data).encode(), {"Content-Type": "application/json"})
            with urlopen(request, timeout=4) as response:
                return json.load(response)
        observations = []
        def until(phase):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                state = api("state")
                observations.append(state)
                if state["phase"] == phase:
                    return state
                time.sleep(.012)
            self.fail(f"Did not reach {phase}: {state}")
        try:
            api("start", {})
            api("move", {"from": "e2", "to": "e4"})
            white_placed = until("human_press")
            self.assertEqual(white_placed["clocks"]["active"], "white")
            self.assertEqual(white_placed["history"], [{"san": "e4", "uci": "e2e4"}])
            api("clock", {})
            state = until("human_turn")
            self.assertEqual(state["clocks"]["active"], "white")
            self.assertEqual(state["station"]["pressed"], "black")
            self.assertEqual([x["san"] for x in state["history"]], ["e4", "e5"])
            pieces = {p["location"]: p for p in state["station"]["pieces"]}
            self.assertEqual(pieces["e4"]["color"], "white")
            self.assertEqual(pieces["e5"]["color"], "black")
            self.assertTrue(any(s["station"]["vacuum"] for s in observations))
            self.assertTrue(any(s["phase"] == "robot_press" and s["clocks"]["active"] == "black"
                                for s in observations))
        finally:
            server.shutdown()
            server.server_close()
            game.close()
