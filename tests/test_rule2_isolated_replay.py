"""Rule 2: replay runs only in a local sandbox on copied data; bundle SQL cannot reach files or settings."""

from __future__ import annotations

from pathlib import Path

import pytest

from alibi.config import ReplayConfig
from alibi.replay.sandbox import ReplayState, SandboxError, check_sql, run_metric

CSV = "id,v\n1,10\n2,20\n"


def _state(sql: str) -> ReplayState:
    return ReplayState(sql={"p.sql": sql}, config={}, tables={"t": CSV}, pipeline=("p.sql",))


def test_sandbox_computes_metric() -> None:
    assert run_metric(_state("CREATE TABLE s AS SELECT SUM(v) AS x FROM t;"), "SELECT x FROM s", ReplayConfig()) == 30.0


@pytest.mark.parametrize(
    "sql",
    [
        "ATTACH 'evil.db' AS e;",
        "COPY t TO 'stolen.csv';",
        "INSTALL httpfs;",
        "LOAD httpfs;",
        "SET enable_external_access = true;",
        "EXPORT DATABASE 'dump';",
        "CALL pragma_version();",
    ],
)
def test_disallowed_statements_rejected_before_running(sql: str) -> None:
    with pytest.raises(SandboxError):
        check_sql(sql)
    with pytest.raises(SandboxError):
        run_metric(_state(sql), "SELECT 1", ReplayConfig())


def test_file_reads_blocked_after_lockdown(tmp_path: Path) -> None:
    secret = tmp_path / "secret.csv"
    secret.write_text("k\nleaked\n")
    sql = f"CREATE TABLE s AS SELECT * FROM read_csv('{secret}');"
    with pytest.raises(SandboxError, match="disabled|Permission"):
        run_metric(_state(sql), "SELECT COUNT(*) FROM s", ReplayConfig())


def test_runaway_query_is_interrupted() -> None:
    sql = "CREATE TABLE s AS SELECT COUNT(*) AS x FROM range(100000000000) a;"
    with pytest.raises(SandboxError):
        run_metric(_state(sql), "SELECT x FROM s", ReplayConfig(statement_timeout_seconds=0.5))


def test_invalid_table_names_rejected() -> None:
    bad = ReplayState(sql={"p.sql": "SELECT 1"}, config={}, tables={"t; DROP": CSV}, pipeline=("p.sql",))
    with pytest.raises(SandboxError):
        run_metric(bad, "SELECT 1", ReplayConfig())


def test_no_python_or_shell_execution_paths() -> None:
    root = Path(__file__).resolve().parents[1] / "alibi"
    banned = ("subprocess", "os.system", "exec(", "eval(", "importlib.import_module", "runpy", "pickle")
    for py in root.rglob("*.py"):
        text = py.read_text()
        for b in banned:
            assert b not in text, f"{b} found in {py}"
