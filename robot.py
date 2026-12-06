"""Shared chess pick/place planner for a measured MG400 or its simulated controller."""
import json
import math
from pathlib import Path
import threading
import time

import chess

from dobot import ControllerError, Hardware
from robot_geometry import HEIGHT, RACK_COUNT, Layout, interpolate, inverse, validate_line, validate_pose
from vision import FrameFileCamera, SimulatedCamera, VisionError, compare_position, match


class Station:
    def __init__(self, layout=None, hardware=None, camera=None, speed=600.):
        self.layout = layout or Layout()
        self.layout.check_fixture()
        self.hardware = hardware
        self.camera = camera or SimulatedCamera()
        self.speed = speed
        self.lock = threading.RLock()
        self.operation = threading.Lock()
        self.cancel = threading.Event()
        self.white_edge = None
        self.mode = "hardware" if hardware else "simulation"
        self.pose = self.layout.park
        self.pieces = []
        self.action = "พร้อม"
        self.vacuum = False
        self.pressed = None
        self.press_until = 0.
        self.camera_at = None
        self._populate(chess.Board())

    @classmethod
    def from_hardware(cls, path):
        path = Path(path).resolve()
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        if config.get("commissioned") is not True:
            raise ValueError("Complete and verify the physical fixture profile before commissioning")
        layout = Layout.from_teaching(config["fixture"])
        layout.check_fixture()
        camera = FrameFileCamera(path.parent / config["visionFrame"])
        return cls(layout, Hardware(config), camera)

    def _populate(self, board):
        self.pieces = [{"id": chess.square_name(sq)+"-"+piece.symbol(),
                        "type": piece.symbol().lower(), "color": "white" if piece.color else "black",
                        "location": chess.square_name(sq)} for sq, piece in sorted(board.piece_map().items())]

    def _at(self, location):
        for piece in self.pieces:
            if piece["location"] == location:
                return piece
        raise VisionError(f"No piece at {location}")

    def _transfers(self, board, move):
        if move not in board.legal_moves:
            raise ValueError("Illegal chess move")
        source, dest = chess.square_name(move.from_square), chess.square_name(move.to_square)
        transfers = []
        if board.is_capture(move):
            captured = dest
            if board.is_en_passant(move):
                captured = chess.square_name(chess.square(chess.square_file(move.to_square),
                                                         chess.square_rank(move.from_square)))
            occupied = {p["location"] for p in self.pieces}
            pocket = next((f"pocket:{i}" for i in range(RACK_COUNT) if f"pocket:{i}" not in occupied), None)
            if pocket is None:
                raise RuntimeError("Capture rack full")
            transfers.append((captured, pocket))
        transfers.append((source, dest))
        if board.is_castling(move):
            rank = source[1]
            transfers.append(("h"+rank if dest[0] == "g" else "a"+rank,
                              "f"+rank if dest[0] == "g" else "d"+rank))
        return transfers

    def reset(self, board=None):
        """Rehydrate the piece inventory, including rack occupants, from the move history."""
        board = chess.Board() if board is None else board
        with self.operation:
            with self.lock:
                base = board.root()
                self._populate(base)
                for move in board.move_stack:
                    for source, dest in self._transfers(base, move):
                        self._at(source)["location"] = dest
                    if move.promotion:
                        self._at(chess.square_name(move.to_square))["type"] = chess.piece_symbol(move.promotion)
                    base.push(move)
                self.vacuum = False
                self.pressed = None
                self.white_edge = None
                self.pose = self.layout.park
                self.action = "พร้อม"
            if self.hardware:
                self.hardware.forget_contact(self.hardware.white_di)
                self.hardware.forget_contact(self.hardware.black_di)
                pose = self.hardware.ready()
                validate_pose(pose)
                if math.dist(pose[:3], self.layout.park[:3]) > 2:
                    raise ControllerError("Teach and park at the configured chess standby pose first")
            self._verify()
            self.cancel.clear()

    def _read_pose(self):
        if self.hardware:
            frame, fresh = self.hardware.frame(require=False)
            return (frame["pose"], frame["joints"], fresh) if frame else (None, None, False)
        return self.pose, inverse(self.pose), True

    def snapshot(self):
        with self.lock:
            pose, joints, fresh = self._read_pose()
            pieces = []
            for item in self.pieces:
                if item["location"] == "tool":
                    position = (pose[0], pose[1], pose[2]-self.layout.nozzle-HEIGHT[item["type"]]) if pose else None
                else:
                    position = self.layout.site(item["location"])
                pieces.append(dict(item, position=position))
            return {"mode": self.mode, "pose": pose, "joints": joints, "feedbackFresh": fresh,
                    "pieces": pieces, "action": self.action, "vacuum": self.vacuum,
                    "pressed": self.pressed if time.monotonic() < self.press_until else None,
                    "layout": self.layout.snapshot(), "vision": self.camera.name, "cameraAt": self.camera_at}

    def _observe(self):
        frame = self.camera.observe(self.snapshot()["pieces"])
        with self.lock:
            self.camera_at = frame["timestamp"]
        return frame

    def _verify(self, wait=0.):
        deadline = time.monotonic() + wait
        while True:
            try:
                compare_position(self._observe(), self.snapshot()["pieces"], self.layout)
                return
            except VisionError:
                if time.monotonic() >= deadline or self.cancel.is_set():
                    raise
                time.sleep(.05)

    def _check(self):
        if self.cancel.is_set():
            raise ControllerError("Station move interrupted")

    def _set_action(self, text):
        with self.lock:
            self.action = text

    def _move(self, target):
        self._check()
        start, _, fresh = self._read_pose()
        if not fresh:
            raise ControllerError("Missing measured feedback")
        validate_line(start, target)
        if self.hardware:
            self.hardware.move(target)
            return
        distance = math.dist(start[:3], target[:3])
        duration = distance / self.speed
        begin = time.monotonic()
        while True:
            self._check()
            elapsed = time.monotonic() - begin
            fraction = 1. if duration == 0 else min(1., elapsed/duration)
            with self.lock:
                self.pose = interpolate(start, target, fraction)
            if fraction >= 1.:
                return
            self.cancel.wait(min(.018, max(0., duration-elapsed)))

    def _valve(self, enabled):
        self._check()
        if self.hardware:
            self.hardware.vacuum(enabled)
        else:
            self.cancel.wait(min(.07, 25/self.speed))
        self._check()
        with self.lock:
            self.vacuum = enabled

    def _waypoints(self, src, dst, height):
        return [self.layout.high(src), self.layout.flange(src, height), self.layout.high(src),
                self.layout.high(dst), self.layout.flange(dst, height), self.layout.high(dst)]

    def run_move(self, board, move, on_placed):
        with self.operation:
            self._check()
            self._verify()
            plan = self._transfers(board, move)
            current, _, fresh = self._read_pose()
            if not fresh:
                raise ControllerError("Missing measured MG400 pose")
            # Nothing moves until all transfers (including rook and captured piece) pass.
            start_high = self.layout.high(current)
            validate_line(current, start_high)
            previous = start_high
            for source, destination in plan:
                piece = self._at(source)
                src = match(self._observe(), piece, self.layout.site(source))
                for waypoint in self._waypoints(src, self.layout.site(destination), HEIGHT[piece["type"]]):
                    validate_line(previous, waypoint)
                    previous = waypoint
            self._move(start_high)
            for index, (source, destination) in enumerate(plan):
                piece = self._at(source)
                src = match(self._observe(), piece, self.layout.site(source))
                if any(p["location"] == destination for p in self.pieces):
                    raise VisionError(f"Destination {destination} is occupied")
                above, grab, lift, across, release, retreat = self._waypoints(
                    src, self.layout.site(destination), HEIGHT[piece["type"]])
                self._set_action("กำลังหยิบ "+source)
                self._move(above)
                self._move(grab)
                self._valve(True)
                with self.lock:
                    piece["location"] = "tool"
                self._move(lift)
                self._set_action("กำลังวาง "+destination)
                self._move(across)
                self._move(release)
                self._valve(False)
                with self.lock:
                    piece["location"] = destination
                final = index == len(plan)-1
                if final and move.promotion:
                    self._move(retreat)
                    self._move(self.layout.park)
                    self._set_action("เปลี่ยนเบี้ยเป็น "+chess.piece_name(move.promotion))
                    expected = dict(piece, type=chess.piece_symbol(move.promotion))
                    if self.hardware:
                        deadline = time.monotonic()+120
                        while True:
                            self._check()
                            try:
                                match(self._observe(), expected, self.layout.site(destination))
                                break
                            except VisionError:
                                if time.monotonic() >= deadline:
                                    raise VisionError("Promotion replacement was not observed")
                                self.cancel.wait(.1)
                    with self.lock:
                        piece["type"] = expected["type"]
                if final:
                    if self.hardware and not move.promotion:
                        # Retract the camera-obscuring flange before verifying occupancy.
                        self._move(retreat)
                    self._verify(wait=1.5 if self.hardware else 0)
                    on_placed()
                if not (final and move.promotion):
                    self._move(retreat)
            self._set_action("วางหมากแล้ว")

    def _button_animation(self, side):
        with self.lock:
            self.pressed = side
            self.press_until = time.monotonic()+.38

    def human_press(self):
        if self.hardware:
            raise ControllerError("Use the physical white clock button")
        self._button_animation("white")

    def arm_white_clock(self):
        with self.lock:
            self.white_edge = None
        if self.hardware:
            def latch():
                observed = time.monotonic()
                with self.lock:
                    self.white_edge = observed
            self.hardware.watch_contact(self.hardware.white_di, latch)

    def white_button(self):
        with self.lock:
            observed, self.white_edge = self.white_edge, None
            if observed is not None:
                self._button_animation("white")
            return observed

    def press_black(self, on_press):
        with self.operation:
            self._check()
            self._set_action("กำลังกดนาฬิกาดำ")
            self._move(self.layout.park)
            button = self.layout.clock("black")
            self._move(self.layout.high(button))
            self._move(self.layout.flange(button, 3))
            contacted = threading.Event()

            def contact():
                if not self.cancel.is_set():
                    self._button_animation("black")
                    on_press()
                    contacted.set()

            if self.hardware:
                if self.hardware.digital_input(self.hardware.black_di):
                    raise ControllerError("Black clock switch is already closed")
                self.hardware.watch_contact(self.hardware.black_di, contact)
            try:
                self._move(self.layout.flange(button, -self.layout.button_travel))
                if not self.hardware:
                    contact()
                elif not contacted.wait(.45):
                    raise ControllerError("Black clock contact was not confirmed")
                self.cancel.wait(min(.15, 50/self.speed))
                self._move(self.layout.high(button))
                self._move(self.layout.park)
                self._set_action("พร้อม")
            finally:
                if self.hardware:
                    self.hardware.forget_contact(self.hardware.black_di)

    def cancel_pending(self):
        self.cancel.set()
        if self.hardware:
            self.hardware.halt()
        self._set_action("หยุดการเคลื่อนที่")

    def close(self):
        self.cancel_pending()
        if self.hardware:
            self.hardware.close()
