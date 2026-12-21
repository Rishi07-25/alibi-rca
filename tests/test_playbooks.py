"""A new failure class needs only a new playbook file."""

from __future__ import annotations

import shutil
from pathlib import Path

from alibi.agent import Options
from alibi.api import investigate
from alibi.config import PLAYBOOK_DIR, load_config
from alibi.playbooks import load_playbooks


def test_nine_classes_and_fallback() -> None:
    books = load_playbooks(PLAYBOOK_DIR)
    assert len([b for b in books.books if not b.fallback]) == 9
    assert books.fallback.id == "generic"


def test_new_class_is_a_new_file_only(bundles: Path, tmp_path: Path) -> None:
    pb = tmp_path / "playbooks"
    shutil.copytree(PLAYBOOK_DIR, pb)
    base = investigate(bundles / "running_example", tmp_path / "a", Options(config=load_config(), playbook_dir=pb))
    assert base.domain["id"] == "app_code"
    (pb / "clock_and_calendar.yaml").write_text(
        "id: clock_and_calendar\nname: Clock, calendar and time-handling defects\n"
        "description: time conversion and clock problems\nchange_kinds: [commit]\n"
        "signal_patterns: ['timestamp', 'to_utc', 'offset', 'timeparse']\n"
        "evidence_first: [{search: 'timestamp|offset', why: time handling}]\n"
        "tools: [search]\nreplay_actions: [revert_sql]\ncontrol: none\n"
    )
    pkg = investigate(bundles / "running_example", tmp_path / "b", Options(config=load_config(), playbook_dir=pb))
    assert pkg.domain["id"] == "clock_and_calendar"
    assert pkg.root_cause.suspect_id == base.root_cause.suspect_id


def test_unmatched_suspect_falls_back_to_generic() -> None:
    books = load_playbooks(PLAYBOOK_DIR)
    book, why = books.classify("business_rule", "promise cut-off rule")
    assert book.id == "generic" and "fallback" in why
