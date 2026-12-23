"""Rule 3: no hard-coding. The agent code and playbooks contain none of the simulator's names, IDs or answers."""

from __future__ import annotations

import re
from pathlib import Path

from simulator import platform

ROOT = Path(__file__).resolve().parents[1]


# The CLI is a thin command layer that also drives the simulator and evaluation; the agent is everything else.
AGENT_FILES = [p for p in (ROOT / "alibi").rglob("*.py") if p.name != "cli.py"]


def _agent_text() -> str:
    parts = [p.read_text() for p in AGENT_FILES]
    parts += [p.read_text() for p in (ROOT / "playbooks").glob("*.yaml")]
    parts += [p.read_text() for p in (ROOT / "prompts").glob("*.md")]
    parts += [(ROOT / "alibi" / "ui" / "static" / name).read_text() for name in ("index.html", "app.js")]
    parts.append((ROOT / "config" / "alibi.yaml").read_text())
    return "\n".join(parts)


def test_no_simulator_names_in_agent() -> None:
    text = _agent_text().lower()
    names = [c for c, _ in platform.CITIES] + [city for _, city in platform.CITIES] + platform.PARTNERS + platform.LANDING
    names += platform.PARSER + platform.DELIVERIES + platform.KPI + platform.KPI_METRIC + platform.CONSUMERS + platform.REGIONS
    names += ["promise_service", "grace_minutes", "batch_window_minutes", "delivery_slack_min", "rows_landed", "null_ts_rate"]
    found = [n for n in names if re.search(rf"\b{re.escape(n.lower())}\b", text)]
    assert not found, f"simulator names in agent code: {found}"


def test_no_incident_or_answer_lookups() -> None:
    text = _agent_text()
    for pattern in (
        r"\bdev_\w+",
        r"\bho_\w+",
        r"running_example",
        r"\btruth\b",
        r"\bEVT-\d",
        r"\bCFG-\d",
        r"\bIAM-\d",
        r"\bSCH-\d",
        r"\bGCP-\d",
        r"expected_level",
        r"root_cause_ids",
        "IST",
        "330",
    ):
        assert not re.search(pattern, text), f"pattern {pattern!r} found in agent code"


def test_agent_does_not_import_simulator_or_evaluation() -> None:
    for py in AGENT_FILES:
        src = py.read_text()
        assert "import simulator" not in src and "from simulator" not in src, py
        assert "from evaluation" not in src and "import evaluation" not in src, py
