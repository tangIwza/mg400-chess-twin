import struct
import socketserver
import threading
import time
import unittest

import chess

from dobot import ControllerError, Hardware
from robot import Station
from robot_geometry import Layout, inverse
from vision import SimulatedCamera, VisionError


class StationTests(unittest.TestCase):
    def setUp(self):
        self.station = Station(speed=1e8)

    def assert_transfer(self, fen, uci, expected):
        board = chess.Board(fen)
        self.station.reset(board)
        observed = []
        self.station.run_move(board, chess.Move.from_uci(uci), lambda: observed.append(self.station.snapshot()))
        self.assertEqual(len(observed), 1)
        self.assertFalse(observed[0]["vacuum"])
        pieces = {p["location"]:p["type"] for p in observed[0]["pieces"]}
        for location, kind in expected.items():
            self.assertEqual(pieces.get(location), kind)
        board.push_uci(uci)
        final_pieces = self.station.snapshot()["pieces"]
        self.station.reset(board)
        self.assertEqual(final_pieces, self.station.snapshot()["pieces"])

    def test_castle_capture_en_passant_and_underpromotion(self):
        self.assert_transfer("4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1","e1g1",{"g1":"k","f1":"r","e1":None,"h1":None})
        self.assert_transfer("4k3/8/8/8/8/8/q7/R3K3 w Q - 0 1","a1a2",{"a2":"r","pocket:0":"q"})
        self.assert_transfer("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 2","e5d6",{"d6":"p","d5":None,"pocket:0":"p"})
        self.assert_transfer("4k3/P7/8/8/8/8/8/4K3 w - - 0 1","a7a8n",{"a8":"n"})

    def test_black_press_contact_occurs_during_downstroke(self):
        contact = []
        self.station.press_black(lambda: contact.append(self.station.snapshot()))
        self.assertEqual(len(contact), 1)
        self.assertEqual(contact[0]["pose"], (218.,150.,-77.,0.))
        self.assertEqual(contact[0]["pressed"], "black")
        self.assertEqual(self.station.snapshot()["pose"], self.station.layout.park)
        self.station.human_press()
        self.assertEqual(self.station.snapshot()["pressed"], "white")

    def test_held_piece_follows_flange_before_final_release(self):
        station = Station(speed=1600.)
        done = threading.Event()
        board = chess.Board()
        work = threading.Thread(target=station.run_move, args=(board, chess.Move.from_uci("e2e4"), done.set))
        work.start()
        held = []
        while work.is_alive():
            state = station.snapshot()
            tool = next((p for p in state["pieces"] if p["location"] == "tool"), None)
            if tool:
                held.append(tool["position"])
                self.assertAlmostEqual(tool["position"][2],state["pose"][2]-48-22)
            time.sleep(.005)
        work.join()
        self.assertTrue(done.is_set())
        self.assertGreater(len(set(held)), 1)
        self.assertEqual(station._at("e4")["type"],"p")

    def test_uncertain_vision_blocks_all_motion(self):
        class WrongCamera(SimulatedCamera):
            def observe(self,pieces):
                frame = super().observe(pieces)
                frame["pieces"][0]["confidence"] = .5
                return frame
        self.station.camera = WrongCamera()
        before = self.station.snapshot()
        with self.assertRaises(VisionError):
            self.station.run_move(chess.Board(),chess.Move.from_uci("e2e4"),lambda: self.fail())
        self.assertEqual(before["pose"],self.station.snapshot()["pose"])
        self.assertEqual(before["pieces"],self.station.snapshot()["pieces"])


class LoopbackController:
    def __init__(self):
        self.pose = Layout().park
        self.commands = []
        self.inputs = 0
        self.bad_frame = False
        self.servers = []
        self.timer = 0
        controller = self

        class Command(socketserver.BaseRequestHandler):
            def handle(self):
                while raw := self.request.recv(4096):
                    cmd = raw.decode("ascii")
                    controller.commands.append(cmd)
                    name = cmd.split("(")[0]
                    if name == "MovL":
                        controller.pose = tuple(float(v) for v in cmd[5:-1].split(",")[:4])
                        controller.inputs = 2 if controller.pose[2] <= -76 and controller.pose[:2] == (218,150) else 0
                    self.request.sendall(f"0,{{}},{cmd};".encode())

        class Feedback(socketserver.BaseRequestHandler):
            def handle(self):
                packet = bytearray(1440)
                controller.timer += 1
                struct.pack_into("<H",packet,0,1440)
                struct.pack_into("<Q",packet,8,controller.inputs)
                struct.pack_into("<Q",packet,24,5)
                struct.pack_into("<Q",packet,32,controller.timer)
                struct.pack_into("<Q",packet,48,0x0123456789ABCDEF)
                struct.pack_into("<4d",packet,432,*inverse(controller.pose))
                struct.pack_into("<4d",packet,624,*controller.pose)
                packet[1012] = int(controller.bad_frame)
                try:
                    self.request.sendall(packet[:100])
                    self.request.sendall(packet[100:])
                except OSError:
                    pass
        for handler in (Command, Command, Feedback):
            server = socketserver.ThreadingTCPServer(("127.0.0.1",0),handler)
            server.daemon_threads = True
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval":.02}, daemon=True)
            thread.start()
            self.servers.append(server)

    def close(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()


class DriverTests(unittest.TestCase):
    def test_wire_protocol_motion_vacuum_feedback_and_clock_switch(self):
        controller = LoopbackController()
        hw = Hardware({"host":"127.0.0.1","speedPercent":15,"vacuumDO":9,"releaseDO":10,
                       "whiteClockDI":1,"blackClockDI":2,"pulseSeconds":.05},
                      ports=[s.server_address[1] for s in controller.servers])
        try:
            limit = time.monotonic()+1
            while not hw.frame(require=False)[1] and time.monotonic() < limit:
                time.sleep(.01)
            station = Station(hardware=hw, camera=SimulatedCamera())
            station.reset()
            placed, pressed = [], []
            station.run_move(chess.Board(),chess.Move.from_uci("e2e4"),lambda:placed.append(True))
            station.press_black(lambda:pressed.append(controller.inputs))
            self.assertEqual(placed,[True])
            self.assertEqual(pressed,[2])
            self.assertIn("DOExecute(9,1)",controller.commands)
            self.assertIn("DOExecute(10,0)",controller.commands)
            self.assertIn("Sync()",controller.commands)
            self.assertFalse(any(x.startswith("EnableRobot") for x in controller.commands))
            controller.bad_frame = True
            limit = time.monotonic()+1
            while hw.frame(require=False)[1] and time.monotonic() < limit:
                time.sleep(.01)
            with self.assertRaises(ControllerError):
                hw.frame()
        finally:
            hw.close()
            controller.close()
