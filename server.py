"""Local, single-station chess server. Run python server.py to start the simulator."""
import argparse
import json
import logging
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from game import Conflict, Game

ROOT = Path(__file__).resolve().parent
ACTIONS = {"start", "move", "clock", "claim", "retry"}


class ChessHttp(SimpleHTTPRequestHandler):
    def __init__(self, *args, game, directory, **kwargs):
        self.game = game
        super().__init__(*args, directory=str(directory), **kwargs)

    def log_message(self, message, *args):
        if self.path != "/api/state":
            super().log_message(message, *args)

    def _reply(self, status, value):
        data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/state":
            self._reply(200, self.game.snapshot())
        elif path.startswith("/api/"):
            self._reply(404, {"error": "Unknown API route"})
        else:
            super().do_GET()

    def list_directory(self, path):
        self.send_error(404)
        return None

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in {"/api/" + action for action in ACTIONS}:
            return self._reply(404, {"error": "Unknown API route"})
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            return self._reply(403, {"error": "Cross-origin station command"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a small JSON object")
            body = json.loads(self.rfile.read(size))
            result = self.game.dispatch(path.rsplit("/", 1)[1], body)
        except Conflict as exc:
            return self._reply(409, {"error": str(exc)})
        except (ValueError, UnicodeDecodeError) as exc:
            return self._reply(400, {"error": str(exc)})
        except Exception:
            logging.exception("Station command failed")
            return self._reply(503, {"error": "สถานียังไม่พร้อม กรุณาตรวจสถานะอุปกรณ์"})
        self._reply(200, result)


def make_server(address, game, dist=None):
    handler = partial(ChessHttp, game=game, directory=dist or ROOT / "dist")
    return ThreadingHTTPServer(address, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8020)
    parser.add_argument("--state-file", type=Path)
    parser.add_argument("--hardware", type=Path, metavar="CALIBRATION_JSON")
    args = parser.parse_args()
    from robot import Station
    station = Station.from_hardware(args.hardware) if args.hardware else Station()
    mode = "hardware" if args.hardware else "simulation"
    path = args.state_file or ROOT / "runtime" / (mode + "-game.json")
    game = Game(station, path=path)
    try:
        with make_server(("127.0.0.1", args.port), game) as server:
            print(f"MG400 chess {mode}  http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        game.close()


if __name__ == "__main__":
    main()
