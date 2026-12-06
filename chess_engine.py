"""The only Internet call made by the game sends a FEN to Stockfish Online."""
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import chess


STOCKFISH_URL = "https://stockfish.online/api/s/v2.php"


class EngineError(RuntimeError):
    pass


class StockfishOnline:
    def __init__(self, depth=10, timeout=10, opener=urlopen):
        if type(depth) is not int or not 1 <= depth <= 15:
            raise ValueError("Stockfish depth must be between 1 and 15")
        self.depth = depth
        self.timeout = timeout
        self.opener = opener

    def choose(self, board):
        url = STOCKFISH_URL + "?" + urlencode({"fen": board.fen(), "depth": self.depth})
        request = Request(url, headers={"Accept": "application/json", "User-Agent": "MG400-Chess-Twin/1"})
        try:
            with self.opener(request, timeout=self.timeout) as response:
                raw = response.read(16385)
            if len(raw) > 16384:
                raise ValueError("Oversized response")
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get("success") is not True:
                raise ValueError("Service could not analyze this position")
            match = re.fullmatch(r"bestmove ([a-h][1-8][a-h][1-8][qrbn]?)(?: ponder [a-h][1-8][a-h][1-8][qrbn]?)?", str(data.get("bestmove", "")).strip())
            if not match:
                raise ValueError("Missing best move")
            return board.parse_uci(match[1])
        except (OSError, ValueError) as exc:
            raise EngineError("Stockfish Online ตอบกลับไม่สำเร็จ กรุณาลองตาดำอีกครั้ง") from exc
