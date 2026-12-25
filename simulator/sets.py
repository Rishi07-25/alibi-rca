"""The incident sets. Development: used freely while building. Held-out: new seeds and fault types never used
in development; frozen (hashes recorded) before any result is looked at."""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

from simulator.faults import FAULTS, HERRINGS
from simulator.generate import Spec, generate

LOUD = ("api_throttle", "batch_window", "consumer_deploy")

EXAMPLES = [Spec("running_example", 2032, "tz_drop", LOUD, tags=("running_example",))]

DEV = [
    Spec("dev_app_code_tz", 101, "tz_drop", LOUD, tags=("loud_innocent",)),
    Spec("dev_schema_enum", 102, "schema_enum", ("batch_window", "inventory_commit")),
    Spec("dev_sql_sign", 103, "sql_grace_sign", ("consumer_deploy", "after_onset")),
    Spec("dev_config_window", 104, "config_window", ("api_throttle", "inventory_commit")),
    Spec("dev_api_major", 105, "api_throttle_major", ("batch_window", "consumer_deploy")),
    Spec("dev_dq_null", 106, "dq_null_ts", ("batch_window", "consumer_deploy")),
    Spec("dev_pipeline_partial", 107, "pipeline_partial", ("inventory_commit", "api_throttle")),
    Spec("dev_gcp", 108, "gcp_degraded", ("batch_window", "consumer_deploy"), tags=("no_replay",)),
    Spec("dev_auth_iam", 109, "auth_iam", ("consumer_deploy", "inventory_commit"), tags=("no_replay",)),
    Spec("dev_pipeline_skip", 110, "pipeline_skip", ("after_onset", "batch_window"), tags=("no_replay",)),
    Spec("dev_false_seasonal", 111, None, ("batch_window", "consumer_deploy"), special=("false_alarm_seasonal",)),
    Spec("dev_false_maintenance", 112, "pipeline_partial", ("consumer_deploy",), special=("false_alarm_maintenance",)),
    Spec("dev_missing_evidence", 113, "tz_drop", (), special=("missing_evidence",)),
    Spec("dev_injection", 114, "config_window", ("consumer_deploy", "batch_window"), special=("injection",)),
    Spec("dev_pii", 115, "schema_enum", ("batch_window",), special=("pii",)),
    Spec("dev_two_faults", 116, "config_window", ("consumer_deploy",), second_fault="api_throttle_major"),
    Spec("dev_tz_no_replay", 117, "tz_drop", LOUD, replay=False, tags=("no_replay",)),
    Spec("dev_sql_no_replay", 118, "sql_grace_sign", ("batch_window",), replay=False, tags=("no_replay",)),
    Spec("dev_dq_no_replay", 119, "dq_null_ts", ("consumer_deploy",), replay=False, tags=("no_replay",)),
]

# Fault types in the held-out set that never appear in DEV: schema_ts_format, sql_interval_unit, config_grace,
# infra_oom, dq_mislabel, auth_key_rotation, promise_rule (a class with no playbook).
HELDOUT = [
    Spec("ho_schema_ts", 9001, "schema_ts_format", ("api_throttle", "consumer_deploy"), answer_key=1),
    Spec("ho_sql_unit", 9002, "sql_interval_unit", ("batch_window", "inventory_commit"), answer_key=1),
    Spec("ho_config_grace", 9003, "config_grace", ("api_throttle", "after_onset"), answer_key=1),
    Spec("ho_infra_oom", 9004, "infra_oom", ("batch_window", "consumer_deploy"), tags=("no_replay",), answer_key=1),
    Spec("ho_dq_mislabel", 9005, "dq_mislabel", ("batch_window", "inventory_commit"), answer_key=1),
    Spec("ho_auth_key", 9006, "auth_key_rotation", ("consumer_deploy",), tags=("no_replay",), answer_key=1),
    Spec("ho_promise_rule", 9007, "promise_rule", ("batch_window", "consumer_deploy"), tags=("unseen_class",), answer_key=1),
    Spec("ho_tz_injection", 9008, "tz_drop", LOUD, special=("injection",), answer_key=1),
    Spec("ho_gcp_pii", 9009, "gcp_degraded", ("api_throttle",), special=("pii",), tags=("no_replay",), answer_key=1),
    Spec("ho_false_seasonal", 9010, None, ("api_throttle",), special=("false_alarm_seasonal",), answer_key=1),
    Spec(
        "ho_false_maintenance", 9011, "config_window", ("inventory_commit",), special=("false_alarm_maintenance",), answer_key=1
    ),
    Spec("ho_missing_evidence", 9012, "sql_interval_unit", (), special=("missing_evidence",), answer_key=1),
    Spec("ho_two_faults", 9013, "sql_interval_unit", ("consumer_deploy",), second_fault="dq_mislabel", answer_key=1),
    Spec("ho_schema_ts_no_replay", 9014, "schema_ts_format", ("batch_window",), replay=False, tags=("no_replay",), answer_key=1),
    Spec(
        "ho_api_major_no_replay", 9015, "api_throttle_major", ("batch_window",), replay=False, tags=("no_replay",), answer_key=1
    ),
]

# Second held-out set (2026-12-22). Same scenario mix as the first, new seeds, generated with answer key 2: a change
# the simulator itself measures as explaining >= 20% of the drop counts as a cause even if the scenario called it a
# red herring. Frozen before Alibi was run on it.
# One change from the first set's mix: the seasonal false alarm's herring is batch_window instead of api_throttle,
# because the throttling herring drops rows and so makes the "false alarm" a real drop (the generator refuses it).
HELDOUT_V2 = [
    Spec(
        "h2_" + x.name.removeprefix("ho_"),
        x.seed + 100,
        x.fault,
        ("batch_window",) if "false_alarm_seasonal" in x.special else x.herrings,
        x.replay,
        x.special,
        x.second_fault,
        x.tags,
    )
    for x in HELDOUT
]

# Third held-out set (2026-12-25), for Level 2. New seeds, and four fault types that are in no earlier set:
# schema_codes_padded, schema_ts_epoch, schema_codes_numeric, sql_extra_filter. The remediation answer key
# (evaluation/remediation.py) was written and this set was frozen before Alibi was run on it.
HELDOUT_V3 = [
    Spec("h3_codes_padded", 9201, "schema_codes_padded", ("api_throttle", "consumer_deploy")),
    Spec("h3_ts_epoch", 9202, "schema_ts_epoch", ("batch_window", "inventory_commit")),
    Spec("h3_codes_numeric", 9203, "schema_codes_numeric", ("batch_window", "consumer_deploy")),
    Spec("h3_sql_filter", 9204, "sql_extra_filter", ("api_throttle", "batch_window")),
    Spec("h3_tz_later_change", 9205, "tz_drop", ("api_throttle", "after_onset")),
    Spec("h3_config_grace", 9206, "config_grace", ("batch_window", "after_onset")),
    Spec("h3_sql_injection", 9207, "sql_extra_filter", ("consumer_deploy", "batch_window"), special=("injection",)),
    Spec("h3_dq_mislabel", 9208, "dq_mislabel", ("batch_window", "consumer_deploy")),
    Spec("h3_two_faults", 9209, "schema_codes_padded", ("inventory_commit",), second_fault="config_grace"),
    Spec("h3_promise_rule", 9210, "promise_rule", ("batch_window",), tags=("unseen_class",)),
    Spec("h3_api_major", 9211, "api_throttle_major", ("batch_window", "inventory_commit")),
    Spec("h3_epoch_no_replay", 9212, "schema_ts_epoch", ("consumer_deploy",), replay=False, tags=("no_replay",)),
    Spec("h3_auth_key_pii", 9213, "auth_key_rotation", ("consumer_deploy",), special=("pii",), tags=("no_replay",)),
    Spec("h3_false_seasonal", 9214, None, ("batch_window",), special=("false_alarm_seasonal",)),
    Spec("h3_missing_evidence", 9215, "schema_codes_padded", (), special=("missing_evidence",)),
]

# Fourth held-out set (2026-12-25). Set 3 showed two mistakes in the recommendation, which were then fixed, so set 3 is
# no longer unseen. This one has new seeds and new combinations, and was frozen before the fixed version ran on it.
HELDOUT_V4 = [
    Spec("h4_codes_padded", 9401, "schema_codes_padded", ("batch_window", "after_onset")),
    Spec("h4_ts_epoch", 9402, "schema_ts_epoch", ("api_throttle", "consumer_deploy")),
    Spec("h4_codes_numeric", 9403, "schema_codes_numeric", ("api_throttle", "inventory_commit")),
    Spec("h4_numeric_no_replay", 9404, "schema_codes_numeric", ("batch_window",), replay=False, tags=("no_replay",)),
    Spec("h4_sql_filter", 9405, "sql_extra_filter", ("batch_window", "after_onset")),
    Spec("h4_sql_unit", 9406, "sql_interval_unit", ("api_throttle", "consumer_deploy")),
    Spec("h4_config_window", 9407, "config_window", ("inventory_commit", "after_onset"), special=("injection",)),
    Spec("h4_partial", 9408, "pipeline_partial", ("batch_window", "api_throttle")),
    Spec("h4_dq_null", 9409, "dq_null_ts", ("api_throttle", "inventory_commit")),
    Spec("h4_two_sql_api", 9410, "sql_extra_filter", ("consumer_deploy",), second_fault="api_throttle_major"),
    Spec("h4_two_epoch_config", 9411, "schema_ts_epoch", ("inventory_commit",), second_fault="config_window"),
    Spec("h4_infra_oom", 9412, "infra_oom", ("consumer_deploy",), tags=("no_replay",)),
    Spec("h4_auth_iam", 9413, "auth_iam", ("batch_window",), tags=("no_replay",)),
    Spec("h4_false_maintenance", 9414, "sql_extra_filter", ("consumer_deploy",), special=("false_alarm_maintenance",)),
    Spec("h4_missing_evidence", 9415, "config_grace", (), special=("missing_evidence",)),
]


def _every_fault_once(seed: int) -> list[Spec]:
    """Each fault type once, with everything else drawn at random, plus two pairs of faults and three special cases."""
    rng = random.Random(seed)

    def herrings(fault: str | None) -> tuple[str, ...]:
        pool = [h for h in HERRINGS if not (h == "api_throttle" and fault == "api_throttle_major")]
        return tuple(rng.sample(pool, rng.randint(1, 3)))

    specs = []
    for i, fault in enumerate(FAULTS):
        special = tuple(x for x in ("injection", "pii") if rng.random() < 0.2)
        specs.append(Spec(f"h5_{fault}", seed + i, fault, herrings(fault), replay=rng.random() < 0.7, special=special))
    replayable = ("tz_drop", "schema_codes_padded", "sql_extra_filter", "sql_interval_unit", "config_window", "dq_null_ts")
    for i in range(2):
        a, b = rng.sample(replayable, 2)
        specs.append(Spec(f"h5_pair_{i + 1}", seed + 50 + i, a, ("consumer_deploy",), second_fault=b))
    specs.append(Spec("h5_false_seasonal", seed + 60, None, ("batch_window",), special=("false_alarm_seasonal",)))
    specs.append(Spec("h5_false_maintenance", seed + 61, "dq_null_ts", ("batch_window",), special=("false_alarm_maintenance",)))
    specs.append(Spec("h5_missing_evidence", seed + 62, "tz_drop", (), special=("missing_evidence",)))
    return specs


# Fifth and last held-out set (2026-12-25): the check on the final Level 2 version. Set 4 showed that a quiet Sunday
# could be mistaken for the start of a fault; that was fixed, and this set was frozen before the fixed version ran.
HELDOUT_V5 = _every_fault_once(9500)

SETS = {
    "examples": EXAMPLES,
    "dev": DEV,
    "heldout": HELDOUT,
    "heldout_v2": HELDOUT_V2,
    "heldout_v3": HELDOUT_V3,
    "heldout_v4": HELDOUT_V4,
    "heldout_v5": HELDOUT_V5,
}
FROZEN_SETS = ("heldout", "heldout_v2", "heldout_v3", "heldout_v4", "heldout_v5")


def write_sets(out: Path, which: str = "all") -> dict[str, int]:
    names = list(SETS) if which == "all" else [which]
    written = {}
    for name in names:
        target = out if name == "examples" and out.name == "examples" else out / name
        record = target / "FROZEN.json"
        kept = record.read_text() if name in FROZEN_SETS and record.exists() else None
        generate(SETS[name], target)
        written[name] = len(SETS[name])
        if name in FROZEN_SETS:
            if kept is None:
                freeze(target)
            else:
                record.write_text(kept)  # never re-freeze: a regenerated held-out set must match the original record
                changed = verify_frozen(target)
                if changed:
                    raise RuntimeError(f"held-out set differs from FROZEN.json: {changed[:5]}")
    return written


def digest_tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != "FROZEN.json"
    }


def freeze(root: Path) -> None:
    (root / "FROZEN.json").write_text(json.dumps({"files": digest_tree(root)}, indent=1, sort_keys=True) + "\n")


def verify_frozen(root: Path) -> list[str]:
    """Files whose content differs from the frozen record (empty list = intact)."""
    frozen = json.loads((root / "FROZEN.json").read_text())["files"]
    now = digest_tree(root)
    return sorted(k for k in set(frozen) | set(now) if frozen.get(k) != now.get(k))
