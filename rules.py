"""Standard chess rules and cooperative mate reachability for FIDE 5.2.2 and 6.9."""
from functools import lru_cache
from pathlib import Path
import subprocess

import chess


def color_name(color):
    return "white" if color else "black"


@lru_cache(maxsize=1024)
def mate_reachable(fen, side):
    """True/False are proved verdicts. Resource limits and errors return None."""
    helper = Path(__file__).parent / "adjudication" / "analyze.mjs"
    try:
        check = subprocess.run(
            ["node", str(helper), fen, side], capture_output=True, text=True,
            timeout=5, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return {"1": True, "0": False}.get(check)


def claim_reason(board, intended=None):
    candidate = board.copy() if intended else board
    if intended:
        candidate.push(candidate.parse_uci(intended))
    if candidate.is_repetition(3):
        return "threefold_repetition"
    if candidate.is_fifty_moves():
        return "fifty_moves"
    return None


def claims(board):
    current = bool(claim_reason(board))
    possible = []
    if board.can_claim_draw() and not current:
        possible = [move.uci() for move in board.legal_moves if claim_reason(board, move.uci())]
    return {"available": bool(current or possible), "current": current, "moves": possible}


def outcome(board, analyzer=mate_reachable):
    ended = board.outcome(claim_draw=False)
    if ended:
        winner = None if ended.winner is None else color_name(ended.winner)
        return {"reason": ended.termination.name.lower(), "winner": winner}
    live = analyzer(board.fen(), "either")
    if live is False:
        return {"reason": "dead_position", "winner": None}
    if live is None:
        raise AdjudicationPending()
    return None


class AdjudicationPending(Exception):
    """No proof yet. Pause both clocks while the position is reviewed."""


def timeout_outcome(board, flagged, analyzer=mate_reachable):
    opponent = not flagged
    if board.has_insufficient_material(opponent):
        winnable = False
    else:
        winnable = analyzer(board.fen(), color_name(opponent))
    if winnable is None:
        raise AdjudicationPending()
    return {
        "reason": "timeout" if winnable else "timeout_no_mating_sequence",
        "winner": color_name(opponent) if winnable else None,
    }
