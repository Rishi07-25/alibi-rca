"""Turn a playbook's remediation options into concrete proposed changes for one suspect.

Everything is read from the evidence: the diff, the old and new value, the config line, the role that was removed.
The playbook says which kinds of fix suit a failure class and in what order; code decides which of them fit.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from alibi.bundle.records import Change
from alibi.detect.detector import failed
from alibi.investigate.lineage import norm
from alibi.investigate.suspects import Suspect
from alibi.playbooks import RemediationOption
from alibi.remediate.adapt import Adapter, infer_adapter
from alibi.remediate.patch import (
    ConfigEdit,
    changed_files,
    changed_lines,
    config_edit,
    new_file_patch,
    remove_file_patch,
    reverse_diff,
)
from alibi.remediate.rehearse import adapter_file
from alibi.replay.runner import Artifact
from alibi.report.package import ProposedAction
from alibi.timeutil import iso

if TYPE_CHECKING:
    from alibi.agent import Run

CHANGE_TYPES = {
    "commit": "code",
    "deploy": "code",
    "infra": "infrastructure",
    "permission": "permission",
    "data": "data",
}
_ROLE = re.compile(r"\broles?/[\w.\-/]+")
_ACCOUNT = re.compile(r"\b(?:sa-[\w\-]+|[\w.\-]+@[\w.\-]+|serviceAccount:\S+)")


@dataclass
class Facts:
    """What the evidence says about one suspect that a fix can use."""

    suspect: Suspect
    change: Change | None
    text: str
    undo_patch: str | None = None
    adapter: Adapter | None = None
    adapter_note: str = ""
    edit: ConfigEdit | None = None
    owner: str | None = None
    failed_jobs: dict[str, int] = field(default_factory=dict)
    failed_evidence: list[str] = field(default_factory=list)

    def have(self) -> set[str]:
        c = self.change
        facts = {
            "diff": self.undo_patch is not None,
            "old_value": bool(c and c.before is not None and c.after is not None),
            "recorded_change": c is not None,
            "external_event": self.suspect.source == "event",
            "adapter": self.adapter is not None,
        }
        return {k for k, ok in facts.items() if ok}


@dataclass
class Candidate:
    option: RemediationOption
    action: ProposedAction
    facts: Facts
    rollback_patch: str | None
    rollback_steps: list[str]
    assumes: str | None = None  # what the rehearsal takes for granted

    @property
    def undo(self) -> list[str]:
        return [] if self.adapters else [self.facts.suspect.id]

    @property
    def adapters(self) -> list[Adapter]:
        return [self.facts.adapter] if self.action.action == "adapt_input" and self.facts.adapter else []


def gather(run: Run, s: Suspect) -> Facts:
    assert run.bundle and run.gw
    change = next((c for c in run.bundle.changes if c.id == s.id), None)
    text = "\n".join([s.summary, s.kind, change.diff if change else ""])
    f = Facts(s, change, text, owner=owner_of(run, s.component))
    if change and change.diff:
        f.undo_patch = reverse_diff(change.diff)
    kit = run.replay.kit
    own = kit.artifacts_for(s.id) if kit else set()
    artifact = kit.artifacts[min(own)] if kit and own else None
    if change and change.diff and any(not same_change(change.diff, kit.artifacts[i]) for i in own if kit):
        f.undo_patch = None  # the rehearsal would test another edit than the patch makes, so no patch is offered
    if artifact and artifact.kind == "table":
        f.adapter, f.adapter_note = infer_adapter(artifact.target, artifact.before, artifact.after)
    if change and change.before is not None and change.after is not None:
        hint = artifact.target if artifact and artifact.kind == "config" else None
        f.edit = config_edit(run.gw, run.bundle.config_files, change.after, change.before, change.summary, hint)
    scope = {norm(x) for x in s.scope}
    for r in run.bundle.runs:
        if not r.started_at or not s.ts or r.started_at < s.ts or not failed(r.status):
            continue
        if run.graph.resolve(r.job) != s.node or (scope and r.segment and norm(r.segment) not in scope):
            continue
        f.failed_jobs[r.job] = f.failed_jobs.get(r.job, 0) + 1
        if len(f.failed_evidence) < 2:
            f.failed_evidence.append(r.evidence_id)
    return f


def same_change(diff: str, artifact: Artifact) -> bool:
    """Do the recorded diff and the replay material describe the same edit? Only a diff of that very file can tell.

    The replay copy may be written a little differently, so the words that went and came are compared, not whole lines.
    """
    name = artifact.target.rsplit("/", 1)[-1]
    if artifact.kind != "sql" or name not in {f.rsplit("/", 1)[-1] for f in changed_files(diff)}:
        return True
    gone, came, inside = [], [], False
    for line in diff.splitlines():
        if line.startswith(("--- ", "+++ ", "diff --git ")):
            inside = line.split("\t")[0].rstrip().endswith(f"/{name}")
        elif inside and line[:1] in ("+", "-"):
            (came if line[0] == "+" else gone).append(line[1:])
    recorded, replayed = _edit("\n".join(gone), "\n".join(came)), _edit(artifact.before, artifact.after)
    return recorded == replayed or bool(recorded[0] & replayed[0] or recorded[1] & replayed[1])


def _edit(before: str, after: str) -> tuple[Counter, Counter]:
    old, new = (Counter(re.findall(r"\w+|[^\w\s]", text)) for text in (before, after))
    return old - new, new - old


def owner_of(run: Run, component: str | None) -> str | None:
    if run.bundle is None or not component:
        return None
    return next((e.owner for e in run.bundle.catalog if norm(e.component) == norm(component)), None)


def fitting(options: tuple[RemediationOption, ...], f: Facts) -> list[RemediationOption]:
    have = f.have()
    fit = [o for o in options if set(o.needs) <= have and (o.match is None or o.match.search(f.text))]
    if any(o.action in ("revert_change", "restore_value") for o in fit):  # an exact reversal beats "find what it replaced"
        fit = [o for o in fit if o.action != "reverse_recorded_change" or o.outside]
    return [o for o in fit if o.action != "escalate"] or fit  # a hand-over only when nothing better fits


def build(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    """Fill in one option. Unknown actions in a playbook become a hand-over, never a guess."""
    maker = _MAKERS.get(option.action, _escalate)
    c = maker(option, f, onset)
    c.action.evidence_ids = list(dict.fromkeys(c.action.evidence_ids or f.suspect.evidence[:2] + f.failed_evidence[:1]))
    return c


def _action(option: RemediationOption, f: Facts, change_type: str, title: str, steps: list[str], **extra) -> ProposedAction:
    s = f.suspect
    return ProposedAction(
        action=option.action,
        change_type=change_type,  # type: ignore[arg-type]
        title=title,
        why=option.why,
        fixes=s.id,
        component=_component(s),
        repository_path=extra.pop("repository_path", None),
        steps=steps,
        made_by="someone outside the team" if option.outside else "our team",
        owner=f.owner,
        evidence_ids=extra.pop("evidence_ids", []),
        **extra,
    )


def _kind(f: Facts) -> str:
    return CHANGE_TYPES.get(f.suspect.kind, "configuration")


def _place(f: Facts) -> str:
    return _component(f.suspect) or "what that line describes"


def _component(s: Suspect) -> str | None:
    """Where the fix goes. A line that a model picked names its writer or its file, which is not a component."""
    return None if s.source == "model_lead" and s.node is None else s.component


def _revert_change(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    assert f.undo_patch and f.change
    files = changed_files(f.undo_patch)
    where = files[0] if len(files) == 1 else f"{len(files)} files"
    action = _action(
        option,
        f,
        "code",
        f"Revert {f.suspect.id} in {where}",
        [
            f"Put proposed_fix.patch on a branch of the repository that holds {', '.join(files[:3])}, and check it with git apply --check",
            "Open a normal pull request and get it reviewed",
            f"Release {_place(f)} the usual way",
        ],
        repository_path=", ".join(files),
        patch=f.undo_patch,
        lines_changed=changed_lines(f.undo_patch),
    )
    return Candidate(
        option,
        action,
        f,
        reverse_diff(f.undo_patch),
        [f"Apply rollback.patch, which brings {f.suspect.id} back, and release again"],
    )


def _restore_value(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    c = f.change
    assert c and c.before is not None and c.after is not None
    setting = f.edit.key if f.edit else None
    name = setting or "the setting"
    extra: dict = {"setting": setting, "current_value": c.after, "proposed_value": c.before}
    steps = [f"Change {name} on {_place(f)} from {c.after} to {c.before}"]
    back = None
    if f.edit:
        extra |= {"repository_path": f.edit.path, "patch": f.edit.patch, "lines_changed": changed_lines(f.edit.patch)}
        extra["evidence_ids"] = [*f.suspect.evidence[:1], f.edit.evidence_id]
        steps = [
            f"Put proposed_fix.patch on a branch: it changes one line in {f.edit.path}",
            "Get it reviewed, then deploy the config",
        ]
        back = reverse_diff(f.edit.patch)
    else:
        steps.insert(0, f"Find where the value is set. The change record ({c.id}) says: “{c.summary}”")
    title = f"Set {name} back to {c.before} on {_place(f)}"
    return Candidate(
        option, _action(option, f, _kind(f), title, steps, **extra), f, back, [f"Set {name} to {c.after} again, as it is now"]
    )


def _reverse_recorded(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    s = f.suspect
    if option.outside:
        title, kind = f"Ask the owner of {_place(f)} to reverse {s.id} or send a mapping", "escalation"
        steps = [
            f"Send them this report. The change was: “{s.summary}”",
            "Ask for the old format back, or for an exact list of old and new values",
            "Keep the affected data out of reports until they answer",
        ]
    elif s.kind == "deploy":
        title, kind = f"Roll {_place(f)} back to the release before {s.id}", "code"
        steps = ["List what else that release contains", f"Redeploy the release before {s.id} the usual way"]
    else:
        title, kind = f"Reverse {s.id} on {_place(f)}", _kind(f)
        steps = [f"Look up what {s.id} replaced. The record says: “{s.summary}”", "Put back only that, and get it reviewed"]
    back = [
        f"Ask the owner of {_place(f)} to go back to the format of {s.id}"
        if option.outside
        else f"Make the change in {s.id} again"
    ]
    return Candidate(option, _action(option, f, kind, title, steps), f, None, back)


def _restore_access(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    s = f.suspect
    role, account = _ROLE.search(s.summary), _ACCOUNT.search(s.summary)
    if role and account:
        what = f"{role.group()} to {account.group()}"
        title, steps = f"Give {what.replace(' to ', ' back to ')}", [f"Grant {what}, on the same resource as before {s.id}"]
        back = [f"Remove {role.group()} from {account.group()} again"]
    else:
        title, steps = f"Restore the access that {s.id} removed on {_place(f)}", [f"Reverse only this: “{s.summary}”"]
        back = [f"Remove the restored access again, as {s.id} did"]
    steps = [f"Ask whoever approved {s.id} why the access was removed", *steps, "Run the failed job again"]
    return Candidate(option, _action(option, f, "permission", title, steps), f, None, back)


def _update_credential(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    jobs = ", ".join(sorted(f.failed_jobs)[:3]) or _place(f)
    steps = [
        f"Get the credential that was issued with {f.suspect.id} from its owner",
        f"Store it in the secret store that {jobs} reads from. Never paste it into code, a ticket or this report",
        "Leave the old credential switched off",
        "Run the failed job again",
    ]
    action = _action(option, f, "permission", f"Move {jobs} to the new credential", steps)
    return Candidate(
        option, action, f, None, ["Point the job at the previous secret version. It stays broken until a valid credential is set"]
    )


def _adapt_input(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    a = f.adapter
    assert a is not None
    path = adapter_file(a)
    action = _action(
        option,
        f,
        "code",
        f"Accept the new format of {a.table} before the pipeline reads it",
        [
            f"Add {path} from proposed_fix.patch. It converts: {'; '.join(a.notes)}",
            f"Run it as the first pipeline step, before anything reads {a.table}. Values in the old format pass through unchanged",
            "The SQL is written for DuckDB; check the conversion functions if your warehouse is a different one",
            f"Agree on the format with the owner of {_place(f)}",
        ],
        repository_path=path,
        patch=new_file_patch(path, a.sql),
        lines_changed=len(a.sql.splitlines()),
    )
    return Candidate(option, action, f, remove_file_patch(path, a.sql), [f"Remove {path} from the pipeline"])


def _correct_data(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    since = f" since {onset}" if onset else ""
    steps = [
        f"Hold back new rows into {_place(f)} that show the same fault, and count them",
        f"Ask the source to send the rows{since} again, with the evidence below",
        "Load the corrected rows over the bad ones, keeping a copy of the bad ones",
    ]
    action = _action(option, f, "data", f"Get the bad rows in {_place(f)} sent again, then reload them", steps)
    return Candidate(
        option,
        action,
        f,
        None,
        ["Put back the copy of the rows taken before the reload"],
        "the source sends the rows again, correct and complete",
    )


def _reduce_load(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    since = f" since {onset}" if onset else ""
    steps = [
        f"Lower the request rate to {_place(f)} below the limit that the provider now enforces, and wait longer after each refusal",
        f"Fetch the data missed{since} again, slowly",
        "Ask the provider for the agreed limit, or for a higher one",
    ]
    title = f"Slow down requests to {_place(f)}, then fetch the missed data again"
    return Candidate(
        option,
        _action(option, f, "configuration", title, steps),
        f,
        None,
        ["Set the request rate back to its present value"],
        "all of the missed data can be fetched again",
    )


def _wait(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    steps = [
        f"Follow the provider's event {f.suspect.id}, and open a support case if there isn't one",
        "Pause the affected jobs, so that they stop failing and retrying",
        "When the event is closed, start the jobs again and load the missed data",
    ]
    title = f"Wait for {_place(f)}'s provider to recover, then load the missed data"
    action = _action(option, f, "wait", title, steps)
    return Candidate(
        option, action, f, None, ["Start the paused jobs again"], "the provider recovers and the missed data can be loaded"
    )


def _escalate(option: RemediationOption, f: Facts, onset: str | None) -> Candidate:
    steps = ["Send the owner this report and its evidence", "Agree on who looks at it and by when"]
    return Candidate(option, _action(option, f, "escalation", f"Hand this to the owner of {_place(f)}", steps), f, None, [])


_MAKERS = {
    "revert_change": _revert_change,
    "restore_value": _restore_value,
    "reverse_recorded_change": _reverse_recorded,
    "restore_access": _restore_access,
    "update_credential": _update_credential,
    "adapt_input": _adapt_input,
    "correct_data": _correct_data,
    "reduce_load": _reduce_load,
    "wait_for_provider": _wait,
    "escalate": _escalate,
}


def onset_text(run: Run) -> str | None:
    return iso(run.det.onset) if run.det and run.det.onset else None
