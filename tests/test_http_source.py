"""Evidence over HTTP: only GET, only the given address, and a frozen copy while Alibi works."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import load_config
from alibi.gateway import AccessDenied, HttpAdapter
from alibi.gateway.http_source import SourceUnavailable


class Source:
    def __init__(self, answers: dict[str, bytes]) -> None:
        self.answers, self.requests = answers, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self) -> None:
                outer.requests.append((self.command, self.path))
                body = outer.answers.get(self.path)
                moved = body is not None and body.startswith(b"MOVED ")
                self.send_response(302 if moved else 404 if body is None else 200)
                if moved:
                    self.send_header("Location", body[6:].decode())
                self.end_headers()
                self.wfile.write(body or b"")

            do_GET = do_POST = do_PUT = do_DELETE = handle_any

            def log_message(self, *args: object) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


@pytest.fixture
def serve() -> Iterator:
    running: list[Source] = []

    def start(answers: dict[str, bytes]) -> Source:
        running.append(Source(answers))
        return running[-1]

    yield start
    for s in running:
        s.server.shutdown()
        s.server.server_close()


def _bundle(root: Path, prefix: str) -> dict[str, bytes]:
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    return {f"{prefix}/": json.dumps({"files": sorted(files)}).encode()} | {f"{prefix}/{k}": v for k, v in files.items()}


def test_the_same_evidence_gives_the_same_answer_over_http(serve, bundles: Path, tmp_path: Path) -> None:
    source = serve(_bundle(bundles / "running_example", "/evidence/a1") | {"/evidence/": b'{"files": [], "snapshot": "a1"}'})
    adapter = HttpAdapter(f"{source.url}/evidence")
    opts = Options(config=load_config(), provider=None)
    over_http = investigate(adapter, tmp_path / "http", opts)
    local = investigate(bundles / "running_example", tmp_path / "local", opts)
    assert adapter.name == "a1"
    assert over_http.root_cause and local.root_cause
    assert over_http.root_cause.suspect_id == local.root_cause.suspect_id
    assert over_http.confidence["level"] == local.confidence["level"] == "PROVEN"
    assert over_http.reproducibility["bundle_digest"] == local.reproducibility["bundle_digest"]
    assert {method for method, _ in source.requests} == {"GET"}


def test_paths_that_leave_the_evidence_are_refused(serve) -> None:
    names = ["ok.txt", "../secret", "/etc/passwd", "a/../../b", "c\\d"]
    source = serve({"/e/": json.dumps({"files": names}).encode(), "/e/ok.txt": b"fine"})
    adapter = HttpAdapter(f"{source.url}/e")
    files, refused = adapter.list()
    assert files == ["ok.txt"] and len(refused) == 4
    with pytest.raises(AccessDenied):
        adapter.read_bytes("../secret")
    assert all("secret" not in path for _, path in source.requests)


def test_a_redirect_is_not_followed(serve) -> None:
    other = serve({"/x": b"from somewhere else"})
    source = serve({"/e/": b'{"files": ["a.txt"]}', "/e/a.txt": f"MOVED {other.url}/x".encode()})
    with pytest.raises(SourceUnavailable):
        HttpAdapter(f"{source.url}/e").read_bytes("a.txt")
    assert other.requests == []


@pytest.mark.parametrize("answer", [b"not json", b"[]", b'{"files": 3}', b'{"files": [], "snapshot": "../x"}'])
def test_an_answer_that_is_no_list_is_refused(serve, answer: bytes) -> None:
    source = serve({"/e/": answer})
    with pytest.raises(SourceUnavailable):
        HttpAdapter(f"{source.url}/e")


@pytest.mark.parametrize("url", ["file:///etc", "ftp://x/y", "http://me:pw@host/e", "http://host/e?token=1"])
def test_other_addresses_are_refused(url: str) -> None:
    with pytest.raises(ValueError):
        HttpAdapter(url)
