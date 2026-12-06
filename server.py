"""Local, single-station chess server. Run python server.py to start the simulator."""
import argparse
import json
import logging
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from game import Conflict, Game
from game_ownership import StationInUse, own_station

ROOT = Path(__file__).resolve().parent
ACTIONS = {"start", "move", "clock", "claim", "retry"}
LOOPBACK_AUTHORITY = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::([0-9]{1,5}))?", re.I)


def local_command(headers, port):
    hosts, origins = headers.get_all("Host", []), headers.get_all("Origin", [])
    if len(hosts) != 1 or len(origins) > 1:
        return False
    host = LOOPBACK_AUTHORITY.fullmatch(hosts[0])
    if not host or int(host[1] or 80) not in (port, 5173):
        return False
    if not origins:
        return True
    # A Vite development proxy may forward either its own Host or the backend's.
    scheme, _, authority = origins[0].partition("://")
    origin = LOOPBACK_AUTHORITY.fullmatch(authority)
    return bool(scheme in ("http", "https") and origin and
                (authority.lower() == hosts[0].lower() or origin[1] == "5173"))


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
        if not local_command(self.headers, self.server.server_port):
            return self._reply(403, {"error": "Station commands require a local application"})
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
    mode = "hardware" if args.hardware else "simulation"
    path = args.state_file or ROOT / "runtime" / (mode + "-game.json")
    host = None
    if args.hardware:
        config = json.loads(args.hardware.read_text(encoding="utf-8-sig"))
        if config.get("commissioned") is not True:
            parser.error("Complete and verify the physical fixture profile before commissioning")
        host = config["host"]
    try:
        with own_station(path, host):
            station = Station.from_hardware(args.hardware) if args.hardware else Station()
            game = None
            try:
                if args.hardware and station.hardware.host != host:
                    raise ValueError("Hardware profile changed during startup")
                game = Game(station, path=path)
                with make_server(("127.0.0.1", args.port), game) as server:
                    print(f"MG400 chess {mode}  http://127.0.0.1:{server.server_port}", flush=True)
                    server.serve_forever()
            finally:
                if game:
                    game.close()
                else:
                    station.close()
    except StationInUse as exc:
        parser.exit(2, str(exc) + "\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
