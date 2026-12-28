"""Local web server for the dashboard. Standard library only, bound to this computer, no outside requests."""

from __future__ import annotations

import itertools
import json
import re
import threading
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from alibi.agent import Options
from alibi.bundle.loader import load_bundle
from alibi.gateway import HttpAdapter, LocalDirAdapter, SourceAdapter
from alibi.gateway.gateway import ReadOnlyGateway
from alibi.timeutil import iso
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
    def __init__(
        self,
        folders: list[Path],
        out: Path,
        opts: Options,
        port: int = 0,
        simulated_root: Path | None = None,
        source: str | None = None,
        on_event: Callable[[str, Session | str], None] | None = None,
    ) -> None:
        self.out = Path(out)
        self.opts = opts
        self.bundles: dict[str, Path | SourceAdapter] = dict(find_bundles([Path(f) for f in folders]))
        self.source = source  # where evidence is read when an alert comes in; only the command line can set it
        self.on_event = on_event or (lambda what, about: None)
        self._live_signals: dict[str, dict[str, Any]] = {}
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
        live = {
            s.bundle.name: s.id for s in list(self.sessions.values()) if not isinstance(s.bundle, Path) and s.sent_back is None
        }
        bundles = [self._describe(name, path) for name, path in list(self.bundles.items())]
        return {"model": model, "watching": self.source is not None, "bundles": bundles, "live_runs": live}

    def _describe(self, name: str, path: Path | SourceAdapter) -> dict[str, Any]:
        if not isinstance(path, Path):
            return {
                "id": name,
                "simulated": getattr(path, "simulated", False),
                "live": True,
                "signal": self._live_signals.get(name, {}),
            }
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
            if not isinstance(self.bundles[bundle], Path):
                raise RequestError(HTTPStatus.BAD_REQUEST, "a description needs evidence in a folder")
            if len(text) > MAX_DESCRIPTION:
                raise RequestError(HTTPStatus.BAD_REQUEST, f"keep the description under {MAX_DESCRIPTION} characters")
        self._take_turn()
        return self._launch(self.bundles[bundle], text)

    def _take_turn(self) -> None:
        if not self._busy.acquire(blocking=False):
            raise RequestError(HTTPStatus.CONFLICT, "an investigation is already running")

    def alert(self) -> None:
        """An alert says that now is the time to look. What to look at, and where, never comes from the alert."""
        if self.source is None:
            raise RequestError(HTTPStatus.NOT_FOUND, "this dashboard was started without --source")
        threading.Thread(target=self._answer_alert, args=(self.source,), name="alibi-alert", daemon=True).start()

    def _answer_alert(self, url: str) -> None:
        self._busy.acquire()  # one investigation at a time; the next alert waits for its turn
        launched = False
        try:
            adapter = HttpAdapter(url)
            if adapter.name in self.bundles:  # alert managers repeat themselves
                return
            signal = load_bundle(ReadOnlyGateway(adapter), adapter.name).signal
            if signal:
                shown = ("name", "metric", "component", "segment", "value", "message")
                found = {k: getattr(signal, k) for k in shown if getattr(signal, k)}
                self._live_signals[adapter.name] = found | {"observed_at": iso(signal.observed_at) or ""}
            self.bundles[adapter.name] = adapter
            self.on_event("alert", adapter.name)
            self._launch(adapter, None)
            launched = True
        except Exception as exc:  # whatever went wrong, later alerts must still get their turn
            self.on_event("problem", f"{type(exc).__name__}: {exc}")
        finally:
            if not launched:  # a started run gives the turn back itself
                self._busy.release()

    def _launch(self, bundle: Path | SourceAdapter, description: str | None, sent_back: SentBack | None = None) -> Session:
        """Start a run. The caller holds the turn, and the run gives it back when it ends."""
        run_id = f"run-{next(self._numbers)}"
        session = Session(run_id, bundle, self.out / run_id, self.opts, description, sent_back)
        self.sessions[run_id] = session

        def finished() -> None:
            self._busy.release()
            self.on_event("done", session)

        session.start(finished)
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


def find_bundles(folders: list[Path]) -> dict[str, Path]:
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
    except (ValueError, RecursionError):
        return {"text": text.strip()[:300]}
    if not isinstance(record, dict):
        return {}
    keys = ("name", "metric", "component", "segment", "value", "threshold", "observed_at", "job", "message")
    return {k: record[k] for k in keys if isinstance(record.get(k), str | int | float)}


def _preview(path: Path | SourceAdapter) -> dict[str, Any]:
    gateway = ReadOnlyGateway(LocalDirAdapter(path) if isinstance(path, Path) else path)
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
            except RecursionError:  # a body nested too deeply to read or to print
                self._json({"error": "the request is nested too deeply"}, HTTPStatus.BAD_REQUEST)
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
                if not isinstance(body.get("description") or "", str) or not isinstance(body.get("bundle") or "", str):
                    raise RequestError(HTTPStatus.BAD_REQUEST, "bundle and description have to be text")
                session = dash.start(body.get("bundle"), body.get("description"))
                self._json({"id": session.id}, HTTPStatus.CREATED)
                return
            if path == "/alert":
                dash.alert()
                self._json({"status": "accepted"}, HTTPStatus.ACCEPTED)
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
