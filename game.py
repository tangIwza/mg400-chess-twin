"""Authoritative turn, clock and robot coordination for one chess station."""
import json
import logging
import os
from pathlib import Path
import queue
import threading
import time
import uuid

import chess

from chess_engine import EngineError, StockfishOnline
from rules import AdjudicationPending, claim_reason, claims, color_name, mate_reachable, outcome, timeout_outcome


LOG = logging.getLogger(__name__)
EMPTY_CLAIM = {"available": False, "current": False, "moves": []}


class Conflict(ValueError):
    """A request belongs to a different board revision or phase."""


class Game:
    def __init__(self, station, engine=None, path=None, *, now=time.monotonic,
                 wall=time.time, analyzer=mate_reachable, monitor=True):
        self.station = station
        self.engine = engine or StockfishOnline()
        self.path = Path(path) if path else None
        self.now, self.wall, self.analyzer = now, wall, analyzer
        self.lock = threading.RLock()
        self.jobs = queue.Queue()
        self.stopping = threading.Event()
        self.cancel_done = threading.Event()
        self.cancel_done.set()
        self.working = False
        self.game_id = uuid.uuid4().hex
        self.placement = self.black_contact = None
        self.revision = 0
        self.board = chess.Board()
        self.history = []
        self.phase = "idle"
        self.result = self.error = self.resume = self.flagged = None
        self.resync = False
        self.remaining = {chess.WHITE: 600., chess.BLACK: 600.}
        self.active = None
        self.anchor = now()
        self.claim = dict(EMPTY_CLAIM)
        self.is_sim = station.snapshot().get("mode", "simulation") in ("sim", "simulation", "simulated")
        if self.path and self.path.exists():
            self._load()
        self.worker = threading.Thread(target=self._worker, daemon=True, name="chess-arm")
        self.worker.start()
        if monitor:
            threading.Thread(target=self._watch, daemon=True, name="chess-clock").start()

    def close(self):
        self.stopping.set()
        self.station.cancel_pending()
        self.jobs.put(None)
        self.worker.join(timeout=2)
        self.station.close()

    def _cancel_motion(self):
        self.cancel_done.clear()
        def cancel():
            try:
                self.station.cancel_pending()
            finally:
                self.cancel_done.set()
        threading.Thread(target=cancel, daemon=True, name="chess-stop").start()

    def _balance(self, now):
        values = self.remaining.copy()
        if self.active is not None:
            values[self.active] = max(0., values[self.active] - max(0., now - self.anchor))
        return values

    def _clock(self, side, now):
        self.remaining = self._balance(now)
        self.anchor, self.active = now, side

    def _save(self):
        self.revision += 1
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        remaining = self._balance(self.now())
        data = {
            "version": 1, "gameId": self.game_id, "revision": self.revision,
            "initialFen": self.board.root().fen(), "moves": [m.uci() for m in self.board.move_stack],
            "phase": self.phase, "result": self.result, "error": self.error,
            "resume": self.resume, "resync": self.resync, "flagged": self.flagged, "white": remaining[True],
            "black": remaining[False], "active": self.active, "savedAt": self.wall(),
        }
        temporary = self.path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as target:
            json.dump(data, target, ensure_ascii=False, allow_nan=False)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, self.path)

    def _load(self):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if data["version"] != 1:
            raise ValueError("Unsupported saved game format")
        self.board = chess.Board(data["initialFen"])
        for uci in data["moves"]:
            self._record(self.board.parse_uci(uci))
        self.game_id, self.revision = data["gameId"], data["revision"]
        self.phase, self.result, self.error = data["phase"], data["result"], data["error"]
        self.resume, self.flagged = data["resume"], data["flagged"]
        self.resync = data.get("resync", False)
        self.remaining = {True: data["white"], False: data["black"]}
        self.active = data["active"]
        if self.active is not None:
            elapsed = max(0., self.wall() - data["savedAt"])
            self.remaining[self.active] = max(0., self.remaining[self.active] - elapsed)
        self.anchor = self.now()
        if self.is_sim:
            self.station.reset(self.board.copy())
        if self.phase not in ("idle", "finished"):
            if not self.is_sim:
                self._pause("ตรวจสอบกระดานและอุปกรณ์จริงก่อนเริ่มเกมใหม่", None)
            elif self._expire(self.anchor):
                pass
            elif self.phase == "paused":
                pass
            elif self.phase in ("human_turn", "human_press"):
                self._refresh_claim()
            else:
                restore = {"human_moving": "human_turn", "engine_thinking": "engine",
                           "robot_moving": "engine", "robot_press": "robot_press"}
                self._pause("กู้กระดานจำลองจากตาที่ยืนยันล่าสุดแล้ว กดดำเนินการต่อ", restore[self.phase])

    def _record(self, move):
        self.history.append({"uci": move.uci(), "san": self.board.san(move)})
        self.board.push(move)

    def _finish(self, result, now):
        self._clock(None, now)
        self.result, self.phase = result, "finished"
        self.error = self.resume = None
        self.claim = dict(EMPTY_CLAIM)
        self._save()

    def _pause(self, message, resume, now=None):
        self._clock(None, self.now() if now is None else now)
        self.phase, self.error, self.resume = "paused", message, resume
        self.claim = dict(EMPTY_CLAIM)
        self._save()

    def _expire(self, now):
        # A controller callback may be waiting for the same lock as the monitor.
        # Settle its measured timestamp first, even if this poll runs after zero.
        if self.placement and self.placement[-1] <= now:
            token, phase, move, stamp = self.placement
            self.placement = None
            if (token == self.game_id and self.phase == phase and self.active is not None
                    and self._balance(stamp)[self.active] > 0):
                self._record(move)
                if self.board.turn == chess.BLACK and not self.board.is_game_over():
                    self.station.arm_white_clock()
                self._after_placement(stamp)
        if self.black_contact and self.black_contact[-1] <= now:
            token, stamp = self.black_contact
            self.black_contact = None
            if token == self.game_id and self.phase == "robot_press" and self._balance(stamp)[False] > 0:
                self._clock(True, stamp)
                self.phase = "human_turn"
                self._refresh_claim()
                self._save()
        if not self.is_sim and self.phase == "human_press":
            stamp = self.station.white_button()
            if stamp is not None and self.anchor <= stamp and self._balance(stamp)[True] > 0:
                self._switch_to_black(stamp)
        if self.active is None or self._balance(now)[self.active] > 0:
            return False
        self._cancel_motion()
        self.flagged = self.active
        try:
            result = timeout_outcome(self.board, self.flagged, self.analyzer)
        except AdjudicationPending:
            self._pause("เวลาหมด กำลังรอตรวจว่าฝ่ายตรงข้ามสามารถรุกจนได้หรือไม่", "flag_check", now)
        else:
            self._finish(result, now)
        return True

    def _refresh_claim(self):
        self.claim = claims(self.board) if self.phase == "human_turn" else dict(EMPTY_CLAIM)

    def snapshot(self):
        with self.lock:
            now = self.now()
            self._expire(now)
            values = self._balance(now)
            checked = self.board.king(self.board.turn) if self.board.is_check() else None
            state = {
                "gameId": self.game_id, "revision": self.revision, "phase": self.phase,
                "fen": self.board.fen(), "turn": color_name(self.board.turn),
                "check": checked is not None, "checkSquare": chess.square_name(checked) if checked is not None else None,
                "legalMoves": [m.uci() for m in self.board.legal_moves] if self.phase == "human_turn" else [],
                "history": self.history.copy(), "clocks": {
                    "whiteMs": round(values[True] * 1000), "blackMs": round(values[False] * 1000),
                    "active": None if self.active is None else color_name(self.active),
                }, "result": self.result, "claim": self.claim, "error": self.error,
                "retryable": self.phase == "paused" and self.resume is not None,
            }
        state["station"] = self.station.snapshot()
        return state

    def dispatch(self, action, data):
        if not isinstance(data, dict):
            raise ValueError("ต้องส่ง JSON object")
        with self.lock:
            now = self.now()
            self._expire(now)
            if data.get("gameId", self.game_id) != self.game_id or data.get("revision", self.revision) != self.revision:
                raise Conflict("สถานะเกมเปลี่ยนแล้ว กรุณาใช้ตำแหน่งล่าสุด")
            if action == "start":
                self._start(data, now)
            elif action == "move":
                self._human_move(data)
            elif action == "clock":
                self._require("human_press")
                if not self.is_sim:
                    raise Conflict("กดปุ่มนาฬิกาขาวที่สถานีจริง")
                self.station.human_press()
                self._white_pressed(self.now())
            elif action == "claim":
                self._require("human_turn")
                intended = data.get("uci")
                if intended is not None and (not isinstance(intended, str) or intended not in self.claim["moves"]):
                    raise ValueError("ตาที่ระบุไม่ทำให้มีสิทธิ์ขอเสมอ")
                reason = claim_reason(self.board, intended)
                if not reason:
                    raise ValueError("ตำแหน่งนี้ยังขอเสมอไม่ได้")
                self._finish({"reason": reason, "winner": None}, now)
            elif action == "retry":
                self._retry(now)
            else:
                raise KeyError(action)
        return self.snapshot()

    def _start(self, data, now):
        if self.phase not in ("idle", "finished") and not (self.phase == "paused" and data.get("newGame") is True):
            raise Conflict("เกมกำลังดำเนินอยู่")
        if self.working or not self.jobs.empty() or not self.cancel_done.is_set():
            raise Conflict("โปรดรอแขนสิ้นสุดขั้นตอนปัจจุบัน")
        minutes = data.get("minutes", 10)
        if type(minutes) is not int or not 1 <= minutes <= 180:
            raise ValueError("เลือกเวลา 1–180 นาทีต่อฝ่าย")
        self.station.reset()
        self.game_id = uuid.uuid4().hex
        self.board, self.history = chess.Board(), []
        self.result = self.error = self.resume = self.flagged = None
        self.resync = False
        self.remaining = {True: minutes * 60., False: minutes * 60.}
        self.active, self.anchor, self.phase = True, self.now(), "human_turn"
        self._refresh_claim()
        self._save()

    def _require(self, phase):
        if self.phase != phase:
            raise Conflict("รอให้ถึงขั้นตอนที่ถูกต้องก่อนส่งคำสั่ง")

    def _human_move(self, data):
        self._require("human_turn")
        src, dst, promotion = data.get("from"), data.get("to"), data.get("promotion", "")
        if not all(isinstance(square, str) and square in chess.SQUARE_NAMES for square in (src, dst)):
            raise ValueError("เลือกช่องต้นทางและปลายทางบนกระดาน")
        if not isinstance(promotion, str) or promotion not in ("", "q", "r", "b", "n"):
            raise ValueError("เลือกควีน เรือ บิชอป หรือม้าเมื่อเลื่อนขั้น")
        move = self.board.parse_uci(src + dst + promotion)
        if move not in self.board.legal_moves:
            raise ValueError("เดินตานี้ไม่ได้")
        self.phase, self.claim = "human_moving", dict(EMPTY_CLAIM)
        self._save()
        self.jobs.put((self.game_id, "human_moving", move))

    def _white_pressed(self, now):
        if self._expire(now):
            return
        self._switch_to_black(now)

    def _switch_to_black(self, now):
        self._clock(False, now)
        self.phase = "engine_thinking"
        self._save()
        self.jobs.put((self.game_id, self.phase, None))

    def _accept_placement(self, token, phase, move):
        self.placement = (token, phase, move, self.now())
        with self.lock:
            self._expire(self.now())

    def _after_placement(self, now):
        try:
            result = outcome(self.board, self.analyzer)
        except AdjudicationPending:
            self._pause("พักเวลาเพื่อรอตรวจตำแหน่งปิดตาย", "placement_check", now)
            return
        if result:
            self._finish(result, now)
            return
        self.phase = "robot_press" if self.board.turn == chess.WHITE else "human_press"
        self._save()
        if self.phase == "robot_press":
            self.jobs.put((self.game_id, self.phase, None))

    def _black_pressed(self, token):
        self.black_contact = (token, self.now())
        with self.lock:
            self._expire(self.now())

    def _current(self, token, phase, now):
        self._expire(now)
        return not self.stopping.is_set() and self.game_id == token and self.phase == phase

    def _run(self, token, phase, move):
        with self.lock:
            if not self._current(token, phase, self.now()):
                return
            before = self.board.copy()
            if phase == "engine_thinking":
                offered = claims(before)
                if offered["available"]:
                    intended = None if offered["current"] else offered["moves"][0]
                    self._finish({"reason": claim_reason(before, intended), "winner": None}, self.now())
                    return
        if phase == "robot_press":
            self.station.press_black(lambda: self._black_pressed(token))
        else:
            if phase == "engine_thinking":
                move = self.engine.choose(before)
                with self.lock:
                    if not self._current(token, phase, self.now()):
                        return
                    if move not in before.legal_moves:
                        raise EngineError("Stockfish ส่งตาที่เดินไม่ได้")
                    self.phase = phase = "robot_moving"
                    self._save()
            self.station.run_move(before, move, lambda: self._accept_placement(token, phase, move))
        with self.lock:
            if self._current(token, phase, self.now()):
                raise RuntimeError("ไม่ได้รับสัญญาณยืนยันจากสถานี")

    def _worker(self):
        while True:
            job = self.jobs.get()
            if job is None:
                return
            token, phase, move = job
            with self.lock:
                self.working = True
            try:
                self._run(token, phase, move)
            except Exception as exc:
                LOG.warning("Station worker: %s", exc)
                with self.lock:
                    if token == self.game_id and self.phase not in ("finished", "paused") and not self._expire(self.now()):
                        resume = "engine" if self.phase == "engine_thinking" else None
                        self.resync = self.is_sim and self.phase != "engine_thinking"
                        if self.is_sim and resume is None:
                            resume = {"human_moving": "human_turn", "robot_moving": "engine",
                                      "robot_press": "robot_press", "human_press": "human_press",
                                      "human_turn": "human_turn"}.get(self.phase)
                        self._pause(str(exc), resume)
            finally:
                with self.lock:
                    self.working = False

    def _retry(self, now):
        self._require("paused")
        resume = self.resume
        if not resume or self.working:
            raise Conflict("ต้องตรวจตำแหน่งอุปกรณ์ก่อนเริ่มใหม่")
        if resume in ("placement_check", "flag_check"):
            if self.analyzer is mate_reachable:
                mate_reachable.cache_clear()
            if resume == "flag_check":
                try:
                    result = timeout_outcome(self.board, self.flagged, self.analyzer)
                except AdjudicationPending:
                    raise Conflict("ยังไม่มีผลยืนยัน") from None
                self._finish(result, now)
                return
            self._clock(not self.board.turn, now)
            if self.board.turn == chess.BLACK:
                self.station.arm_white_clock()
            self.error = self.resume = None
            self._after_placement(now)
            return
        if self.resync and self.is_sim:
            self.station.reset(self.board.copy())
        self.resync = False
        self.error = self.resume = None
        self.phase = "engine_thinking" if resume == "engine" else resume
        if self.phase == "human_press":
            self.station.arm_white_clock()
        self._clock(self.phase in ("human_turn", "human_press"), now)
        self._refresh_claim()
        self._save()
        if self.phase in ("engine_thinking", "robot_press"):
            self.jobs.put((self.game_id, self.phase, None))

    def _watch(self):
        while not self.stopping.wait(0.05):
            try:
                with self.lock:
                    self._expire(self.now())
            except Exception:
                LOG.exception("Clock monitor")
                with self.lock:
                    if self.phase not in ("finished", "idle", "paused"):
                        self._pause("ไม่สามารถอ่านสัญญาณนาฬิกาจากสถานี", None)
