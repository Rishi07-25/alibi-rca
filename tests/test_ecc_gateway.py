"""Regressions from a second review of the gateway: YAML aliases, masking gaps, BOM, truncation, output paths, the UI."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from typer.testing import CliRunner

from alibi.agent import Options
from alibi.bundle.loader import load_bundle
from alibi.cli import app
from alibi.config import load_config
from alibi.gateway import HttpAdapter, LocalDirAdapter, ReadOnlyGateway, adapter, http_source
from alibi.gateway.masking import Masker
from alibi.ui.server import Dashboard


def _gateway(folder: Path) -> ReadOnlyGateway:
    return ReadOnlyGateway(LocalDirAdapter(folder))


def _bundle(tmp_path: Path, **files: str) -> Path:
    folder = tmp_path / "bundle"
    folder.mkdir()
    for name, text in files.items():
        (folder / name.replace("__", ".")).write_text(text, encoding="utf-8")
    return folder


# --- YAML aliases ----------------------------------------------------------------------------------------
def test_yaml_alias_bomb_is_refused_quickly_and_the_rest_is_loaded(tmp_path: Path) -> None:
    bomb = "a0: &a0 [x,x,x,x,x,x,x,x,x]\n"
    bomb += "".join(f"a{i}: &a{i} [{','.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 10))
    folder = _bundle(tmp_path, alerts__yaml=bomb, app__log="2026-01-01T00:00:00Z ERROR [job] boom\n")
    started = time.monotonic()
    bundle = load_bundle(_gateway(folder), "b")
    assert time.monotonic() - started < 5
    assert any("alerts.yaml" in p and "alias" in p for p in bundle.problems)
    assert len(bundle.logs) == 1


# --- masking ---------------------------------------------------------------------------------------------
PEM_BODY = "MIIEpAIBAAKCAQEA0Z3VS5JJcds3xfnygnbhbJP1"


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ("PGPASSWORD=hunter2x psql -h db", "hunter2x"),
        ("export MYSQLPASSWORD='two words here'", "two words here"),
        ("AccountName=a;AccountKey=Zm9vYmFyYmF6cXV4==;EndpointSuffix=x", "Zm9vYmFyYmF6"),
        ("SharedAccessKey=Zm9vYmFyYmF6cXV4;x=1", "Zm9vYmFyYmF6"),
        ("redis://:pw9@host:6379/0", "pw9"),
        ("postgres://u:p4ss@w0rd@host/db", "w0rd"),
        ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz"),
        ("https://x.blob/c?sv=1&sig=abcDEF123456%2Bxyz%3D&se=2", "abcDEF123456"),
        ("clone with glpat-abcdefghij1234567890 done", "abcdefghij1234567890"),
        ("github_pat_11ABCDEFG0abcdefghij_klmnopqrs", "abcdefghij_klmnop"),
        (f"-----BEGIN RSA PRIVATE KEY-----\n{PEM_BODY}\n{PEM_BODY}\nAbC=", PEM_BODY),
        (f'{{"k": "-----BEGIN PRIVATE KEY-----\\n{PEM_BODY}\\n{PEM_BODY}', PEM_BODY),
        (f"{PEM_BODY}\n{PEM_BODY}\n-----END PRIVATE KEY-----\nnext line", PEM_BODY),
        ("mysql --password hunter2x -e x", "hunter2x"),
        ("tool --db-password=pw9 run", "pw9"),
        ('cli --client-secret "s3cr3t!" go', "s3cr3t!"),
    ],
)
def test_secret_shapes_are_masked(text: str, secret: str) -> None:
    assert secret not in Masker().mask(text)


@pytest.mark.parametrize(
    "text",
    [
        '"update_credential": fn',
        '"update_credential": handlers.update_credential',
        "error: --password is required",
        "docker login --password-stdin registry",
        'psql --password "$DB_PASSWORD"',
        "OLDPWD=/home/app nopassword=true",
        "password: str",
        "-----BEGIN PRIVATE KEY-----\nloaded the key file for job x\n",
    ],
)
def test_ordinary_words_are_not_masked(text: str) -> None:
    assert Masker().mask(text) == text


def test_log_lines_after_a_truncated_key_survive() -> None:
    out = Masker().mask(f"-----BEGIN PRIVATE KEY-----\n{PEM_BODY}\n2026-01-01 ERROR job failed\n")
    assert PEM_BODY not in out and "2026-01-01 ERROR job failed" in out


@pytest.mark.parametrize(
    "unit",
    [
        "password",
        "PGPASSWORD",
        "a://b:",
        "a://:@",
        "--a-",
        "--password ",
        "sig=?",
        "-----BEGIN PRIVATE KEY-----",
        "-----BEGIN PRIVATE KEY-----\n",
        "AAAAAAAAAAAAAAAAAAAA\n",
        "\n ",
        "glpat-",
    ],
)
def test_hostile_text_is_masked_in_linear_time(unit: str) -> None:
    text = unit * (200_000 // len(unit))
    if unit.startswith("\n"):
        text = "-----BEGIN PRIVATE KEY-----" + text
    started = time.process_time()  # processor time, so that a busy machine does not fail it
    Masker().mask(text)
    assert time.process_time() - started < 1.0


@pytest.mark.parametrize(("name", "sep"), [("u.csv", ","), ("u.csv", ";"), ("u.tsv", "\t")])
def test_secret_and_personal_columns_are_masked_for_each_delimiter(tmp_path: Path, name: str, sep: str) -> None:
    rows = [["id", "db_password", "client_secret", "customer_name", "max_tokens"], ["P1", "zz-top", "qq11", "Ravi Kumar", "50"]]
    (tmp_path / name).write_text("".join(sep.join(r) + "\n" for r in rows), encoding="utf-8")
    text = _gateway(tmp_path).read_text(name)
    assert "zz-top" not in text and "qq11" not in text and "Ravi Kumar" not in text
    assert text.splitlines()[1] == sep.join(["P1", "<SECRET_1>", "<SECRET_2>", "<PERSON_1>", "50"])


# --- byte order mark -------------------------------------------------------------------------------------
def test_byte_order_mark_does_not_break_the_first_header(tmp_path: Path) -> None:
    (tmp_path / "users.csv").write_text("\ufeffcustomer_name,id\nRavi Kumar,1\n", encoding="utf-8")
    (tmp_path / "signal.json").write_text('\ufeff{"metric": "m"}', encoding="utf-8")
    gw = _gateway(tmp_path)
    assert "Ravi Kumar" not in gw.read_text("users.csv")
    assert json.loads(gw.read_text("signal.json")) == {"metric": "m"}


# --- truncation ------------------------------------------------------------------------------------------
LONG_LOG = "".join(f"2026-01-01T00:00:{i:02d}Z INFO [job] line {i:02d}\n" for i in range(60))


def _assert_ends_kept(text: str) -> None:
    lines = text.splitlines()
    assert "line 00" in lines[0] and "line 59" in lines[-1] and "line 30" not in text
    assert all(ln.startswith("2026-01-01T") and ln[-7:-2] == "line " for ln in lines)  # no half lines


def test_a_large_file_keeps_its_newest_lines_and_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adapter, "MAX_FILE_BYTES", 600)
    (tmp_path / "app.log").write_text(LONG_LOG, encoding="utf-8")
    gw = _gateway(tmp_path)
    bundle = load_bundle(gw, "b")
    _assert_ends_kept(gw.read_text("app.log"))
    assert any("app.log" in p and "size limit" in p for p in bundle.problems)


class _Source(BaseHTTPRequestHandler):
    index: bytes = b'{"files": ["app.log"]}'

    def log_message(self, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        body = self.index if self.path.endswith("/") else LONG_LOG.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def source() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Source)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/evidence"
    server.shutdown()
    server.server_close()


def test_a_large_file_over_http_keeps_its_newest_lines(source: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_source, "MAX_FILE_BYTES", 600)
    gw = ReadOnlyGateway(HttpAdapter(source))
    _assert_ends_kept(gw.read_text("app.log"))
    assert gw.truncated == ["app.log"]


def test_a_deeply_nested_file_list_is_refused(source: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_Source, "index", b"[" * 200_000)
    with pytest.raises(http_source.SourceUnavailable):
        HttpAdapter(source)


# --- never write into the bundle -------------------------------------------------------------------------
def _files(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def _refused(result: object) -> bool:
    """The message, however the terminal box wraps it."""
    return result.exit_code != 0 and "insidetheevidence" in "".join(result.output.replace("\u2502", " ").split())


@pytest.mark.parametrize("where", [".", "out", "a/../out/deeper", "link", "link/out"])
def test_investigate_refuses_to_write_into_the_bundle(tmp_path: Path, where: str) -> None:
    folder = _bundle(tmp_path, app__log="2026-01-01T00:00:00Z ERROR [job] boom\n")
    (tmp_path / "link").symlink_to(folder, target_is_directory=True)
    out = tmp_path / where if where.startswith("link") else folder / where
    before = _files(folder)
    result = CliRunner().invoke(app, ["investigate", str(folder), "--out", str(out), "--no-llm"])
    assert _refused(result)
    assert _files(folder) == before


def test_ui_refuses_an_output_folder_inside_a_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = _bundle(tmp_path, app__log="x\n")
    monkeypatch.setattr(Dashboard, "serve_forever", lambda self: None)
    args = ["ui", "--bundles", str(tmp_path), "--out", str(folder / "out"), "--port", "0", "--no-browser"]
    result = CliRunner().invoke(app, args)
    assert _refused(result)


# --- the dashboard ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["api/runs", "alert"])
@pytest.mark.parametrize(
    "body", [b"[" * 15_000, b'{"a":' * 3000, b'{"bundle": "b", "description": ' + b"[" * 7000 + b"]" * 7000 + b"}"]
)
def test_deeply_nested_json_gets_400_and_the_server_keeps_working(tmp_path: Path, path: str, body: bytes) -> None:
    folder = _bundle(tmp_path, app__log="x\n")
    dash = Dashboard([folder], tmp_path / "out", Options(config=load_config()))
    threading.Thread(target=dash.serve_forever, daemon=True).start()
    try:
        request = urllib.request.Request(dash.url + path, body, {"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(request, timeout=10)
        # a body that parses is then judged like any other: there is no --source here, so no alert
        assert err.value.code in ((400, 404) if path == "alert" else (400,))
        assert urllib.request.urlopen(dash.url + "api/overview", timeout=10).status == 200
    finally:
        dash.stop()
