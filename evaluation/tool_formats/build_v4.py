"""A fourth set of twelve, written to measure the model step after its question was rewritten (prompt leads.v2).

Eight need reading: the change and the failure share no name, number or component. Four have no cause to find, two of
them with a tempting line that can't be the cause. Written and frozen before anything was run on it, and before the
new question had been tried on any set (see v4/FROZEN.json).

    python -m evaluation.tool_formats.build_v4        # writes v4/bundles and v4/truth
"""

from __future__ import annotations

from datetime import timedelta

from evaluation.tool_formats import build_v1 as kit
from evaluation.tool_formats.build_v1 import T, Z, bundle

kit.HERE = kit.HERE.parent / "v4"
D = timedelta


def incident(
    name: str,
    kind: str,
    cause: list[str],
    at: str,
    job: str,
    works: str,
    error: str,
    notes: dict[str, list[tuple[float, str]]],
    days: int = 6,
) -> None:
    """A job that worked every day and then stops with ``error``. ``notes`` are (hours before the failure, text)."""
    t = T(at)
    lines = [f"{Z(t - D(days=d))} INFO {job} {works}" for d in range(days, 0, -1)]
    lines += [f"{Z(t - D(minutes=m))} ERROR {job} {error}" for m in (12, 6, 0)]
    files: dict[str, object] = {
        "alert.json": {"alert": f"{job} failed", "job": job, "status": "failed", "fired_at": Z(t), "message": f"{job} failed"},
        "job.log": "\n".join(lines) + "\n",
    }
    for path, rows in notes.items():
        rows = sorted(rows, key=lambda r: -r[0])
        files[path] = "".join(f"{Z(t - D(hours=h))} {text}\n" for h, text in rows)
    truth = {"verdict": "incident" if cause else "unknown", "cause": cause, "class": kind}
    bundle(name, truth, files)


def build() -> None:
    kit.FILES.clear()
    kit.TRUTH.clear()
    incident(
        "ti_public_holiday",
        "Data source",
        ["national day"],
        "2026-10-02T06:00:00",
        "bank-statement-import",
        "imported 1 statement file",
        "expected at least 1 file in the inbox, found 0",
        {
            "team_chat.txt": [
                (30, "ravi: reminder, tomorrow is a national day, all bank branches stay shut"),
                (27, "mona: who took the blue umbrella"),
                (20, "ravi: new coffee beans in the kitchen"),
            ]
        },
    )
    incident(
        "ti_trial_ended",
        "Third-party",
        ["trial"],
        "2026-09-14T08:30:00",
        "tour-planner",
        "planned 212 tours",
        "optimiser refused the request: feature is not enabled for this account",
        {
            "inbox.txt": [
                (52, "from vendor: your trial of the premium plan ends on Sunday at midnight"),
                (28, "from facilities: the lift is inspected on Monday"),
                (9, "from hr: please hand in your holiday plans"),
            ]
        },
    )
    incident(
        "ti_price_currency",
        "Data source",
        ["euros"],
        "2026-08-03T05:15:00",
        "margin-check",
        "all margins inside limits",
        "median margin is 88 percent, outside the allowed band of 5 to 40 percent",
        {
            "announcements.txt": [
                (8, "purchasing: from this month our cost list is kept in euros instead of rupees"),
                (26, "it: the printer on floor 2 is back"),
                (33, "purchasing: welcome to Leena, who joins us today"),
            ]
        },
    )
    incident(
        "ti_tidy_drive",
        "Infrastructure and configuration",
        ["sorted"],
        "2026-07-21T07:00:00",
        "customs-codes-refresh",
        "refreshed 9800 codes",
        "FileNotFoundError: no such file or directory",
        {
            "team_chat.txt": [
                (15, "omar: I sorted the shared drive, every spreadsheet now sits in a subfolder for its year"),
                (18, "omar: cake in the kitchen for my birthday"),
                (3, "lea: the wifi password for guests changed"),
            ]
        },
    )
    incident(
        "ti_too_many_couriers",
        "Schema",
        ["33,000th", "33000th"],
        "2026-06-10T22:00:00",
        "courier-sync",
        "synced all couriers",
        "value out of range for type smallint",
        {
            "newsletter.txt": [
                (11, "a big welcome to Farah, our 33,000th courier, who started this morning"),
                (35, "the canteen now serves breakfast from seven"),
                (60, "our summer party is on the last Friday of the month"),
            ]
        },
    )
    incident(
        "ti_second_factor",
        "Authentication and connectivity",
        ["one-time code"],
        "2026-05-05T13:00:00",
        "tax-portal-upload",
        "uploaded the daily file",
        "login page returned an unexpected form, giving up",
        {
            "portal_news.txt": [
                (26, "maintenance of the help pages is finished"),
                (2, "from noon today every user has to type a one-time code from the phone"),
                (70, "new opening hours of the hotline"),
            ]
        },
    )
    incident(
        "ti_new_area",
        "Data source",
        ["501"],
        "2026-04-18T09:00:00",
        "tariff-lookup",
        "priced all shipments",
        "KeyError: no tariff row for 41 shipments",
        {
            "postal_bulletin.txt": [
                (10, "the postal area in the north of the city is split, its new half gets the number 501"),
                (31, "stamps with birds are on sale"),
                (55, "the museum of post reopens"),
            ]
        },
    )
    incident(
        "ti_handheld_update",
        "Pipeline and transformation",
        ["handhelds"],
        "2026-03-27T04:00:00",
        "recipient-names-load",
        "loaded all names",
        "UnicodeDecodeError: invalid continuation byte",
        {
            "field_ops.txt": [
                (7, "all handhelds got their update tonight, drivers can now type names with accents"),
                (29, "two vans are in the workshop"),
                (48, "new rain jackets can be picked up at the depot"),
            ]
        },
    )
    incident(
        "ti_only_chatter",
        "No cause to find",
        [],
        "2026-02-11T10:00:00",
        "pallet-count",
        "counted all pallets",
        "worker exited with status 137",
        {
            "team_chat.txt": [
                (5, "ines: the plants on floor 3 need water"),
                (22, "paul: my bike was stolen, please look out for it"),
                (44, "ines: thanks for the flowers"),
            ]
        },
    )
    incident(
        "ti_after_the_fact",
        "No cause to find",
        [],
        "2026-01-20T11:00:00",
        "dock-schedule",
        "wrote the schedule",
        "connection reset by peer",
        {
            "network_log_notes.txt": [
                (-3, "swapped the main switch in the server room"),
                (40, "labelled the cables in the server room"),
            ]
        },
    )
    incident(
        "ti_taken_back",
        "No cause to find",
        [],
        "2025-12-09T06:45:00",
        "seal-audit",
        "audited all seals",
        "bus error",
        {
            "team_chat.txt": [
                (76, "kim: tried the new compression for the seal photos"),
                (74, "kim: took the new compression out again, everything is as it was"),
                (20, "kim: who wants to join the chess club"),
            ]
        },
    )
    incident(
        "ti_silent",
        "No cause to find",
        [],
        "2025-11-04T03:00:00",
        "returns-merge",
        "merged all returns",
        "assertion failed in step 4",
        {},
    )


if __name__ == "__main__":
    kit.build = build
    kit.write()
