"""Disposable simulation for the browser test. Emit the ephemeral local port on stdout."""
from pathlib import Path
import os
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import chess
from game import Game
from robot import Station
from server import make_server


class Reply:
    def choose(self, board):
        return board.parse_uci("e7e5")


if __name__ == "__main__":
    engine = None if os.getenv("CHESS_LIVE_ENGINE") == "1" else Reply()
    game = Game(Station(speed=270), engine=engine)
    try:
        with make_server(("127.0.0.1", 0), game) as server:
            print(server.server_port, flush=True)
            server.serve_forever()
    finally:
        game.close()
