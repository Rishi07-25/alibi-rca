"""Alibi: minimal proof of the replay idea on synthetic data.

A parcel pipeline (raw scans -> SQL transform -> hourly on-time %) breaks at
06:00 IST for the Chennai hub. Three things changed just before that:
  api     partner API returned 429s, so some delivery scans never landed
  config  ingestion batch window went from 5 to 15 minutes
  commit  a parser refactor dropped the IST -> UTC conversion for Chennai

For each suspect we (1) undo it on a copy of the broken day and (2) inject it
into a copy of a healthy day, then re-run the pipeline. Everything runs in an
in-memory DuckDB. No external system is read or written.

Run:  pip install duckdb && python alibi_replay_demo.py
"""

import json
import random
import statistics
import sys
import time

import duckdb

SUSPECTS = ["api", "config", "commit"]
CUTOVER_MIN = 6 * 60  # 06:00 IST, minutes after midnight
N_PARCELS = 6000
PROOF_THRESHOLD = 0.80  # share of the drop that must be recovered / recreated


def make_day(seed):
    """Synthetic Chennai deliveries. Times are minutes after midnight IST."""
    r = random.Random(seed)
    rows = []
    for pid in range(N_PARCELS):
        delivered = r.uniform(0, 18 * 60)
        late = r.random() < 0.06
        slack = -r.uniform(5, 180) if late else r.uniform(10, 12 * 60)
        rows.append((pid, delivered, delivered + slack, r.random()))
    return rows


def run_pipeline(rows, active):
    """Run the pipeline on an isolated copy with the given faults active."""
    con = duckdb.connect(":memory:")
    con.execute("create table src(pid int, delivered_ist double, promised_ist double, u double)")
    con.execute("insert into src select unnest(?), unnest(?), unnest(?), unnest(?)", [list(c) for c in zip(*rows, strict=False)])
    # Ingestion. The API fault drops 7% of delivery scans after cutover.
    drop = 0.07 if "api" in active else 0.0
    batch = 15 if "config" in active else 5
    con.execute(f"""create table bronze as
        select pid, promised_ist - 330 as promised_utc, delivered_ist as wall_ist,
               case when delivered_ist >= {CUTOVER_MIN} and u < {drop} then null
                    else delivered_ist end as scan_ist,
               ceil(delivered_ist / {batch}) * {batch} as landed_at
        from src""")
    # Transform. The commit removes the -330 minute (IST -> UTC) conversion.
    conv = (
        f"case when wall_ist >= {CUTOVER_MIN} then scan_ist else scan_ist - 330 end" if "commit" in active else "scan_ist - 330"
    )
    con.execute(f"create table silver as select *, {conv} as delivered_utc from bronze")
    hourly = con.execute("""select cast(floor(wall_ist/60) as int) h,
        100.0*avg(case when delivered_utc <= promised_utc then 1 else 0 end)
        from silver group by 1 order by 1""").fetchall()
    after = con.execute(f"""select 100.0*avg(case when delivered_utc <= promised_utc then 1 else 0 end)
        from silver where wall_ist >= {CUTOVER_MIN}""").fetchone()[0]
    con.close()
    return after, hourly


def investigate(seed):
    t0 = time.time()
    broken_day, healthy_day = make_day(seed), make_day(seed + 10_000)
    everything = set(SUSPECTS)
    healthy, healthy_hourly = run_pipeline(healthy_day, set())
    broken, broken_hourly = run_pipeline(broken_day, everything)
    drop = healthy - broken
    out = {"seed": seed, "healthy": healthy, "broken": broken, "broken_hourly": broken_hourly, "suspects": {}}
    for s in SUSPECTS:
        undone, hourly = run_pipeline(broken_day, everything - {s})
        injected, _ = run_pipeline(healthy_day, {s})
        rec, rep = (undone - broken) / drop, (healthy - injected) / drop
        out["suspects"][s] = {
            "undo": undone,
            "inject": injected,
            "recovered": rec,
            "recreated": rep,
            "hourly": hourly,
            "verdict": "PROVEN" if min(rec, rep) >= PROOF_THRESHOLD else "REJECTED as root cause",
        }
    out["seconds"] = time.time() - t0
    return out


if __name__ == "__main__":
    first = investigate(2027)
    print(f"healthy {first['healthy']:.1f}%   broken {first['broken']:.1f}%")
    for s, v in first["suspects"].items():
        print(
            f"{s:7} undo -> {v['undo']:.1f}%  inject -> {v['inject']:.1f}%  "
            f"recovered {v['recovered']:.0%}  recreated {v['recreated']:.0%}  {v['verdict']}"
        )
    runs = [first] + [investigate(s) for s in range(1, 20)]
    ok = sum(
        r["suspects"]["commit"]["verdict"] == "PROVEN" and all(r["suspects"][s]["verdict"] != "PROVEN" for s in ("api", "config"))
        for r in runs
    )
    print(f"correct in {ok}/{len(runs)} seeds; median {statistics.median(r['seconds'] for r in runs):.1f}s per investigation")
    if "--json" in sys.argv:
        with open("replay_result.json", "w") as fh:
            json.dump(first, fh, indent=1)
