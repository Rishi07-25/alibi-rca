"""Daily playback sessions: raw player events -> analytics.playback_sessions"""

from datetime import timedelta

import pandas as pd
import pendulum
from airflow.decorators import dag, task

from lumen_lib import lake, warehouse

PLATFORMS = ["android", "ios", "tv", "web"]
SESSION_GAP = pd.Timedelta(minutes=20)


@dag(
    dag_id="playback_sessions",
    schedule="30 3 * * *",
    start_date=pendulum.datetime(2024, 9, 1, tz="Europe/Paris"),
    catchup=False,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    tags=["audience"],
)
def playback_sessions():
    @task
    def sessionise(ds=None):
        frames = [lake.read_ndjson(f"player/{p}/dt={ds}/") for p in PLATFORMS]
        events = pd.concat(frames, ignore_index=True)
        lake.log_counts(events, by="platform")

        events["event_ts"] = pd.to_datetime(events["event_ts"], errors="coerce", utc=True)
        n = events["event_ts"].isna().sum()
        print(f"dropping {n} events without a usable event_ts")
        events = events.dropna(subset=["event_ts"])

        events = events.sort_values(["device_id", "title_id", "event_ts"])
        gap = events.groupby(["device_id", "title_id"])["event_ts"].diff()
        events["session_no"] = (gap.isna() | (gap > SESSION_20)).cumsum()
        out = events.groupby("session_no").agg(
            device_id=("device_id", "first"),
            title_id=("title_id", "first"),
            platform=("platform", "first"),
            started_at=("event_ts", "min"),
            ended_at=("event_ts", "max"),
        )
        return lake.write_parquet(out, f"stage/playback_sessions/dt={ds}/")

    @task
    def load(path, ds=None):
        warehouse.replace_partition("analytics.playback_sessions", ds, path)

    @task
    def audience_report(ds=None):
        warehouse.run_sql("sql/audience_daily.sql", ds=ds)

    path = sessionise()
    load(path) >> audience_report()


playback_sessions()
