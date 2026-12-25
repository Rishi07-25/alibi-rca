"""Local web server for the dashboard. Standard library only, bound to this computer, no outside requests."""

from __future__ import annotations

import itertools
import json
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from alibi.agent import Options
from alibi.gateway.adapter import LocalDirAdapter
from alibi.gateway.gateway import ReadOnlyGateway
from alibi.ui.session import SentBack, Session

STATIC = Path(__file__).parent / "static"
PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/sans.woff2": ("sans.woff2", "font/woff2"),
    "/mono.woff2": ("mono.woff2", "font/woff2"),
}
OUTPUTS = {
    "report.html": "text/html; charset=utf-8",
    "package.json": "application/json; charset=utf-8",
    "trace.jsonl": "text/plain; charset=utf-8",
    "proposed_fix.patch": "text/plain; charset=utf-8",
    "rollback.patch": "text/plain; charset=utf-8",
}
PAGE_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; img-src data:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
ERROR_LINE = re.compile(r"\b(?:ERROR|CRITICAL|FATAL|SEVERE)\b")
SHOWN_ERRORS = 9
MAX_BODY = 16_000
MAX_DESCRIPTION = 1000
RUN_PATH = re.compile(r"^/(?:api/runs|runs)/([a-z0-9-]+)(?:/([a-z._]+))?$")


class RequestError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


class Dashboard:
    def __init__(self, folders: list[Path], out: Path, opts: Options, port: int = 0, simulated_root: Path | None = None) -> None:
        self.out = Path(out)
        self.opts = opts
        self.bundles = _find_bundles([Path(f) for f in folders])
        self.simulated_root = simulated_root
        self.sessions: dict[str, Session] = {}
        self._numbers = itertools.count(1)
        self._busy = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _handler(self))
        self._httpd.daemon_threads = True

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def serve_forever(self) -> None:
        try:
            self._httpd.serve_forever(poll_interval=0.1)
        finally:
            self._httpd.server_close()

    def stop(self) -> None:
        self._httpd.shutdown()

    # --- what the page asks for --------------------------------------------------------------------------
    def overview(self) -> dict[str, Any]:
        model = self.opts.provider.model if self.opts.provider else None
        return {"model": model, "bundles": [self._describe(name, path) for name, path in self.bundles.items()]}

    def _describe(self, name: str, path: Path) -> dict[str, Any]:
        root = self.simulated_root
        simulated = root is not None and path.is_relative_to(root.resolve())
        return {"id": name, "simulated": simulated, "signal": _peek_signal(path)}

    def preview(self, bundle: str) -> dict[str, Any]:
        """What someone sees before investigating: how much evidence there is, and the log that shouts loudest."""
        if bundle not in self.bundles:
            raise RequestError(HTTPStatus.NOT_FOUND, "no such incident")
        return _preview(self.bundles[bundle])

    def start(self, bundle: Any, description: Any) -> Session:
        if not isinstance(bundle, str) or bundle not in self.bundles:
            raise RequestError(HTTPStatus.NOT_FOUND, "no such incident")
        text = None
        if description is not None:
            text = " ".join(str(description).split())
            if not text:
                raise RequestError(HTTPStatus.BAD_REQUEST, "write a short description first")
            if len(text) > MAX_DESCRIPTION:
                raise RequestError(HTTPStatus.BAD_REQUEST, f"keep the description under {MAX_DESCRIPTION} characters")
        self._take_turn()
        return self._launch(self.bundles[bundle], text)

    def _take_turn(self) -> None:
        if not self._busy.acquire(blocking=False):
            raise RequestError(HTTPStatus.CONFLICT, "an investigation is already running")

    def _launch(self, bundle: Path, description: str | None, sent_back: SentBack | None = None) -> Session:
        """Start a run. The caller holds the turn, and the run gives it back when it ends."""
        run_id = f"run-{next(self._numbers)}"
        session = Session(run_id, bundle, self.out / run_id, self.opts, description, sent_back)
        self.sessions[run_id] = session
        session.start(self._busy.release)
        return session

    def review(self, run_id: str, decision: str, reviewer: str, note: str) -> dict[str, Any]:
        """Record a person's decision. Sending a package back also starts the investigation that answers it."""
        session = self.session(run_id)
        if decision != "request_more_investigation":
            return session.record_review(decision, reviewer, note)
        self._take_turn()
        try:
            review = session.record_review(decision, reviewer, note)
        except Exception:
            self._busy.release()
            raise
        back = SentBack(session.out_dir, review["decided_by"], review["note"])
        return review | {"next_run": self._launch(session.bundle, session.description, back).id}

    def session(self, run_id: str) -> Session:
        if run_id not in self.sessions:
            raise RequestError(HTTPStatus.NOT_FOUND, "no such run")
        return self.sessions[run_id]


def _find_bundles(folders: list[Path]) -> dict[str, Path]:
    """Each folder is either one bundle (it holds files) or a folder of bundles."""
    found: dict[str, Path] = {}
    for folder in (f.resolve() for f in folders):
        has_files = any(p.is_file() and not p.name.startswith(".") for p in folder.iterdir())
        paths = [folder] if has_files else sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))
        for path in paths:
            name, n = path.name, 2
            while name in found:
                name, n = f"{path.name} ({n})", n + 1
            found[name] = path
    return found


def _peek_signal(path: Path) -> dict[str, Any]:
    """A preview for the list, read through the same masking gateway. The agent reads the bundle again itself."""
    try:
        gateway = ReadOnlyGateway(LocalDirAdapter(path))
        names = [f for f in gateway.list_files() if "/" not in f and Path(f).stem.lower() in ("signal", "trigger")]
        if not names:
            return {}
        text = gateway.read_text(names[0])
    except (OSError, ValueError):
        return {}
    try:
        record = json.loads(text)
    except ValueError:
        return {"text": text.strip()[:300]}
    if not isinstance(record, dict):
        return {}
    keys = ("name", "metric", "component", "segment", "value", "threshold", "observed_at", "job", "message")
    return {k: record[k] for k in keys if isinstance(record.get(k), str | int | float)}


def _preview(path: Path) -> dict[str, Any]:
    gateway = ReadOnlyGateway(LocalDirAdapter(path))
    files = gateway.list_files()
    loudest: dict[str, Any] | None = None
    for name in (f for f in files if "log" in f.lower()):
        try:
            errors = [line for line in gateway.read_text(name).splitlines() if ERROR_LINE.search(line)]
        except (OSError, ValueError):
            continue
        if errors and (loudest is None or len(errors) > loudest["count"]):
            loudest = {"file": name, "count": len(errors), "lines": [e[:300] for e in errors[-SHOWN_ERRORS:]]}
    return {"files": len(files), "loudest": loudest}


def _handler(dash: Dashboard) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "alibi"
        sys_version = ""

        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            self._answer(self._get)

        def do_POST(self) -> None:
            self._answer(self._post)

        def _answer(self, action: Any) -> None:
            try:
                self._check_local()
                action()
            except RequestError as exc:
                self._json({"error": str(exc)}, exc.status)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _check_local(self) -> None:
            """Other websites open in the same browser must not be able to read or start runs here."""
            allowed = {f"127.0.0.1:{dash.port}", f"localhost:{dash.port}"}
            if self.headers.get("Host") not in allowed:
                raise RequestError(HTTPStatus.FORBIDDEN, "open the dashboard at its own address")
            origin = self.headers.get("Origin")
            if origin is not None and origin not in {f"http://{host}" for host in allowed}:
                raise RequestError(HTTPStatus.FORBIDDEN, "requests from other pages are refused")

        def _get(self) -> None:
            url = urlsplit(self.path)
            if url.path in PAGES:
                name, kind = PAGES[url.path]
                self._send((STATIC / name).read_bytes(), kind, policy=PAGE_POLICY)
                return
            if url.path == "/api/overview":
                self._json(dash.overview())
                return
            if url.path.startswith("/api/bundles/"):
                self._json(dash.preview(unquote(url.path.removeprefix("/api/bundles/"))))
                return
            match = RUN_PATH.match(url.path)
            if match is None:
                raise RequestError(HTTPStatus.NOT_FOUND, "not found")
            session, name = dash.session(match[1]), match[2]
            if url.path.startswith("/api/") and name is None:
                after = parse_qs(url.query).get("after", ["0"])[0]
                self._json(_progress(session, int(after) if after.isdigit() else 0))
            elif url.path.startswith("/runs/") and name in OUTPUTS and session.has(name):
                self._send((session.out_dir / name).read_bytes(), OUTPUTS[name])
            else:
                raise RequestError(HTTPStatus.NOT_FOUND, "not found")

        def _post(self) -> None:
            body = self._body()
            path = urlsplit(self.path).path
            if path == "/api/runs":
                session = dash.start(body.get("bundle"), body.get("description"))
                self._json({"id": session.id}, HTTPStatus.CREATED)
                return
            match = RUN_PATH.match(path)
            if match is None or not path.startswith("/api/") or match[2] != "review":
                raise RequestError(HTTPStatus.NOT_FOUND, "not found")
            try:
                review = dash.review(
                    match[1], str(body.get("decision", "")), str(body.get("reviewer", "")), str(body.get("note", ""))
                )
            except ValueError as exc:
                raise RequestError(HTTPStatus.BAD_REQUEST, str(exc)) from exc
            self._json(review)

        def _body(self) -> dict[str, Any]:
            if self.headers.get_content_type() != "application/json":
                raise RequestError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "send JSON")
            length = self.headers.get("Content-Length", "")
            if not length.isdigit() or int(length) > MAX_BODY:
                raise RequestError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request too large")
            try:
                body = json.loads(self.rfile.read(int(length)))
            except ValueError as exc:
                raise RequestError(HTTPStatus.BAD_REQUEST, "invalid JSON") from exc
            if not isinstance(body, dict):
                raise RequestError(HTTPStatus.BAD_REQUEST, "send a JSON object")
            return body

        def _json(self, data: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
            self._send(json.dumps(data, default=str).encode(), "application/json; charset=utf-8", status)

        def _send(self, data: bytes, kind: str, status: HTTPStatus = HTTPStatus.OK, policy: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            if policy:
                self.send_header("Content-Security-Policy", policy)
            self.end_headers()
            self.wfile.write(data)

    return Handler


def _progress(session: Session, after: int) -> dict[str, Any]:
    state = session.state  # read before the steps, so "done" always comes with every step
    steps = session.steps(after)
    data: dict[str, Any] = {"state": state, "steps": steps}
    if any(s.get("action") == "verdict" for s in steps):
        data["history"] = session.history()
    if state == "done":
        data |= {"package": session.package, "path": session.path, "review": session.review}
    elif state == "failed":
        data["error"] = session.error
    return data
