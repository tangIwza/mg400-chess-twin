import io
import json
import os
import unittest
from urllib.parse import parse_qs, urlsplit

import chess

from chess_engine import EngineError, StockfishOnline
from rules import claim_reason, claims, mate_reachable, outcome, timeout_outcome


class EngineTests(unittest.TestCase):
    def test_service_contract(self):
        def open_test(request, timeout):
            query = parse_qs(urlsplit(request.full_url).query)
            self.assertEqual(query, {"fen": [chess.STARTING_FEN], "depth": ["10"]})
            self.assertTrue(request.full_url.startswith("https://stockfish.online/"))
            self.assertEqual(timeout, 10)
            return io.BytesIO(b'{"success":true,"bestmove":"bestmove e2e4 ponder e7e5"}')
        self.assertEqual(StockfishOnline(opener=open_test).choose(chess.Board()).uci(), "e2e4")

    def test_rejects_bad_provider_responses(self):
        for data in [{"success": False}, {"success": True, "bestmove": "bestmove e2e5"},
                     {"success": True, "bestmove": "bestmove e2e4 other junk"}, []]:
            with self.subTest(data=data), self.assertRaises(EngineError):
                engine = StockfishOnline(opener=lambda *a, **k: io.BytesIO(json.dumps(data).encode()))
                engine.choose(chess.Board())

    @unittest.skipUnless(os.environ.get("CHESS_LIVE_TEST") == "1", "opt-in Stockfish Online smoke")
    def test_live_black_response(self):
        board = chess.Board()
        board.push_uci("e2e4")
        move = StockfishOnline().choose(board)
        print("Stockfish Online after e2e4:", move.uci())
        self.assertIn(move, board.legal_moves)


class AdjudicationTests(unittest.TestCase):
    def test_both_color_proofs_for_locked_pawn_wall(self):
        # Published CHA-Solver example from Lichess game ijyj0mHa.
        board = chess.Board("5b2/p7/Pp3k2/1Pp1pBp1/2P1P1P1/5K2/8/8 w - - 0 1")
        self.assertFalse(board.has_insufficient_material(chess.BLACK))
        self.assertIs(mate_reachable(board.fen(), "black"), False)
        self.assertIs(mate_reachable(board.fen(), "white"), True)
        self.assertIsNone(timeout_outcome(board, chess.WHITE)["winner"])
        self.assertEqual(timeout_outcome(board, chess.BLACK)["winner"], "white")
        self.assertIsNone(outcome(board))

    def test_material_stalemate_checkmate_and_precedence(self):
        cases = {
            "8/8/8/8/8/5k2/8/7K w - - 0 1": "insufficient_material",
            "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1": "stalemate",
            "7k/6Q1/6K1/8/8/8/8/8 b - - 150 76": "checkmate",
            "7k/8/6K1/8/8/8/R7/8 b - - 150 76": "seventyfive_moves",
            "2b1k3/8/8/1p1p1p1p/1P1P1P1P/8/8/2B1K3 w - - 0 1": "dead_position",
        }
        for fen, reason in cases.items():
            with self.subTest(fen=fen):
                self.assertEqual(outcome(chess.Board(fen))["reason"], reason)

    def test_repetitions_and_intended_claim(self):
        board = chess.Board()
        cycle = ["g1f3", "g8f6", "f3g1", "f6g8"]
        for move in (cycle * 2)[:-1]:
            board.push_uci(move)
        self.assertEqual(claims(board), {"available": True, "current": False, "moves": ["f6g8"]})
        self.assertEqual(claim_reason(board, "f6g8"), "threefold_repetition")
        self.assertIsNone(claim_reason(board, "f6d5"))
        board.push_uci("f6g8")
        self.assertTrue(claims(board)["current"])
        self.assertIsNone(outcome(board))
        for move in cycle * 2:
            board.push_uci(move)
        self.assertEqual(outcome(board)["reason"], "fivefold_repetition")

    def test_fifty_and_seventy_five_are_different(self):
        board = chess.Board("7k/8/5K2/8/8/8/R7/8 w - - 99 51")
        self.assertEqual(claim_reason(board, "a2a3"), "fifty_moves")
        self.assertFalse(claims(board)["current"])
        board.push_uci("a2a3")
        self.assertTrue(claims(board)["current"])
        self.assertIsNone(outcome(board))
