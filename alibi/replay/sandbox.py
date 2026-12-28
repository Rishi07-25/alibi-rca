"""DuckDB replay sandbox. Bundle SQL is untrusted, so it runs only here and only under these restrictions:

* in-memory database, one thread, memory limit;
* input tables are copied to a fresh temporary directory and loaded *before* lockdown;
* secrets are never persisted, and anything DuckDB spills stays in that directory, up to a size cap;
* then external access is disabled and the configuration locked, so SQL cannot read or write files,
  attach databases, install extensions or change settings;
* each statement is checked against an allowlist of statement types (and of things CREATE may make) before it runs;
* results are read in small batches and only as many rows are kept as the caller needs;
* every statement has a time limit enforced by interrupting the connection.

No Python or shell from a bundle is ever executed.
"""

from __future__ import annotations

import re
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from alibi.config import ReplayConfig

ALLOWED_STATEMENTS = frozenset(
    {
        duckdb.StatementType.SELECT,
        duckdb.StatementType.CREATE,
        duckdb.StatementType.INSERT,
        duckdb.StatementType.UPDATE,
        duckdb.StatementType.DELETE,
        duckdb.StatementType.DROP,
    }
)
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
# What CREATE may make. An allowlist, so that CREATE SECRET and anything unforeseen is refused.
_GAP = r"(?:\s|--[^\n\r]*[\n\r]|/\*(?:[^*]|\*(?!/))*\*/)"
_CREATE_ALLOWED = re.compile(
    rf"(?i){_GAP}*create{_GAP}+(?:or{_GAP}+replace{_GAP}+)?(?:(?:temporary|temp){_GAP}+)?(?:recursive{_GAP}+)?"
    rf"(?:unique{_GAP}+)?(?:table|view|macro|function|sequence|schema|type|index)\b"
)
MAX_SPILL = "1GB"
FETCH_BATCH = 2048


class OutOfTime(Exception):
    """The investigation's time budget ran out before or during a replay run."""


class SandboxError(Exception):
    pass


@dataclass(frozen=True)
class ReplayState:
    """One version of the pipeline: SQL files by name, config values, input tables as CSV text."""

    sql: dict[str, str]
    config: dict[str, str]
    tables: dict[str, str]
    pipeline: tuple[str, ...] = field(default=())
    same_error: str | None = None  # production's error: the value is then 0 when a step stops with it, and 1 when all run
    config_table: str = "alibi_config"  # the table the pipeline's SQL reads its settings from


def check_sql(sql: str) -> None:
    try:
        statements = duckdb.extract_statements(sql)
    except duckdb.Error as exc:
        raise SandboxError(f"SQL does not parse: {exc}") from exc
    for st in statements:
        if st.type not in ALLOWED_STATEMENTS:
            raise SandboxError(f"statement type {st.type.name} is not allowed in replay")
        # DuckDB's own expansion of PIVOT yields a CREATE with no text; every written statement has its text
        if st.type == duckdb.StatementType.CREATE and st.query and not _CREATE_ALLOWED.match(st.query):
            raise SandboxError("this kind of CREATE statement is not allowed in replay")


def run_metric(state: ReplayState, metric_query: str, cfg: ReplayConfig, deadline: float | None = None) -> float:
    """Build the pipeline from ``state`` in a fresh sandbox and return the single metric value."""
    if state.same_error:
        return run_snapshot(state, metric_query, cfg, deadline).value
    return run_queries(state, {"value": metric_query}, cfg, deadline)["value"]


def run_queries(
    state: ReplayState, queries: dict[str, str], cfg: ReplayConfig, deadline: float | None = None
) -> dict[str, float]:
    """Build the pipeline once, then evaluate each query (first column of first row) as a number.

    ``deadline`` is a time.monotonic() value; each statement's timeout is cut so no run outlives it."""
    with _pipeline(state, list(queries.values()), cfg, deadline) as con:
        return {key: _number(_timed(con, q, _limit(cfg, deadline), deadline, keep=1), key) for key, q in queries.items()}


@dataclass(frozen=True)
class Snapshot:
    """What one version of the pipeline produced: the metric, and every table it built as a bag of rows."""

    value: float
    tables: dict[str, Counter]
    skipped: tuple[str, ...] = ()  # tables too large to compare row by row


def run_snapshot(state: ReplayState, metric_query: str, cfg: ReplayConfig, deadline: float | None = None) -> Snapshot:
    """Build the pipeline and return the metric with the contents of each table the pipeline created."""
    try:
        return _snapshot(state, metric_query, cfg, deadline)
    except SandboxError as exc:
        if state.same_error and is_same_error(state.same_error, str(exc)):
            return Snapshot(0.0, {})
        raise


_PREFIX = re.compile(r"^sql (?:failed|does not parse):")


def is_same_error(production: str, sandbox: str) -> bool:
    a, b = (re.sub(r"[^a-z0-9]+", "", _PREFIX.sub("", text.lower())) for text in (production, sandbox))
    return min(len(a), len(b)) >= 15 and (a in b or b in a)


def _snapshot(state: ReplayState, metric_query: str, cfg: ReplayConfig, deadline: float | None) -> Snapshot:
    with _pipeline(state, [metric_query], cfg, deadline) as con:
        value = 1.0
        if not state.same_error:
            value = _number(_timed(con, metric_query, _limit(cfg, deadline), deadline, keep=1), "value")
        names = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables ORDER BY 1").fetchall()]
        tables, skipped = {}, []
        for name in names:
            if name in state.tables or name == state.config_table:
                continue
            quoted = '"' + name.replace('"', '""') + '"'
            count = _timed(con, f"SELECT COUNT(*) FROM {quoted}", _limit(cfg, deadline), deadline, keep=1)
            if count[0][0] > cfg.max_compared_rows:
                skipped.append(name)
                continue
            rows = _timed(con, f"SELECT * FROM {quoted}", _limit(cfg, deadline), deadline, keep=cfg.max_compared_rows)
            tables[name] = Counter(rows)
    return Snapshot(value, tables, tuple(skipped))


@contextmanager
def _pipeline(
    state: ReplayState, queries: list[str], cfg: ReplayConfig, deadline: float | None
) -> Iterator[duckdb.DuckDBPyConnection]:
    for name in (*state.tables, state.config_table):
        if not _IDENT.match(name):
            raise SandboxError(f"invalid table name: {name!r}")
    missing = [n for n in state.pipeline if n not in state.sql]
    if missing:
        raise SandboxError(f"pipeline SQL missing: {missing}")
    for text in [*(state.sql[n] for n in state.pipeline), *queries]:
        check_sql(text)
    with tempfile.TemporaryDirectory(prefix="alibi-replay-") as tmp:
        con = duckdb.connect(
            ":memory:",
            config={
                "memory_limit": cfg.memory_limit,
                "threads": 1,
                "allow_persistent_secrets": False,
                "secret_directory": str(Path(tmp) / "secrets"),
                "temp_directory": str(Path(tmp) / "spill"),
                "max_temp_directory_size": MAX_SPILL,
            },
        )
        try:
            for name, csv_text in state.tables.items():
                path = Path(tmp) / f"{name}.csv"
                path.write_text(csv_text, encoding="utf-8")
                con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM read_csv(?, header=true, sample_size=-1)', [str(path)])
            con.execute(f'CREATE TABLE "{state.config_table}" (key VARCHAR, value VARCHAR)')
            if state.config:
                con.executemany(
                    f'INSERT INTO "{state.config_table}" VALUES (?, ?)', [[k, str(v)] for k, v in sorted(state.config.items())]
                )
            con.execute("SET enable_external_access = false")
            con.execute("SET lock_configuration = true")
            for name in state.pipeline:
                _timed(con, state.sql[name], _limit(cfg, deadline), deadline)
            yield con
        finally:
            con.close()


def _number(rows: list[tuple], key: str) -> float:
    if not rows or rows[0][0] is None:
        raise SandboxError(f"query {key!r} returned no value")
    try:
        return float(rows[0][0])
    except (TypeError, ValueError) as exc:
        raise SandboxError(f"query {key!r} returned a non-numeric value: {rows[0][0]!r}") from exc


def _limit(cfg: ReplayConfig, deadline: float | None) -> float:
    if deadline is None:
        return cfg.statement_timeout_seconds
    left = deadline - time.monotonic()
    if left <= 0:
        raise OutOfTime("time budget exhausted before the replay run finished")
    return min(cfg.statement_timeout_seconds, left)


def _timed(con: duckdb.DuckDBPyConnection, sql: str, timeout: float, deadline: float | None = None, keep: int = 0) -> list[tuple]:
    """Run ``sql`` and return the first ``keep`` rows of its last statement.

    The rest is still read, batch by batch, so an error late in a result is raised, without holding it in memory."""
    timer = threading.Timer(timeout, con.interrupt)
    timer.start()
    try:
        result = None
        for st in duckdb.extract_statements(sql):
            result = con.execute(st)
        rows: list[tuple] = []
        if result is not None and result.description:
            while batch := result.fetchmany(FETCH_BATCH):
                rows += batch[: max(0, keep - len(rows))]
        return rows
    except duckdb.InterruptException as exc:
        if deadline is not None and time.monotonic() >= deadline:
            raise OutOfTime("time budget exhausted during a replay statement") from exc
        raise SandboxError(f"statement exceeded {timeout:.3g}s") from exc
    except duckdb.Error as exc:
        raise SandboxError(f"SQL failed: {str(exc).splitlines()[0]}") from exc
    finally:
        timer.cancel()
