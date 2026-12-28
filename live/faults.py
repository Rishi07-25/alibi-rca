"""Things a judge can break. Each one makes a real change: a commit, a lost permission or a different partner feed.

Alibi is never told which one was picked. It only sees what the platform's evidence shows.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import yaml

from live.platform import LOADER_IDENTITY, Platform, utc

SOON = timedelta(minutes=12)  # a fault lands a little after the last run, so the next hour shows it


@dataclass(frozen=True)
class Fault:
    id: str
    title: str
    detail: str
    cause: Callable[[Platform], None]


def _edit(p: Platform, path: str, old: str, new: str, message: str, author: str) -> None:
    try:
        text = p.read(path)
    except OSError:
        raise ValueError(f"{path} is missing or unreadable; put everything back first") from None
    if old not in text:
        raise ValueError("this is already broken; fix it first")
    p.commit(message, {path: text.replace(old, new)}, author, p.now + SOON)


def _timestamps(p: Platform) -> None:
    old = """       CASE WHEN clock = 'local' THEN TRY_CAST(scanned_at AS TIMESTAMP) - INTERVAL 330 MINUTE
            ELSE TRY_CAST(scanned_at AS TIMESTAMP) END AS delivered_utc"""
    new = "       TRY_CAST(scanned_at AS TIMESTAMP) AS delivered_utc"
    _edit(p, "sql/02_parse.sql", old, new, "Parser: simplify timestamp handling", "Dev Malhotra")


def _setting(p: Platform, key: str, value: int, message: str) -> None:
    try:
        config = yaml.safe_load(p.read("config/pipeline.yaml"))
        current = config["settings"][key]
    except (OSError, yaml.YAMLError, ValueError, KeyError, TypeError, RecursionError):
        raise ValueError("config/pipeline.yaml is missing or broken; put everything back first") from None
    if current == value:
        raise ValueError("this is already broken; fix it first")
    config["settings"][key] = value
    p.commit(message, {"config/pipeline.yaml": yaml.safe_dump(config, sort_keys=False)}, "Dev Malhotra", p.now + SOON)


def _window(p: Platform) -> None:
    _setting(p, "late_scan_window_min", 4, "Loader: finish faster by waiting less for late scans")


def _sign(p: Platform) -> None:
    _edit(
        p,
        "sql/03_on_time.sql",
        "+ to_minutes(",
        "- to_minutes(",
        "On-time rule: match the wording of the contract",
        "Asha Pillai",
    )


def _partner(p: Platform) -> None:
    if p.outside.renamed_event_hubs:
        raise ValueError("this is already broken; fix it first")
    p.outside.renamed_event_hubs = ("LKO",)
    p.partner_news.append(
        {
            "id": f"FEED-{40 + len(p.partner_news)}",
            "date": utc(p.now + SOON),
            "type": "contract",
            "service": "partner_scans",
            "description": "Scan feed 3.0: event names are now written in title case",
            "affected": ["LKO"],
        }
    )


def _access(p: Platform) -> None:
    if not p.outside.loader_can_read:
        raise ValueError("this is already broken; fix it first")
    p.outside.loader_can_read = False
    p.audit.append(_policy(p, "REMOVE"))


def _policy(p: Platform, action: str) -> dict:
    delta = {"action": action, "role": "roles/bigquery.dataViewer", "member": f"serviceAccount:{LOADER_IDENTITY}"}
    return {
        "insertId": f"iam-{len(p.audit) + 1}",
        "timestamp": utc(p.now + SOON),
        "severity": "NOTICE",
        "protoPayload": {
            "methodName": "SetIamPolicy",
            "resourceName": "projects/parcels/datasets/partner/tables/partner_scans",
            "authenticationInfo": {"principalEmail": "security@parcels.example"},
            "serviceData": {"policyDelta": {"bindingDeltas": [delta]}},
        },
    }


FAULTS = {
    f.id: f
    for f in (
        Fault(
            "timestamps", "Break the timestamp code", "A commit drops the local-time conversion. No error appears.", _timestamps
        ),
        Fault("window", "Change a setting", "The loader now waits 4 minutes for late scans, not 60.", _window),
        Fault("sign", "Flip the on-time rule", "One plus sign in the SQL becomes a minus.", _sign),
        Fault("partner", "Let the partner change its format", "One hub's event names get a new spelling.", _partner),
        Fault("access", "Take away a permission", "The loader can no longer read the partner's table.", _access),
    )
}


def noise(p: Platform, on: bool) -> None:
    """Loud, harmless errors: the partner limits requests, and nearly every retry works."""
    if on and not p.outside.throttled_hub:
        p.partner_news.append(
            {
                "id": f"NOTE-{40 + len(p.partner_news)}",
                "date": utc(p.now + timedelta(minutes=8)),
                "type": "dependency",
                "service": "partner_scans",
                "description": "New request limits are in force; clients may see HTTP 429 and should retry",
            }
        )
    p.outside.throttled_hub = "JAI" if on else None


def repair_outside(p: Platform) -> list[str]:
    """What a person does when the fix is not in our repository: ask the partner, or give the access back."""
    done = []
    if p.outside.renamed_event_hubs:
        p.outside.renamed_event_hubs = ()
        p.partner_news.append(
            {
                "id": f"FEED-{40 + len(p.partner_news)}",
                "date": utc(p.now + SOON),
                "type": "contract",
                "service": "partner_scans",
                "description": "Scan feed 3.0 is withdrawn: event names are written as agreed again",
                "affected": ["LKO"],
            }
        )
        done.append("the partner went back to the agreed event names")
    if not p.outside.loader_can_read:
        p.outside.loader_can_read = True
        p.audit.append(_policy(p, "ADD"))
        done.append("the loader can read the partner's table again")
    return done
