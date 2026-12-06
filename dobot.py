"""MG400 TCP transport. All positions are measured/commanded in User 0, Tool 0."""
import math
import re
import socket
import struct
import threading
import time


class ControllerError(RuntimeError):
    pass


def read_feedback(host, port=30004):
    frame = bytearray()
    deadline = time.monotonic() + 0.8
    with socket.create_connection((host, port), timeout=0.8) as sock:
        while len(frame) < 1440:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ControllerError("Dobot feedback deadline")
            sock.settimeout(remaining)
            chunk = sock.recv(1440 - len(frame))
            if not chunk:
                raise ControllerError("Incomplete MG400 feedback")
            frame.extend(chunk)
    if struct.unpack_from("<H", frame)[0] != 1440 or struct.unpack_from("<Q", frame, 48)[0] != 0x0123456789ABCDEF:
        raise ControllerError("Invalid MG400 4-axis feedback packet")
    if frame[1012] or frame[1013]:
        raise ControllerError("Select User 0 and Tool 0 on the controller")
    joints, pose = struct.unpack_from("<4d", frame, 432), struct.unpack_from("<4d", frame, 624)
    if not all(math.isfinite(value) for value in (*joints, *pose)):
        raise ControllerError("Non-finite measured pose")
    return {"joints": joints, "pose": pose, "inputs": struct.unpack_from("<Q", frame, 8)[0],
            "mode": struct.unpack_from("<Q", frame, 24)[0], "timer": struct.unpack_from("<Q", frame, 32)[0]}


class Channel:
    def __init__(self, host, port):
        self.sock = socket.create_connection((host, port), timeout=1.5)

    def command(self, command, timeout=2.):
        deadline = time.monotonic() + timeout
        self.sock.settimeout(timeout)
        self.sock.sendall(command.encode("ascii"))
        answer = bytearray()
        while b";" not in answer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ControllerError("Controller command timed out")
            self.sock.settimeout(remaining)
            chunk = self.sock.recv(2048)
            if not chunk or len(answer) + len(chunk) > 4096:
                raise ControllerError("Invalid controller reply")
            answer.extend(chunk)
        reply = answer.decode("ascii").strip()
        result = re.fullmatch(r"([+\-]?\d+)\s*,\s*\{([^{}]*)\}\s*,\s*(\w+)\s*\([^;]*\)\s*;", reply)
        if not result or int(result[1]) != 0 or result[3].lower() != command.partition("(")[0].lower():
            raise ControllerError(f"MG400 rejected or failed to confirm {command}: {reply}")
        return result[2]

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


class Hardware:
    """Read-only feedback until an explicit game move. Operator enables arm at station."""
    def __init__(self, config, *, ports=(29999, 30003, 30004)):
        self.host = config["host"]
        self.speed = int(config["speedPercent"])
        self.pick = int(config["vacuumDO"])
        self.release = int(config["releaseDO"])
        self.white_di = int(config["whiteClockDI"])
        self.black_di = int(config["blackClockDI"])
        self.pulse_sec = float(config["pulseSeconds"])
        if not (1 <= self.speed <= 30 and 0.05 <= self.pulse_sec <= 1.5):
            raise ValueError("Check commissioning speed and valve pulse duration")
        for pair in ((self.pick, self.release), (self.white_di, self.black_di)):
            if len(set(pair)) != 2 or not all(1 <= v <= 16 for v in pair):
                raise ValueError("Configure two distinct controller channels in 1..16")
        self.dashboard_port, self.motion_port, self.feedback_port = ports
        self.stopped = threading.Event()
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.last, self.arrived_at, self.failure = None, 0., ""
        self.motion = None
        self.busy = False
        self.contact = {}
        self.reader = threading.Thread(target=self._monitor, daemon=True, name="MG400 feedback")
        self.reader.start()

    def _monitor(self):
        while not self.done.is_set():
            try:
                frame = read_feedback(self.host, self.feedback_port)
                fired = []
                with self.lock:
                    if self.last is None or self.last["timer"] != frame["timer"]:
                        self.last, self.arrived_at = frame, time.monotonic()
                        self.failure = ""
                        for bit, (was_high, callback) in list(self.contact.items()):
                            high = bool(frame["inputs"] & (1 << (bit - 1)))
                            if high and not was_high:
                                self.contact.pop(bit)
                                fired.append(callback)
                            else:
                                self.contact[bit] = (high, callback)
                for callback in fired:
                    callback()
            except (OSError, ValueError, ControllerError) as exc:
                with self.lock:
                    self.failure = str(exc)
            self.done.wait(.045)

    def frame(self, require=True):
        with self.lock:
            frame, age, failure = self.last, time.monotonic() - self.arrived_at, self.failure
        fresh = frame is not None and age <= .65 and not failure
        if require and not fresh:
            raise ControllerError(f"Measured MG400 feedback unavailable: {failure}")
        return frame, fresh

    def ready(self):
        frame, _ = self.frame()
        if frame["mode"] != 5:
            raise ControllerError("Set the MG400 to enabled idle, User 0 / Tool 0 at the station")
        self.stopped.clear()
        return frame["pose"]

    def digital_input(self, number):
        return bool(self.frame()[0]["inputs"] & (1 << (number-1)))

    def watch_contact(self, number, callback):
        self.frame()
        with self.lock:
            high = bool(self.last["inputs"] & (1 << (number - 1)))
            self.contact[number] = (high, callback)

    def forget_contact(self, number):
        with self.lock:
            self.contact.pop(number, None)

    def move(self, pose):
        if self.stopped.is_set():
            raise ControllerError("Motion interrupted")
        channel = Channel(self.host, self.motion_port)
        try:
            with self.lock:
                if self.stopped.is_set():
                    raise ControllerError("Motion interrupted")
                self.motion, self.busy = channel, True
                args = ",".join(f"{value:.5f}" for value in pose)
                channel.command(f"MovL({args},SpeedL={self.speed},CP=0)")
            channel.command("Sync()", timeout=30.)
            # Sync returning does not advance the scene; accept only a fresh measured target.
            deadline = time.monotonic() + 0.9
            while time.monotonic() < deadline and not self.stopped.is_set():
                measured = self.frame()[0]["pose"]
                if math.dist(measured[:3], pose[:3]) <= 1. and abs((measured[3]-pose[3]+180)%360-180) <= 1.:
                    return
                self.stopped.wait(.02)
            raise ControllerError("Motion ended without measured TCP convergence")
        except Exception:
            self.halt()
            raise
        finally:
            with self.lock:
                self.motion = None
            channel.close()

    def _output(self, channel, value):
        line = Channel(self.host, self.dashboard_port)
        try:
            line.command(f"DOExecute({channel},{value})")
        finally:
            line.close()

    def vacuum(self, on):
        if self.stopped.is_set():
            raise ControllerError("Vacuum sequence interrupted")
        channel = self.pick if on else self.release
        try:
            self._output(channel, 1)
            self.stopped.wait(self.pulse_sec)
        finally:
            self._output(channel, 0)
        if self.stopped.is_set():
            raise ControllerError("Vacuum sequence interrupted")

    def halt(self):
        self.stopped.set()
        with self.lock:
            motion, busy = self.motion, self.busy
            self.busy = False
        if motion:
            motion.close()
        if busy:
            line = Channel(self.host, self.dashboard_port)
            try:
                line.command("ResetRobot()")
                for channel in (self.pick, self.release):
                    line.command(f"DOExecute({channel},0)")
            finally:
                line.close()

    def close(self):
        try:
            self.halt()
        finally:
            self.done.set()
            self.reader.join(1.)
