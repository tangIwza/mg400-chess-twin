"""Prepare the current checkout and start its local chess simulator."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent


def execute(args):
    subprocess.run([str(arg) for arg in args], cwd=ROOT, check=True)


def digest(files):
    out = hashlib.sha256()
    for file in sorted(files):
        out.update(file.relative_to(ROOT).as_posix().encode())
        out.update(file.read_bytes())
    return out.hexdigest()


def ready(url):
    try:
        with urlopen(url + "/api/state", timeout=.5) as response:
            state = json.load(response)
        return state.get("station", {}).get("mode") == "simulation" and "gameId" in state
    except (OSError, ValueError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Install and build, then exit")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=8020)
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    if not args.prepare and ready(url):
        print("Simulation already running at", url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        return 0
    if sys.version_info < (3,10):
        raise RuntimeError("Install Python 3.10 or newer.")
    node, npm = shutil.which("node"), shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not node or not npm:
        raise RuntimeError("Install Node.js 22.13 or newer, including npm.")
    version = subprocess.check_output([node, "-p", "process.versions.node"], text=True).strip()
    if tuple(map(int, version.split(".")[:2])) < (22,13):
        raise RuntimeError("This project requires Node.js 22.13 or newer.")
    venv = ROOT / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        execute([sys.executable, "-m", "venv", venv])
    runtime = ROOT / "runtime"
    runtime.mkdir(exist_ok=True)
    stamp = runtime / "installed.json"
    try:
        old = json.loads(stamp.read_text())
    except (OSError, ValueError):
        old = {}
    requirements = ROOT / "requirements.txt"
    python_deps = digest([requirements])
    if old.get("python") != python_deps or not (venv / ".chess-installed").exists():
        execute([python, "-m", "pip", "install", "-r", requirements])
        (venv / ".chess-installed").touch()
    dependencies = [ROOT / "package.json", ROOT / "package-lock.json"]
    node_deps = digest(dependencies) + version
    if old.get("node") != node_deps or not (ROOT / "node_modules/.bin/vite").exists():
        execute([npm, "ci", "--no-fund", "--no-audit"])
    sources = [f for folder in ("src", "public") for f in (ROOT/folder).rglob("*") if f.is_file()]
    sources += dependencies + [ROOT/name for name in ("vite.config.ts","tsconfig.json","index.html")]
    web_hash = digest(sources) + node_deps
    if old.get("web") != web_hash or not (ROOT/"dist/index.html").is_file():
        execute([npm, "run", "build"])
    stamp.write_text(json.dumps({"python":python_deps,"node":node_deps,"web":web_hash}))
    if args.prepare:
        return 0
    if not args.no_browser:
        def open_when_ready():
            for _ in range(80):
                if ready(url):
                    webbrowser.open(url)
                    return
                time.sleep(.15)
        threading.Thread(target=open_when_ready, daemon=True).start()
    print("Starting simulation at", url, flush=True)
    return subprocess.call([str(python), "server.py", "--port", str(args.port)], cwd=ROOT)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1)
