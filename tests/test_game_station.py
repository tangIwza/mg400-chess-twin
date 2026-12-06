"""End-to-end chess HTTP commands, actual transfer planner and clock contact."""
import json
import threading
import time
import unittest
from urllib.request import Request, urlopen
from unittest.mock import patch

import chess

from game import Game
from robot import Station
from server import make_server


class OpeningReply:
    def choose(self, board):
        return board.parse_uci("e7e5")


class RealStationGameTests(unittest.TestCase):
    def test_fools_mate_over_http_stops_on_queen_release(self):
        station = Station(speed=4000)
        def black_reply(board):
            return board.parse_uci("e7e5" if board.fullmove_number == 1 else "d8h4")
        with patch.object(OpeningReply, "choose", side_effect=black_reply), \
                patch.object(station, "press_black", wraps=station.press_black) as presses:
            game = Game(station, OpeningReply())
            server = make_server(("127.0.0.1", 0), game)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}/api/"
            def post(action, payload):
                request = Request(url + action, json.dumps(payload).encode(), {"Content-Type": "application/json"})
                with urlopen(request, timeout=5) as response:
                    return json.load(response)
            def wait(phase):
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with urlopen(url + "state", timeout=4) as response:
                        state = json.load(response)
                    if state["phase"] == phase:
                        return state
                    time.sleep(.02)
                self.fail(f"Expected {phase}, got {state}")
            try:
                post("start", {})
                for src, dst, next_phase in [("f2", "f3", "human_turn"), ("g2", "g4", "finished")]:
                    post("move", {"from": src, "to": dst})
                    wait("human_press")
                    post("clock", {})
                    state = wait(next_phase)
                self.assertEqual([m["san"] for m in state["history"]], ["f3", "e5", "g4", "Qh4#"])
                self.assertEqual(state["result"], {"winner": "black", "reason": "checkmate"})
                self.assertIsNone(state["clocks"]["active"])
                self.assertTrue(chess.Board(state["fen"]).is_checkmate())
                self.assertEqual(presses.call_count, 1)
                pieces = {p["location"]: p for p in state["station"]["pieces"]}
                self.assertEqual((pieces["h4"]["color"], pieces["h4"]["type"]), ("black", "q"))
            finally:
                server.shutdown()
                server.server_close()
                game.close()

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
