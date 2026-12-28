"""How times, tables and people's messages are read, whatever language or tool wrote them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from alibi.bundle import prose, tables
from alibi.clock import find_time, house_zone, read_time, stated_zone, zone_named


@pytest.mark.parametrize(
    ("text", "month", "day"),
    [
        ("3 de dezembro de 2026", 12, 3),
        ("3 de diciembre de 2026", 12, 3),
        ("14. März 2026", 3, 14),
        ("7 févr. 2026", 2, 7),
        ("21 août 2026", 8, 21),
        ("5 mei 2026", 5, 5),
        ("9 ottobre 2026", 10, 9),
        ("2 gennaio 2026", 1, 2),
        ("11 lipiec 2026 and 4 out 2026", 10, 4),  # an unknown month name is skipped, the next date is read
    ],
)
def test_foreign_month_names(text: str, month: int, day: int) -> None:
    found = find_time(text)
    assert found is not None
    assert (found[0].year, found[0].month, found[0].day) == (2026, month, day)


@pytest.mark.parametrize(
    ("text", "hours"),
    [
        ("2026-03-04 10:15 UTC", 0),
        ("2026-03-04 10:15 EDT", -4),
        ("2026-03-04T10:15:00+05:30", 5.5),
        ("2026-03-04 10:15 (UTC+3)", 3),
        ("2026-03-04 10:15Z", 0),
    ],
)
def test_zone_written_after_a_time(text: str, hours: float) -> None:
    found = find_time(text)
    assert found is not None
    moment, known, _, _ = found
    assert known and moment.utcoffset() == timedelta(hours=hours)
    assert (moment.hour, moment.minute) == (10, 15)


def test_a_capital_word_after_a_time_is_not_taken_for_a_zone() -> None:
    text = "2026-03-04 10:15 ERROR disk"
    moment, known, start, end = find_time(text)  # type: ignore[misc]
    assert not known and moment.tzinfo is None
    assert text[start:end].strip() == "2026-03-04 10:15"


def test_twelve_hour_clock_and_impossible_hour() -> None:
    assert find_time("March 4, 2026 at 12:05 am")[0] == datetime(2026, 3, 4, 0, 5)  # type: ignore[index]
    assert find_time("March 4, 2026 at 12:05 pm")[0] == datetime(2026, 3, 4, 12, 5)  # type: ignore[index]
    assert find_time("2026-02-30 10:00") is None


def test_a_value_is_a_time_only_when_nothing_else_stands_beside_it() -> None:
    assert read_time("(Wednesday, 4 March 2026)") is not None
    assert read_time("4 March 2026 was bad") is None
    assert read_time("no digits here") is None


def test_house_zone_named_by_a_system_beats_a_commit_offset() -> None:
    zone, by_system = house_zone(["schedule_timezone: Europe/Madrid", "Date: Mon Mar 2 10:00:00 2026 +0900"])
    assert str(zone) == "Europe/Madrid" and by_system


def test_house_zone_from_a_single_offset_is_only_weakly_held() -> None:
    zone, by_system = house_zone(["2026-03-02T10:00:00+02:00 started", "2026-03-02T11:00:00Z done"])
    assert zone is not None and datetime(2026, 3, 2, tzinfo=zone).utcoffset() == timedelta(hours=2)
    assert not by_system


@pytest.mark.parametrize(
    "texts",
    [
        ["tz: Europe/Madrid", "tz: Asia/Tokyo"],
        ["10:00:00+02:00", "11:00:00+09:00"],
        ["2026-03-02T11:00:00Z only"],
        [],
    ],
)
def test_no_house_zone_when_a_bare_time_could_be_either(texts: list[str]) -> None:
    assert house_zone(texts) == (None, False)


def test_stated_zone_only_when_the_file_names_one() -> None:
    zone = stated_zone("# all times are UTC+3\n10:00 started")
    assert zone is not None and datetime(2026, 7, 1, tzinfo=zone).utcoffset() == timedelta(hours=3)
    assert stated_zone("times in UTC+3 here, timestamps in UTC+5 there") is None
    assert stated_zone("nothing is said") is None
    assert zone_named("Nowhere/Atall") is None and zone_named("UTC+15") is None
    assert zone_named("GMT") == UTC


def test_number_reads_a_clock_time_as_hours() -> None:
    assert tables.number("06:30") == 6.5
    assert tables.number("23:15:36") == pytest.approx(23.26)
    assert tables.number("1250") == 1250.0
    assert tables.number("25:00") is None
    assert tables.number(None) is None


def test_unfinished_work_counts_from_its_start() -> None:
    rec = {"begun": "2026-03-01 10:00", "finished": ""}
    assert tables.with_start(rec, ["begun", "finished"])["finished"] == "2026-03-01 10:00"
    done = {"begun": "2026-03-01 10:00", "finished": "2026-03-01 11:00"}
    assert tables.with_start(done, ["begun", "finished"]) == done
    assert tables.with_start({"begun": "", "finished": ""}, ["begun", "finished"]) == {"begun": "", "finished": ""}


def test_profile_sorts_columns_by_what_they_hold() -> None:
    rows = [
        {
            "wann": f"2026-03-{d:02d} 04:00",
            "ergebnis": "failed" if d == 9 else "ok",
            "kennung": f"R-{1000 + d}",
            "menge": str(500 + d * 7),
            "zeile": str(d),
            "standort": f"{d % 2 + 1:02d}",
            "notiz": f"the nightly copy number {d} took its usual time",
        }
        for d in range(1, 11)
    ]
    p = tables.profile(rows)
    assert p.times == ["wann"]
    assert p.outcomes == ["ergebnis"]
    assert p.ids == ["kennung"]
    assert p.numbers == ["menge"]  # a row counter is no measurement, and 01 names a site
    assert p.sentences == ["notiz"]
    assert "standort" in p.labels
    assert p.kind() == "runs"


def test_profile_of_nothing_and_of_a_mostly_empty_column() -> None:
    assert tables.profile([]).kind() is None
    rows = [{"at": f"2026-03-0{d} 01:00", "rare": "x" if d == 1 else ""} for d in range(1, 8)]
    assert "rare" not in tables.profile(rows).distinct


@pytest.mark.parametrize(
    "head",
    [
        "Von: a@example.com\nAn: b@example.com\nBetreff: Zahlen von gestern\n\nBitte ansehen.",
        "De: a@example.com\nPara: b@example.com\nAsunto: las cifras de ayer\n\nPor favor revisar.",
        "Van: <EMAIL_1>\nAan: <EMAIL_2>\nOnderwerp: cijfers van gisteren\n\nKun je kijken?",
    ],
)
def test_a_mail_in_any_language_is_a_report(head: str) -> None:
    assert prose.report_strength(head) > 0


def test_settings_that_look_like_fields_are_not_a_mail() -> None:
    assert prose.report_strength("name: loader\nowner: data\nretries: 3\n") == 0
    assert prose.report_strength("wrong missing broken\n" * 1000) == 0  # too long to be somebody's message


CHAT = "Channel notes, 4 March 2026\n[09:01] Ana: morning\n[09:14] Bo: the totals are odd\n[10:02] Ana: looking now\n"


def test_chat_times_need_a_conversation() -> None:
    assert prose.chat_times(CHAT) == ["09:01", "09:14", "10:02"]
    assert prose.chat_times("[09:01] Ana: one line\n[09:02] Bo: two lines\n") == []


def test_last_message_is_when_everything_said_was_known() -> None:
    assert prose.last_message(CHAT) == "2026-03-04 10:02"
    thread = "Date: 4 March 2026 09:00\nfirst\n\nDate: 5 March 2026 17:30\nsecond\n"
    last = prose.last_message(thread)
    assert last is not None and find_time(last)[0] == datetime(2026, 3, 5, 17, 30)  # type: ignore[index]
    assert prose.last_message("Date: 4 March 2026 09:00\nonly one message\n") is None
