"""DuckDB replay sandbox. Bundle SQL is untrusted, so it runs only here and only under these restrictions:

* in-memory database, one thread, memory limit;
* input tables are copied to a fresh temporary directory and loaded *before* lockdown;
* secrets are never persisted, and anything DuckDB spills stays in that directory, up to a size cap;
* then external access is disabled and the configuration locked, so SQL cannot read or write files,
  attach databases, install extensions or change settings;
* each statement is checked against an allowlist of statement types (and of things CREATE may make) before it runs;
* results are read in small batches and only as many rows are kept as the caller needs;
* the database lives in a worker process. Every statement has a time limit: the connection is interrupted, and because
  some DuckDB functions never look for that, the worker is killed if it is still busy shortly after the limit;
* the worker's data size is capped where the operating system enforces it (Linux; macOS does not, so there only the
  time limit and DuckDB's own memory limit apply).

No Python or shell from a bundle is ever executed.
"""

from __future__ import annotations

import multiprocessing
import os
import re
import signal
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from multiprocessing.connection import Connection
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
KILL_GRACE = 0.5  # seconds an interrupt is given to work before the worker is killed
START_TIMEOUT = 60.0  # seconds a new worker is given to start; this is not part of any statement's time
WORKER_DATA_CAP = 4 << 30  # bytes


class OutOfTime(Exception):
    """The investigation's time budget ran out before or during a replay run."""


class SandboxError(Exception):
    pass


class LimitReached(SandboxError):
    """The sandbox stopped the run. It says nothing about what the SQL would have done in production."""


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
        return {key: _number(_timed(con, q, _limit(cfg, deadline), keep=1), key) for key, q in queries.items()}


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
    except LimitReached:
        raise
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
            value = _number(_timed(con, metric_query, _limit(cfg, deadline), keep=1), "value")
        names = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables ORDER BY 1").fetchall()]
        tables, skipped = {}, []
        for name in names:
            if name in state.tables or name == state.config_table:
                continue
            quoted = '"' + name.replace('"', '""') + '"'
            count = _timed(con, f"SELECT COUNT(*) FROM {quoted}", _limit(cfg, deadline), keep=1)
            if count[0][0] > cfg.max_compared_rows:
                skipped.append(name)
                continue
            rows = _timed(con, f"SELECT * FROM {quoted}", _limit(cfg, deadline), keep=cfg.max_compared_rows)
            tables[name] = Counter(rows)
    return Snapshot(value, tables, tuple(skipped))


@contextmanager
def _pipeline(state: ReplayState, queries: list[str], cfg: ReplayConfig, deadline: float | None) -> Iterator[_Sandbox]:
    seen: set[str] = set()
    for name in (*state.tables, state.config_table):
        if not _IDENT.match(name):
            raise SandboxError(f"invalid table name: {name!r}")
        if name.lower() in seen:
            raise SandboxError(
                f"table name {name!r} is used twice (case is ignored): the config table and each input table need their own"
            )
        seen.add(name.lower())
    missing = [n for n in state.pipeline if n not in state.sql]
    if missing:
        raise SandboxError(f"pipeline SQL missing: {missing}")
    for text in [*(state.sql[n] for n in state.pipeline), *queries]:
        check_sql(text)
    limit = _limit(cfg, deadline)  # no time left: do not start
    with tempfile.TemporaryDirectory(prefix="alibi-replay-") as tmp:
        box = _Sandbox(_take_worker(), cfg, deadline)
        try:
            box.ask(("open", state, cfg, tmp), limit)  # loading the tables is bounded too
            for name in state.pipeline:
                _timed(box, state.sql[name], _limit(cfg, deadline))
            yield box
        finally:
            box.close()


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


def _timed(con: _Sandbox, sql: str, timeout: float, keep: int = 0) -> list[tuple]:
    """Run ``sql`` and return the first ``keep`` rows of its last statement."""
    return con.ask(("timed", sql, timeout, keep), timeout)


# The parent's side of a worker. A worker is our own code: it holds one database at a time and answers one request at a
# time. It is reused, because starting one costs more than a typical run.


class _Worker:
    def __init__(self) -> None:
        context = multiprocessing.get_context("spawn")  # never fork: the caller may have threads
        self.conn, theirs = context.Pipe()
        self.process = context.Process(target=_serve, args=(theirs,), daemon=True)
        self.owner = os.getpid()
        self.busy = True  # until it has said that it is ready, and while it is answering
        self.process.start()
        theirs.close()

    def kill(self) -> None:
        self.process.kill()
        self.process.join()
        self.conn.close()

    def receive(self, seconds: float, deadline: float | None, what: str) -> tuple[bool, object]:
        until = time.monotonic() + seconds
        if deadline is not None:
            until = min(until, deadline + KILL_GRACE)
        if not self.conn.poll(max(0.0, until - time.monotonic())):
            if deadline is not None and time.monotonic() >= deadline:
                raise OutOfTime("time budget exhausted during a replay statement")
            raise LimitReached(what)
        try:
            ok, value, used = self.conn.recv()
        except (EOFError, OSError) as exc:
            raise LimitReached("the sandbox process stopped before finishing (out of memory, or it crashed)") from exc
        self.busy = False
        _note_usage(self, used)
        return ok, value


# What the workers used, so that the package's usage figures include them (rule 10). A worker reports its own totals
# with every reply; a worker that is killed takes its last statement's use with it, which is said in the package.
_usage_lock = threading.Lock()
_cpu_seen: dict[int, float] = {}
WORKER_USAGE: dict[str, float] = {"cpu_seconds": 0.0, "peak_memory_mb": 0.0}


def _note_usage(worker: _Worker, used: tuple[float, float] | None) -> None:
    if not used:
        return
    cpu, peak_mb = used
    with _usage_lock:
        pid = worker.process.pid or 0
        WORKER_USAGE["cpu_seconds"] += max(0.0, cpu - _cpu_seen.get(pid, 0.0))
        _cpu_seen[pid] = cpu
        WORKER_USAGE["peak_memory_mb"] = max(WORKER_USAGE["peak_memory_mb"], peak_mb)


def _own_usage() -> tuple[float, float] | None:
    try:
        import resource
        import sys

        r = resource.getrusage(resource.RUSAGE_SELF)
        peak = r.ru_maxrss / (1024 * 1024) if sys.platform == "darwin" else r.ru_maxrss / 1024
        return r.ru_utime + r.ru_stime, peak
    except (ImportError, OSError):
        return None


_idle: list[_Worker] = []
_idle_lock = threading.Lock()


def _take_worker() -> _Worker:
    with _idle_lock:
        while _idle:
            worker = _idle.pop()
            if worker.owner == os.getpid() and worker.process.is_alive():
                return worker
    return _Worker()


class _Rows(list):
    def fetchall(self) -> list[tuple]:
        return list(self)


class _Sandbox:
    """One database inside a worker."""

    def __init__(self, worker: _Worker, cfg: ReplayConfig, deadline: float | None) -> None:
        self.worker, self.cfg, self.deadline = worker, cfg, deadline

    def ask(self, request: tuple, limit: float) -> object:
        worker = self.worker
        if worker.busy:  # a new one: wait for it to start, outside the statement's own time
            worker.receive(START_TIMEOUT, self.deadline, "the sandbox process did not start")
        worker.busy = True
        try:
            worker.conn.send((limit, request))
        except OSError as exc:
            raise LimitReached("the sandbox process stopped before finishing (out of memory, or it crashed)") from exc
        ok, value = worker.receive(limit + KILL_GRACE, self.deadline, f"statement exceeded {limit:.3g}s")
        if ok:
            return value
        if isinstance(value, LimitReached) and self.deadline is not None and time.monotonic() >= self.deadline:
            raise OutOfTime("time budget exhausted during a replay statement") from value
        raise value

    def execute(self, sql: str) -> _Rows:
        """For the sandbox's own fixed queries, not for SQL from a bundle."""
        return _Rows(self.ask(("execute", sql), self.cfg.statement_timeout_seconds))

    def close(self) -> None:
        """Drop the database and keep the worker, or kill the worker if it has not finished what it was asked."""
        worker = self.worker
        if not worker.busy:
            try:
                worker.busy = True
                worker.conn.send((self.cfg.statement_timeout_seconds, ("close",)))
                worker.receive(self.cfg.statement_timeout_seconds, None, "closing the database took too long")
            except (LimitReached, OSError):
                worker.busy = True
        if worker.busy:
            worker.kill()
        else:
            with _idle_lock:
                _idle.append(worker)


# Everything below runs in the worker process.


def _cap_memory() -> None:
    try:
        import resource

        _, hard = resource.getrlimit(resource.RLIMIT_DATA)
        cap = WORKER_DATA_CAP if hard == resource.RLIM_INFINITY else min(WORKER_DATA_CAP, hard)
        resource.setrlimit(resource.RLIMIT_DATA, (cap, hard))
    except (ImportError, OSError, ValueError):
        pass  # not available here; the time limit and DuckDB's memory limit still apply


def _open(state: ReplayState, cfg: ReplayConfig, tmp: str) -> duckdb.DuckDBPyConnection:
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
    return con


def _run_sql(con: duckdb.DuckDBPyConnection, sql: str, timeout: float, keep: int) -> list[tuple]:
    """The rest of the result is still read, batch by batch, so an error late in it is raised, without holding it."""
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
        raise LimitReached(f"statement exceeded {timeout:.3g}s") from exc
    except duckdb.Error as exc:
        raise SandboxError(f"SQL failed: {str(exc).splitlines()[0]}") from exc
    finally:
        timer.cancel()


def _serve(conn: Connection) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the parent decides when a worker stops
    _cap_memory()
    con: duckdb.DuckDBPyConnection | None = None
    conn.send((True, None, _own_usage()))  # ready
    while True:
        try:
            limit, (kind, *args) = conn.recv()
        except (EOFError, OSError):
            return
        if hasattr(signal, "setitimer"):
            signal.setitimer(signal.ITIMER_REAL, limit + KILL_GRACE + 5)  # ends the worker even if the parent is gone
        value: object = None
        ok = True
        try:
            if kind == "open":
                con = _open(*args)
            elif kind == "timed":
                value = _run_sql(con, *args)
            elif kind == "execute":
                value = con.execute(*args).fetchall()
            elif con is not None:
                con.close()
                con = None
        except SandboxError as exc:
            ok, value = False, exc
        except duckdb.Error as exc:
            ok, value = False, SandboxError(str(exc))
        except Exception as exc:
            ok, value = False, LimitReached(f"sandbox run failed: {type(exc).__name__}")
        conn.send((ok, value, _own_usage()))
        if hasattr(signal, "setitimer"):
            signal.setitimer(signal.ITIMER_REAL, 0)
