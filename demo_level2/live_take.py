"""One real take of the live platform in Chrome: a fault, the alert, Alibi's answer, the patch, the recovery.

python live_take.py REPO                 records on the Mac (needs geometry.json of the Terminal take, l1.wav to l4.wav)
python live_take.py REPO --shots DIR     rehearsal without recording: saves a picture at each step instead

The buttons are pressed with real mouse events over Chrome's debugging port, in a throwaway profile. Nothing on the page
is edited. The patch is applied with `git apply`, exactly the command in docs/DEMO.md.
"""

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

HERE, REPO = Path(__file__).resolve().parent, Path(sys.argv[1]).resolve()
SHOTS = Path(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[2] == "--shots" else None
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
FFMPEG = os.environ.get("FFMPEG", "/opt/homebrew/bin/ffmpeg")
PAGE, ALIBI = "http://127.0.0.1:8800/", "http://127.0.0.1:8765/"
WIDTH = 1280  # how many page pixels fit across the window
FAULT = 3  # which button: "Flip the on-time rule"


class Tab:
    """The few parts of Chrome's debugging protocol that a click and a scroll need."""

    def __init__(self, port: int) -> None:
        for _ in range(100):
            try:
                pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                url = next(p["webSocketDebuggerUrl"] for p in pages if p["type"] == "page")
                break
            except (OSError, StopIteration):
                time.sleep(0.1)
        path = "/" + url.split("/", 3)[3]
        self.s = socket.create_connection(("127.0.0.1", port))
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(
            f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        self.f, self.n = self.s.makefile("rb"), 0
        while self.f.readline().strip():
            pass

    def __call__(self, method: str, **params: object) -> dict:
        self.n += 1
        data = json.dumps({"id": self.n, "method": method, "params": params}).encode()
        size = bytes([0x80 | len(data)]) if len(data) < 126 else b"\xfe" + struct.pack(">H", len(data))
        mask = os.urandom(4)
        self.s.sendall(b"\x81" + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
        while True:
            message = b""
            while True:
                head, size = self.f.read(2)
                size &= 127
                size = struct.unpack(">H", self.f.read(2))[0] if size == 126 else size
                size = struct.unpack(">Q", self.f.read(8))[0] if size == 127 else size
                message += self.f.read(size)
                if head & 0x80:
                    break
            if head & 15 == 1 and (reply := json.loads(message)).get("id") == self.n:
                return reply.get("result", {})

    def js(self, code: str) -> object:
        return self("Runtime.evaluate", expression=code, returnByValue=True).get("result", {}).get("value")

    def press(self, selector: str) -> None:
        x, y = self.js(f"(()=>{{const r=document.querySelector({selector!r}).getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}})()")
        self("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        time.sleep(0.7)
        for kind in ("mousePressed", "mouseReleased"):
            self("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
            time.sleep(0.15)

    def show(self, selector: str, gap: int = 24) -> None:
        self.js(
            f"(()=>{{const e=document.querySelector({selector!r});"
            f"scrollTo({{top:e?e.getBoundingClientRect().top+scrollY-{gap}:0,behavior:'smooth'}})}})()"
        )


def seconds(name: str) -> float:
    with wave.open(str(HERE / f"{name}.wav")) as w:
        return w.getnframes() / w.getframerate() + 0.5


def state() -> dict:
    return json.load(urllib.request.urlopen(PAGE + "api/state"))


def alert_is_open() -> bool:
    alert = state()["alert"]
    return bool(alert) and not alert["recovered"]


def until(test, limit: float) -> None:
    end = time.time() + limit
    while not test():
        if time.time() > end:
            raise SystemExit("nothing happened in time; take again")
        time.sleep(0.1)


g = json.loads((HERE / "geometry.json").read_text())
X, Y, W, H = g["x"], g["y"], g["w"], g["h"]
py = str(REPO / ".venv/bin/python")
for old in ("out/watch", "out/live"):  # practice runs of this same demo, ignored by git
    shutil.rmtree(REPO / old, ignore_errors=True)
quiet = {"cwd": REPO, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
profile = tempfile.mkdtemp(prefix="alibi-demo-")
jobs = [
    subprocess.Popen([str(REPO / ".venv/bin/alibi"), "watch", "--source", PAGE + "evidence", "--no-browser"], **quiet),
    subprocess.Popen([py, "-m", "live", "--no-browser"], **quiet),
]
times: dict[str, float] = {}
try:

    def up() -> bool:
        try:
            return bool(state()) and bool(urllib.request.urlopen(ALIBI))
        except OSError:
            return False

    until(up, 60)
    extra = ["--headless=new", "--no-sandbox"] if SHOTS else []
    jobs.append(
        subprocess.Popen(
            [CHROME, f"--user-data-dir={profile}", "--remote-debugging-port=9333", "--no-first-run", "--disable-features=Translate",
             "--no-default-browser-check", f"--window-position={X},{Y - 28}", f"--window-size={W},{H + 28}", f"--app={PAGE}", *extra],
            **quiet,
        )
    )  # fmt: skip
    tab = Tab(9333)
    time.sleep(2)  # the window manager (Stage Manager) may move or narrow the window: film where it really is
    sx, sy, ow, oh, iw, ih = tab.js("[screenX,screenY,outerWidth,outerHeight,innerWidth,innerHeight]")
    X, Y, W, H = sx, sy + oh - ih, iw, ih
    (HERE / "live_geometry.json").write_text(json.dumps({"x": X, "y": Y, "w": W, "h": H}))
    inner = tab.js("[innerWidth,innerHeight]")
    fit = inner[0] / WIDTH
    zoom = f"document.documentElement.style.zoom={fit}"
    tab("Page.enable")
    tab("Page.addScriptToEvaluateOnNewDocument", source=f"addEventListener('DOMContentLoaded',()=>{{{zoom}}})")
    tab.js(zoom)
    time.sleep(6)
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
    else:
        crop = f"crop={W * 2}:{H * 2}:{X * 2}:{Y * 2},format=yuv420p"
        film = subprocess.Popen(
            [FFMPEG, "-loglevel", "error", "-y", "-f", "avfoundation", "-capture_cursor", "0", "-framerate", "30", "-i",
             "Capture screen 0:none", "-vf", crop, "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", str(HERE / "live_take.mov")],
            stdin=subprocess.PIPE,
        )  # fmt: skip
        time.sleep(2.5)

    def mark(name: str) -> None:
        times[name] = time.time()
        if SHOTS:
            time.sleep(0.8)
            (SHOTS / f"{len(times):02}_{name}.png").write_bytes(base64.b64decode(tab("Page.captureScreenshot")["data"]))

    def wait_for(name: str) -> None:
        time.sleep(max(0.0, times[name] + seconds(name) - time.time()))

    mark("l1")
    time.sleep(seconds("l1") * 0.55)
    tab.show("#faults", 90)
    wait_for("l1")
    mark("l2")
    time.sleep(1.0)
    tab.press(f"#faults li:nth-child({FAULT}) button")
    mark("pressed")
    until(alert_is_open, 30)
    mark("alert")
    tab.show("body", 0)
    wait_for("l2")
    until(lambda: (REPO / "out/watch/run-1/package.json").exists() or list((REPO / "out/watch").glob("*/package.json")), 60)
    mark("answered")
    time.sleep(1.0)
    run = sorted((REPO / "out/watch").glob("*/package.json"))[-1].parent
    tab("Page.navigate", url=state()["alibi"] or ALIBI)
    time.sleep(1.5)
    mark("l3")
    tab.js("window.scrollTo(0,0)")
    time.sleep(seconds("l3") * 0.45)
    tab.js("(()=>{const e=[...document.querySelectorAll('h2,h3')].find(e=>/fix|recommend/i.test(e.textContent)&&e.offsetHeight);"
           "e&&scrollTo({top:e.getBoundingClientRect().top+scrollY-24,behavior:'smooth'})})()")  # fmt: skip
    time.sleep(1.2)
    mark("fix")
    wait_for("l3")
    tab("Page.navigate", url=PAGE)
    time.sleep(0.8)
    mark("l4")
    subprocess.run(["git", "-C", str(REPO / "out/live/repo"), "apply", str(run / "proposed_fix.patch")], check=True)
    mark("patched")
    until(lambda: not alert_is_open(), 30)
    mark("healthy")
    wait_for("l4")
    mark("end")
    if not SHOTS:
        time.sleep(1)
        film.communicate(b"q", timeout=30)
    package = json.loads((run / "package.json").read_text())
    print(package["root_cause"]["summary"], package["confidence"]["level"], "refused writes", state().get("writes"))
finally:
    for job in reversed(jobs):
        job.terminate()
        job.wait()
    shutil.rmtree(profile, ignore_errors=True)
start = times["l1"]
(HERE / "live_log.json").write_text(json.dumps({k: round(v - start, 2) for k, v in times.items()}, indent=1))
print((HERE / "live_log.json").read_text())
