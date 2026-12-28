"""More export layouts: what counts as a change, what is only a log line, and what is left alone."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from alibi.bundle import exports
from alibi.timeutil import parse_ts


def _at(value: str) -> datetime:
    ts = parse_ts(value)[0]
    assert ts is not None
    return ts.astimezone(UTC)


def test_search_result_keeps_the_raw_line_and_finds_level_and_source() -> None:
    row = {"_time": "2026-03-04T10:00:00Z", "_raw": "10:00 level=warn pool nearly full", "source": "/var/log/ledger-sync.log"}
    assert exports.is_search_result(row)
    [(kind, rec, original)] = exports.search_result(row)
    assert kind == "logs" and original is row
    assert (rec["level"], rec["component"], rec["message"]) == ("WARN", "ledger-sync", row["_raw"])
    [(_, plain, _)] = exports.search_result({"_time": "t", "_raw": "hello", "service": "billing", "source": "x.log"})
    assert (plain["level"], plain["component"]) == ("INFO", "billing")


def test_build_server_lists_runs() -> None:
    obj = {
        "fullName": "team/nightly-ledger",
        "builds": [
            {"number": 2, "result": None, "building": True, "timestamp": 1772600000000},
            {"number": 1, "result": "FAILURE", "timestamp": 1772500000000},
            {"number": 0, "result": "SUCCESS"},
        ],
    }
    items = exports.build_server(obj)
    assert items is not None
    assert [(k, r["job"], r["status"]) for k, r, _ in items] == [
        ("runs", "nightly-ledger", "running"),
        ("runs", "nightly-ledger", "FAILURE"),
    ]
    assert exports.build_server({"builds": [{"name": "x"}]}) is None
    assert exports.build_server({"builds": "none"}) is None


def _action(ts: str, name: str, params: dict) -> dict:
    return {"timestamp": ts, "actionName": name, "requestParams": params, "userIdentity": {"email": "ana@example.com"}}


def test_admin_write_is_compared_with_the_write_before() -> None:
    rows = [
        (_action("2026-03-02", "editCluster", {"cluster_id": "c-7", "workers": 2, "spark": '{"mode": "x"}'}), 2),
        (_action("2026-03-01", "createCluster", {"cluster_id": "c-7", "workers": 8, "zone": "a"}), 1),
        (_action("2026-03-03", "getCluster", {"cluster_id": "c-7"}), 3),
    ]
    out = exports.admin_actions(rows)
    assert [(kind, line) for kind, _, _, line in out] == [("changes", 1), ("changes", 2), ("logs", 3)]
    second = out[1][1]["summary"]
    assert "workers from 8 to 2" in second
    assert "spark.mode added: x" in second
    assert "zone removed: a" in second
    assert out[1][1]["author"] == "ana@example.com"


def test_chat_is_one_report_dated_by_its_last_message() -> None:
    rows = [
        {"user": "ana", "ts": "2026-03-04T09:00:00Z", "text": "numbers look off"},
        {"user": {"name": "bo"}, "ts": "2026-03-04T09:30:00Z", "text": "checking"},
    ]
    talk = exports.chat(rows)
    assert talk is not None and talk["observed_at"] == "2026-03-04T09:30:00Z"
    assert talk["text_signal"] == "ana: numbers look off\nbo: checking"
    assert exports.chat(rows[:1]) is None
    assert exports.chat([*rows, {"level": "INFO"}]) is None
    assert exports.chat([{"ts": "2026-03-04T09:00:00Z", "text": "a"}, {"ts": "2026-03-04T09:01:00Z", "text": "b"}]) is None


def test_service_desk_incident_is_a_signal_but_a_change_request_is_not() -> None:
    incident = {
        "result": {
            "number": "INC0042",
            "opened_at": "2026-03-04 09:00:00",
            "short_description": "Totals are too low",
            "work_notes": [{"text": "seen by finance"}],
        }
    }
    items = exports.service_desk(incident)
    assert items is not None
    [(kind, rec, _)] = items
    assert kind == "signal" and rec["name"] == "INC0042"
    assert rec["text_signal"] == "Totals are too low seen by finance"
    request = {"number": "CHG1", "created": "2026-03-04", "title": "Move the job", "planned_start_date": "2026-03-05"}
    assert exports.service_desk(request) is None
    assert exports.service_desk({"title": "no number or time"}) is None


HELM = """$ date
Wed Mar  4 10:00:00 UTC 2026
$ helm history ledger
REVISION UPDATED                  STATUS     CHART        APP VERSION DESCRIPTION
1        Mon Mar  2 08:00:00 2026 superseded ledger-1.4.0 1.4         Install complete
2        Tue Mar  3 09:30:00 2026 deployed   ledger-1.5.0 1.5         Upgrade complete
$ helm diff revision ledger 1 2
-   replicas: 4
+   replicas: 1
"""


def test_helm_history_with_its_diff() -> None:
    releases = exports.helm_releases(HELM)
    assert [r[0]["component"] for r in releases] == ["ledger", "ledger"]
    first, second = (r[0] for r in releases)
    assert second["ts"].endswith("2026 UTC")  # the zone that `date` printed
    assert "replicas: 4" in second["summary"] and "replicas: 1" in second["summary"]
    assert "replicas" not in first["summary"]
    assert "+   replicas: 1" in releases[1][3] and releases[0][3] == ""
    assert exports.helm_releases("nothing to see") == []


@pytest.mark.parametrize(
    "message",
    [
        "sudo: ana : TTY=pts/0 ; COMMAND=/usr/bin/systemctl restart ledger",
        "audit user=ana cmd=ledgerctl offsets --reset --execute OPS-1234",
        "user=ana command=curl -X DELETE http://svc.example/queue",
    ],
)
def test_a_command_that_can_change_something(message: str) -> None:
    ran = exports.command(message)
    assert ran is not None and ran[1] == "ana"


def test_command_keeps_who_and_the_ticket() -> None:
    assert exports.command("user=ana cmd=ledgerctl restart api OPS-1234") == ("ledgerctl restart api OPS-1234", "ana", "OPS-1234")


@pytest.mark.parametrize(
    "message",
    [
        "user=ana cmd=systemctl status ledger",
        "user=ana cmd=tail -f /var/log/restart.log",
        "user=ana cmd=kubectl get pods",
        "user=ana cmd=ledgerctl --describe --group set",
        "the service did a restart on its own",
    ],
)
def test_looking_around_is_not_a_change(message: str) -> None:
    assert exports.command(message) is None


def _calendar(head: str, *events: str) -> str:
    body = "".join(f"BEGIN:VEVENT\n{e}\nEND:VEVENT\n" for e in events)
    return f"BEGIN:VCALENDAR\n{head}\n{body}END:VCALENDAR\n"


def test_change_calendar_gives_changes_in_their_own_zone() -> None:
    text = _calendar(
        "X-WR-CALNAME:Change calendar\nX-WR-TIMEZONE:Asia/Tokyo",
        "UID:rel-1@example.com\nSUMMARY:Upgrade the broker\nDTSTART:20260304T090000",
        "SUMMARY:Cancelled one\nDTSTART:20260304T100000\nSTATUS:CANCELLED",
        "SUMMARY:In UTC\nDTSTART:20260305T090000Z",
    )
    out = exports.planned_changes("team.ics", text)
    assert [r["id"] for r, _, _ in out] == ["rel-1", "In UTC"]
    assert _at(out[0][0]["ts"]) == datetime(2026, 3, 4, 0, 0, tzinfo=UTC)
    assert _at(out[1][0]["ts"]) == datetime(2026, 3, 5, 9, 0, tzinfo=UTC)


def test_an_ordinary_calendar_only_marks_days() -> None:
    text = _calendar("X-WR-CALNAME:Public holidays", "SUMMARY:Holiday\nDTSTART:20260304")
    assert exports.planned_changes("holidays.ics", text) == []


def test_date_and_time_in_two_columns_are_put_together() -> None:
    rows = [
        ({"RUNDATE": "20260304", "RUNTIME": "091500", "JOB": "a"}, 2),
        ({"RUNDATE": "20260305", "RUNTIME": "101500", "JOB": "a"}, 3),
    ]
    assert [r["started_at"] for r, _ in exports.joined_times(rows)] == ["2026-03-04 09:15:00", "2026-03-05 10:15:00"]
    full = [({"at": "2026-03-04 09:15", "n": "1"}, 1), ({"at": "2026-03-05 09:15", "n": "2"}, 2)]
    assert exports.joined_times(full) == full
    assert exports.joined_times(rows[:1]) == rows[:1]


def _query(text: str, **more: str) -> dict:
    return {"QUERY_ID": "q-1", "QUERY_TEXT": text, "START_TIME": "2026-03-04T09:00:00Z", "USER_NAME": "ana", **more}


@pytest.mark.parametrize(
    ("text", "component"),
    [
        ("GRANT SELECT ON mart.ledger TO ROLE viewer", "ledger"),
        ("alter table mart.ledger drop column fee", "ledger"),
        ("CREATE OR REPLACE VIEW mart.ledger_v AS SELECT 1", "ledger_v"),
        ("DROP TABLE IF EXISTS tmp.scratch", "scratch"),
    ],
)
def test_a_statement_that_defines_or_gives_a_right_is_a_change(text: str, component: str) -> None:
    assert exports.is_warehouse_query(_query(text))
    [(kind, rec, _)] = exports.warehouse_query(_query(text))
    assert (kind, rec["component"], rec["author"]) == ("changes", component, "ana")


@pytest.mark.parametrize(
    "text",
    [
        "MERGE INTO mart.ledger USING staging.ledger ON a = b WHEN MATCHED THEN UPDATE SET x = 1",
        "CREATE OR REPLACE TABLE mart.ledger AS SELECT * FROM staging.ledger",
        "SELECT * FROM mart.ledger",
        "INSERT INTO mart.ledger SELECT 1",
    ],
)
def test_routine_work_is_not_a_change(text: str) -> None:
    assert exports.warehouse_query(_query(text)) == []


def test_a_failed_statement_is_an_error_line() -> None:
    [(kind, rec, _)] = exports.warehouse_query(_query("SELECT 1 FROM TABLE mart.ledger", ERROR_MESSAGE="access denied"))
    assert kind == "logs" and rec["level"] == "ERROR" and rec["message"].startswith("access denied: SELECT")
    [(kind, rec, _)] = exports.warehouse_query(_query("MERGE INTO x", EXECUTION_STATUS="FAILED_WITH_ERROR"))
    assert kind == "logs" and rec["component"] == "ana" and "the statement failed" in rec["message"]


def _mail(subject: str, body: str, date: str = "Mon, 2 Mar 2026 10:00:00 +0000") -> str:
    return (
        f"From sender@example.com Mon Mar 2 10:00:00 2026\nFrom: desk@example.com\nDate: {date}\nSubject: {subject}\n\n{body}\n\n"
    )


def test_a_notice_naming_a_later_day_takes_effect_then() -> None:
    text = _mail("NOTICE-77 new rates", "The new rates apply from 9 March 2026.") + _mail("Lunch", "Sent for your information.")
    (later, first, _), (now, _, last) = exports.notices(text)
    assert later["id"] == "NOTICE-77" and later["ts"].startswith("2026-03-09")
    assert now["id"] == "Lunch" and _at(now["ts"]) == datetime(2026, 3, 2, 10, tzinfo=UTC)
    assert first == 1 and last > first


def test_an_earlier_or_far_away_day_does_not_move_a_notice() -> None:
    text = _mail("Recap", "As agreed on 1 January 2026, and again on 2 March 2027.")
    assert _at(exports.notices(text)[0][0]["ts"]) == datetime(2026, 3, 2, 10, tzinfo=UTC)
    assert exports.notices("Dear all,\n" + text) == []
    assert exports.notices("no mail here") == []


def test_an_expiry_inventory_gives_the_end_of_validity_as_a_change() -> None:
    cert = {"common_name": "api.example.com", "not_after": "2026-03-04T00:00:00Z", "issuer": "internal"}
    token = {"name": "upload-token", "expires_at": "2026-03-05", "scope": "write"}
    for row, part in ((cert, "api"), (token, "upload-token")):
        assert exports.is_expiring(row)
        [(kind, rec, _)] = exports.expiring(row)
        assert (kind, rec["component"], rec["kind"]) == ("changes", part, "credential")
        assert "validity" in rec["summary"]
    assert exports.expiring(cert)[0][1]["ts"] == "2026-03-04T00:00:00Z"
    assert exports.expiring({"name": "open-ended", "expires_at": ""}) == []
    assert not exports.is_expiring({"name": "x", "expires_at": "2026-03-05", "status": "ok"})
    assert not exports.is_expiring(json.loads('{"name": "x", "created": "2026-03-05"}'))
