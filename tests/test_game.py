import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import chess

from chess_engine import EngineError
from game import Conflict, Game
from server import make_server


class StationDouble:
    def __init__(self):
        self.moves = []
        self.mode = "simulation"
        self.place = threading.Event()
        self.contact = threading.Event()
        self.press_started = threading.Event()
        self.move_started = threading.Event()
        self.armed, self.white_edge = False, None
        self.cancelled = False
        self.fault = False

    def snapshot(self):
        return {"mode": self.mode}

    def reset(self, board=None):
        self.cancelled = False

    def close(self):
        pass

    def cancel_pending(self):
        self.cancelled = True
        self.contact.set()
        self.place.set()

    def arm_white_clock(self):
        self.armed = True
        self.white_edge = None

    def human_press(self):
        self.armed = False

    def white_button(self):
        edge, self.white_edge = self.white_edge, None
        return edge

    def run_move(self, before, move, on_placed):
        self.moves.append((before.fen(), move.uci()))
        self.move_started.set()
        if self.fault:
            raise RuntimeError("การตรวจตำแหน่งหมากจากกล้องไม่ตรง")
        if not self.place.wait(3):
            raise RuntimeError("Timed out waiting to place")
        if not self.cancelled:
            on_placed()

    def press_black(self, on_press):
        self.press_started.set()
        if not self.contact.wait(3):
            raise RuntimeError("Timed out waiting for clock")
        if not self.cancelled:
            on_press()


class EngineDouble:
    def __init__(self):
        self.calls, self.fail = 0, False
        self.event = threading.Event()
        self.event.set()

    def choose(self, board):
        self.calls += 1
        if self.fail:
            raise EngineError("Stockfish offline")
        self.event.wait(3)
        if chess.Move.from_uci("e7e5") in board.legal_moves:
            return chess.Move.from_uci("e7e5")
        return next(iter(board.legal_moves))


class GameTests(unittest.TestCase):
    def setUp(self):
        self.clock = 200.
        self.station, self.engine = StationDouble(), EngineDouble()
        self.game = Game(self.station, self.engine, now=lambda: self.clock, monitor=False)
        self.addCleanup(self.game.close)

    def start(self, fen=None):
        self.game.dispatch("start", {})
        if fen:
            self.game.board = chess.Board(fen)
            self.game._refresh_claim()

    def until(self, phase):
        until = time.monotonic() + 4
        while time.monotonic() < until:
            state = self.game.snapshot()
            if state["phase"] == phase:
                return state
            time.sleep(.01)
        self.fail(f"Expected {phase}, got {state}")

    def play(self, move="e2e4"):
        data = {"from": move[:2], "to": move[2:4]}
        if len(move) == 5:
            data["promotion"] = move[4]
        return self.game.dispatch("move", data)

    def test_full_game_cycle_and_clock_contact(self):
        self.assertIsNone(self.game.snapshot()["clocks"]["active"])
        self.start()
        self.clock += 2
        self.play()
        with self.assertRaises(Conflict):
            self.game.dispatch("clock", {})
        self.station.place.set()
        state = self.until("human_press")
        self.assertTrue(self.station.armed)
        self.assertEqual(state["turn"], "black")
        self.assertEqual(state["clocks"]["active"], "white")
        self.assertEqual(self.engine.calls, 0)
        self.clock += 3
        self.game.dispatch("clock", {})
        with self.assertRaises(Conflict):
            self.game.dispatch("clock", {})
        self.assertTrue(self.station.press_started.wait(3))
        self.clock += 6
        self.assertEqual(self.game.snapshot()["clocks"]["active"], "black")
        self.station.contact.set()
        state = self.until("human_turn")
        self.assertEqual(state["clocks"], {"whiteMs": 595000, "blackMs": 594000, "active": "white"})
        self.assertEqual([h["san"] for h in state["history"]], ["e4", "e5"])
        self.assertEqual(len(self.station.moves), 2)

    def test_illegal_and_duplicate_require_no_motion(self):
        self.start()
        old = self.game.snapshot()
        with self.assertRaises(ValueError):
            self.play("e2e5")
        self.play()
        with self.assertRaises(Conflict):
            self.game.dispatch("move", {"from": "d2", "to": "d4", "revision": old["revision"]})
        self.assertTrue(self.station.move_started.wait(2))
        self.assertEqual(len(self.station.moves), 1)

    def test_mate_on_placement_never_needs_clock_press(self):
        self.start("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
        self.play("g6g7")
        self.clock += 599.99
        self.station.place.set()
        state = self.until("finished")
        self.assertEqual(state["result"], {"winner": "white", "reason": "checkmate"})
        self.assertIsNone(state["clocks"]["active"])
        self.assertEqual(self.engine.calls, 0)

    def test_flag_before_placement_and_before_robot_button(self):
        self.start()
        self.play()
        self.station.place.set()
        self.until("human_press")
        self.game.dispatch("clock", {})
        self.assertTrue(self.station.press_started.wait(3))
        self.clock += 601
        state = self.game.snapshot()
        self.assertEqual(state["result"], {"winner": "white", "reason": "timeout"})
        self.station.contact.set()
        self.assertIsNone(self.game.snapshot()["clocks"]["active"])

    def test_flag_precedes_mating_move_if_released_too_late(self):
        self.start("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
        self.play("g6g7")
        self.clock += 601
        self.station.place.set()
        state = self.until("finished")
        self.assertEqual(state["result"]["reason"], "timeout_no_mating_sequence")
        self.assertFalse(state["history"])

    def test_late_engine_response_does_not_dispatch_robot(self):
        self.start()
        self.station.place.set()
        self.play()
        self.until("human_press")
        self.engine.event.clear()
        self.game.dispatch("clock", {})
        self.clock += 601
        self.until("finished")
        self.engine.event.set()
        time.sleep(.1)
        self.assertEqual(len(self.station.moves), 1)

    def test_retry_engine_and_vision_failures_without_double_placement(self):
        self.start()
        self.station.fault = True
        self.play()
        self.until("paused")
        self.station.fault = False
        self.game.dispatch("retry", {})
        self.station.place.set()
        self.play()
        self.until("human_press")
        self.engine.fail = True
        self.game.dispatch("clock", {})
        state = self.until("paused")
        self.assertEqual(len(state["history"]), 1)
        self.assertIsNone(state["clocks"]["active"])
        self.engine.fail = False
        self.game.dispatch("retry", {})
        self.station.contact.set()
        self.assertEqual(len(self.until("human_turn")["history"]), 2)

    def test_draw_claim_is_explicit_and_intended_move_is_bound(self):
        self.start("7k/8/5K2/8/8/8/R7/8 w - - 99 51")
        with self.assertRaises(ValueError):
            self.game.dispatch("claim", {})
        state = self.game.dispatch("claim", {"uci": "a2a3"})
        self.assertEqual(state["result"]["reason"], "fifty_moves")
        self.assertEqual(self.station.moves, [])

    def test_legal_moves_handle_pins_castling_en_passant_and_promotion(self):
        positions = [
            ("4r1k1/8/8/8/8/8/4R3/4K3 w - - 0 1", "e2a2", False),
            ("k4r2/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1", False),
            ("4k3/8/8/r4pPK/8/8/8/8 w - f6 0 2", "g5f6", False),
            ("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1", True),
            ("4k3/8/8/5pP1/8/8/8/4K3 w - f6 0 2", "g5f6", True),
            ("7k/P7/8/8/8/8/8/7K w - - 0 1", "a7a8n", True),
        ]
        self.start()
        for fen, uci, allowed in positions:
            with self.subTest(fen=fen):
                self.game.board = chess.Board(fen)
                self.assertEqual(uci in self.game.snapshot()["legalMoves"], allowed)
        self.station.place.set()
        self.play("a7a8n")
        self.assertEqual(self.until("finished")["history"][0]["san"], "a8=N")

    def test_unknown_solver_result_pauses_for_review(self):
        self.start()
        self.game.analyzer = lambda fen, color: None
        self.clock += 601
        self.assertEqual(self.game.snapshot()["phase"], "paused")
        self.assertIsNone(self.game.snapshot()["result"])
        self.game.analyzer = lambda fen, color: True
        self.assertEqual(self.game.dispatch("retry", {})["result"]["reason"], "timeout")

    def test_persistence_replays_history_and_does_not_repeat_motion(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "game.json"
            self.game.path = path
            self.start()
            self.station.place.set()
            self.play()
            self.until("human_press")
            station = StationDouble()
            restored = Game(station, self.engine, path, monitor=False)
            try:
                state = restored.snapshot()
                self.assertEqual(state["phase"], "human_press")
                self.assertEqual(state["history"][0]["uci"], "e2e4")
                self.assertEqual(station.moves, [])
            finally:
                restored.close()
            self.game.path = None

    def test_hardware_button_only_accepts_physical_edge(self):
        self.game.is_sim = False
        self.start()
        self.station.place.set()
        self.play()
        self.until("human_press")
        with self.assertRaises(Conflict):
            self.game.dispatch("clock", {})
        monitor = threading.Thread(target=self.game._watch, daemon=True)
        monitor.start()
        self.station.white_edge = self.clock
        self.assertTrue(self.station.press_started.wait(3))
        self.assertEqual(self.game.snapshot()["clocks"]["active"], "black")

    def test_late_poll_uses_physical_white_press_timestamp_before_flag(self):
        self.game.is_sim = False
        self.start()
        self.station.place.set()
        self.play()
        self.until("human_press")
        self.station.white_edge = self.clock + 599.99
        self.clock += 600.04
        state = self.game.snapshot()
        self.assertIsNone(state["result"])
        self.assertEqual(state["clocks"], {"active": "black", "whiteMs": 10, "blackMs": 599950})

    def test_pending_placement_received_before_flag_beats_a_late_poll(self):
        self.start("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
        self.play("g6g7")
        self.assertTrue(self.station.move_started.wait(2))
        with self.game.lock:
            self.clock += 599.99
            self.station.place.set()
            deadline = time.monotonic() + 2
            while self.game.placement is None and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertIsNotNone(self.game.placement)
            self.clock += .1
            state = self.game.snapshot()
        self.assertEqual(state["result"]["reason"], "checkmate")

    def test_real_http_and_two_clients(self):
        server = make_server(("127.0.0.1", 0), self.game)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/api/"
        def post(action, body):
            request = Request(url + action, json.dumps(body).encode(), {"Content-Type": "application/json"})
            with urlopen(request) as response:
                return json.load(response)
        try:
            foreign = Request(url + "start", b"{}", {"Content-Type": "application/json",
                              "Host": "example.test", "Origin": "http://example.test"})
            with self.assertRaises(HTTPError) as denied:
                urlopen(foreign)
            self.assertEqual(denied.exception.code, 403)
            denied.exception.close()
            self.assertEqual(self.game.snapshot()["phase"], "idle")
            state = post("start", {})
            body = {"from": "e2", "to": "e4", "revision": state["revision"], "gameId": state["gameId"]}
            post("move", body)
            with self.assertRaises(HTTPError) as stale:
                post("move", body)
            self.assertEqual(stale.exception.code, 409)
            stale.exception.close()
            self.station.place.set()
            self.until("human_press")
            with urlopen(url + "state") as response:
                self.assertEqual(json.load(response)["history"][0]["san"], "e4")
            self.assertEqual(self.engine.calls, 0)
        finally:
            server.shutdown()
            server.server_close()
