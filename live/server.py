"""The platform's web server: a page for the person who breaks things, and the read-only evidence address for Alibi."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from collections.abc import Callable
from http import HTTPStatus
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from alibi.config import REPO_ROOT
from live.faults import FAULTS, noise, repair_outside
from live.platform import ALERT_BELOW, HUBS, STEPS, Platform, utc

STATIC = Path(__file__).parent / "static"
FONTS = REPO_ROOT / "alibi" / "ui" / "static"
PAGES = {
    "/": (STATIC / "index.html", "text/html; charset=utf-8"),
    "/page.js": (STATIC / "page.js", "text/javascript; charset=utf-8"),
    "/page.css": (STATIC / "page.css", "text/css; charset=utf-8"),
    "/sans.woff2": (FONTS / "sans.woff2", "font/woff2"),
    "/mono.woff2": (FONTS / "mono.woff2", "font/woff2"),
}
POLICY = "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; img-src data:"
EDITABLE = (*STEPS, "config/pipeline.yaml")
EVIDENCE = re.compile(r"^/evidence/(?:(alert-[0-9-]+)/(.*))?$")
MAX_BODY = 64_000
SHOWN_HOURS = 36


class Live:
    def __init__(self, platform: Platform, port: int, pace: float, alert_to: str | None) -> None:
        self.platform, self.pace, self.alert_to = platform, pace, alert_to
        self.reads = 0
        self.refused_writes = 0
        self.told: str | None = None  # whether the last alert reached Alibi
        self.problem: str | None = None
        self._stop = threading.Event()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _handler(self))
        self._httpd.daemon_threads = True

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def serve_forever(self) -> None:
        threading.Thread(target=self._run, name="platform", daemon=True).start()
        try:
            self._httpd.serve_forever(poll_interval=0.1)
        finally:
            self._stop.set()
            self._httpd.server_close()

    def stop(self) -> None:
        self._httpd.shutdown()

    def _run(self) -> None:
        while not self._stop.wait(self.pace):
            self.step()

    def step(self) -> None:
        before = len(self.platform.alerts)
        try:
            self.platform.tick()
            self.problem = None
        except Exception as exc:  # a judge's edit must not stop the clock
            self.problem = f"{type(exc).__name__}: {exc}"[:300]
        if len(self.platform.alerts) > before:
            self._send_alert(self.platform.alerts[-1].body)

    def _send_alert(self, body: dict[str, Any]) -> None:
        if self.alert_to is None:
            self.told = "no receiver was set with --alert-to"
            return
        request = urllib.request.Request(
            self.alert_to, json.dumps(body).encode(), {"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5):
                self.told = "sent"
        except (OSError, ValueError, HTTPException) as exc:
            self.told = f"not delivered: {exc}"

    # --- for the page -----------------------------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        p = self.platform
        with p.lock:
            hours = sorted({m[0] for m in p.metrics})[-SHOWN_HOURS:]
            rates = {(m[0], m[3]): m[4] for m in p.metrics if m[1] == "on_time_rate" and m[0] >= hours[0]}
            alert = p.alerts[-1] if p.alerts else None
            errors = [r for rows in p.logs.values() for r in rows[-60:] if r["severity"] == "ERROR"]
            try:
                log = p.git("log", "-6", "--format=%h%x09%an%x09%s").splitlines()
            except RuntimeError:
                log = []  # the page has to stay up, so that "put everything back" can still be pressed
            return {
                "now": utc(p.now),
                "pace": self.pace,
                "alert_below": ALERT_BELOW,
                "hours": [utc(h) for h in hours],
                "hubs": [{"id": h, "name": n, "values": [rates.get((x, h)) for x in hours]} for h, n in HUBS.items()],
                "alert": alert
                and {
                    "name": alert.name,
                    "text": alert.body["alerts"][0]["annotations"]["summary"],
                    "at": utc(alert.raised),
                    "recovered": alert.recovered and utc(alert.recovered),
                    "told": self.told,
                },
                "commits": [dict(zip(("id", "author", "summary"), c.split("\t", 2), strict=True)) for c in log],
                "errors": sorted(errors, key=lambda r: r["timestamp"])[-5:],
                "noise": p.outside.throttled_hub is not None,
                "faults": [{"id": f.id, "title": f.title, "detail": f.detail} for f in FAULTS.values()],
                "repo": str(p.repo),
                "alibi": self.alert_to and self.alert_to.removesuffix("/alert"),
                "reads": self.reads,
                "refused_writes": self.refused_writes,
                "problem": self.problem,
            }

    def act(self, name: str, body: dict[str, Any]) -> dict[str, Any]:
        p = self.platform
        with p.lock:
            if name == "break" and isinstance(body.get("fault"), str) and body["fault"] in FAULTS:
                if p.open_alert:
                    raise ValueError("something is broken already; put everything back and wait for the next run")
                p.commit_edits()  # a repair that nobody has committed yet must not end up in the next commit
                fault = FAULTS[body["fault"]]
                fault.cause(p)
                return {"done": f"{fault.title}: done. The next run will show it."}
            if name == "noise":
                noise(p, bool(body.get("on")))
                return {"done": "Harmless errors are on." if body.get("on") else "Harmless errors are off."}
            if name == "restore":
                done = repair_outside(p)
                done += p.put_back()
                return {"done": f"Repaired: {'; '.join(done)}." if done else "Nothing was broken."}
            if name == "edit" and body.get("path") in EDITABLE and isinstance(body.get("text"), str):
                data = body["text"].encode()  # refuses unusable text before the file is touched
                p.clear_way(body["path"])
                target = p.repo / body["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                return {"done": f"Saved {body['path']}. The next run uses it."}
        raise ValueError("unknown action")


def _handler(live: Live) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "parcels", ""

        timeout = 30  # a request that never finishes its body must not keep a thread

        def log_message(self, *args: Any) -> None:
            pass

        def _answer(self, work: Callable[[], None]) -> None:
            """Every request gets a reply, even one that fails."""
            try:
                work()
            except FileNotFoundError:
                self._json({"error": "file not found"}, HTTPStatus.NOT_FOUND)
            except (ValueError, RuntimeError) as exc:
                self._json({"error": str(exc)[:300]}, HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._json({"error": f"the platform could not do that ({type(exc).__name__})"}, HTTPStatus.INTERNAL_SERVER_ERROR)

        def _local(self) -> bool:
            """Other websites open in the same browser must not be able to use this page's actions."""
            allowed = {f"127.0.0.1:{live.port}", f"localhost:{live.port}"}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") in allowed and (origin is None or origin in {f"http://{h}" for h in allowed}):
                return True
            self._json({"error": "refused"}, HTTPStatus.FORBIDDEN)
            return False

        def do_GET(self) -> None:
            self._answer(self._get)

        def do_POST(self) -> None:
            self._answer(self._post)

        def _get(self) -> None:
            path = urlsplit(self.path).path
            if not self._local():
                return
            if path in PAGES:
                file, kind = PAGES[path]
                self._send(file.read_bytes(), kind)
            elif path == "/api/state":
                self._json(live.state())
            elif path.startswith("/api/files/") and path.removeprefix("/api/files/") in EDITABLE:
                self._send(live.platform.read(path.removeprefix("/api/files/")).encode(), "text/plain; charset=utf-8")
            elif match := EVIDENCE.match(path):
                self._evidence(match[1], unquote(match[2] or ""))
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def _evidence(self, name: str | None, file: str) -> None:
            alerts = live.platform.alerts
            alert = next((a for a in alerts if a.name == name), None) if name else (alerts[-1] if alerts else None)
            if alert is None or (file and file not in alert.evidence):
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            live.reads += 1
            if file:
                self._send(alert.evidence[file], "application/octet-stream")
            else:
                listing = {"files": sorted(alert.evidence), "simulated": True}
                self._json(listing if name else listing | {"snapshot": alert.name})

        def _post(self) -> None:
            path = urlsplit(self.path).path
            if path.startswith("/evidence"):
                self._refuse()
                return
            length = self.headers.get("Content-Length", "")
            if not self._local():
                return
            if self.headers.get_content_type() != "application/json" or not length.isdigit() or int(length) > MAX_BODY:
                self._json({"error": "send a short JSON object"}, HTTPStatus.BAD_REQUEST)
                return
            body = json.loads(self.rfile.read(int(length)))
            self._json(live.act(path.removeprefix("/api/"), body if isinstance(body, dict) else {}))

        def _refuse(self) -> None:
            live.refused_writes += 1
            self.close_connection = True
            self._json({"error": "evidence can only be read"}, HTTPStatus.METHOD_NOT_ALLOWED)

        do_PUT = do_PATCH = do_DELETE = _refuse

        def _json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
            self._send(json.dumps(data).encode(), "application/json; charset=utf-8", status)

        def _send(self, data: bytes, kind: str, status: HTTPStatus = HTTPStatus.OK) -> None:
            try:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy", POLICY)
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


def wait_until_ready(url: str, seconds: float = 30) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with opener.open(url, timeout=2):
                return True
        except OSError:
            time.sleep(0.2)
    return False
