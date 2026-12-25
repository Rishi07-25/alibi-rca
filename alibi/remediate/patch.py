"""Proposed patches, as text. Nothing here writes to a repository or a bundle; a person applies a patch or doesn't."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from alibi.gateway import ReadOnlyGateway
from alibi.investigate.lineage import norm

_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")
_SETTING = re.compile(r"""^(\s*(?:-\s+)?["']?)([A-Za-z_][\w.\-]*)(["']?\s*[:=]\s*)(["']?)([^"'#,]*?)(["']?)(\s*,?\s*(?:#.*)?)$""")
_MASKED = re.compile(r"<[A-Z][A-Z_]*_\d+>")


@dataclass(frozen=True)
class ConfigEdit:
    path: str
    line: int
    key: str
    patch: str
    evidence_id: str


def reverse_diff(diff: str) -> str | None:
    """The patch that undoes ``diff``. Hunk sizes are recounted from the body, because hand-made diffs get them wrong."""
    out: list[str] = []
    old_path = None
    lines = diff.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+) b/(.+)$", ln)
            out.append(f"diff --git a/{m.group(2)} b/{m.group(1)}" if m else ln)
        elif ln.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old_path, new_path = ln[4:].split("\t")[0], lines[i + 1][4:].split("\t")[0]
            out += [f"--- {_side(new_path, 'a')}", f"+++ {_side(old_path, 'b')}"]
            i += 1
        elif m := _HUNK.match(ln):
            body, i = _hunk_body(lines, i + 1)
            swapped = _swap(body)
            removed = sum(x[:1] in ("-", " ") for x in swapped)
            added = sum(x[:1] in ("+", " ") for x in swapped)
            out.append(f"@@ -{m.group(2)},{removed} +{m.group(1)},{added} @@{m.group(3)}")
            out += swapped
            continue
        i += 1
    return "\n".join(out) + "\n" if old_path is not None and any(x.startswith("@@") for x in out) else None


def _side(path: str, side: str) -> str:
    return path if path == "/dev/null" else f"{side}/{re.sub(r'^[ab]/', '', path)}"


def _hunk_body(lines: list[str], start: int) -> tuple[list[str], int]:
    i = start
    while i < len(lines) and lines[i][:1] in (" ", "+", "-", "\\", "") and not lines[i].startswith("--- "):
        if lines[i] == "" and all(not x for x in lines[i:]):
            break
        i += 1
    return [ln or " " for ln in lines[start:i]], i


def _swap(body: list[str]) -> list[str]:
    out: list[str] = []
    removed: list[str] = []
    added: list[str] = []
    for ln in body:
        if ln[:1] == "+":
            removed.append("-" + ln[1:])
        elif ln[:1] == "-":
            added.append("+" + ln[1:])
        else:
            out += removed + added + [ln]
            removed, added = [], []
    return out + removed + added


def changed_files(patch: str) -> list[str]:
    paths = re.findall(r"^(?:\+\+\+|---) [ab]/(\S+)", patch, re.M)
    return list(dict.fromkeys(paths))


def changed_lines(patch: str) -> int:
    return sum(1 for ln in patch.splitlines() if ln[:1] in "+-" and ln and not ln.startswith(("+++ ", "--- ")))


def has_masked_values(patch: str) -> bool:
    return bool(_MASKED.search(patch))


def text_patch(path: str, before: str, after: str) -> str:
    body = difflib.unified_diff(before.splitlines(), after.splitlines(), f"a/{path}", f"b/{path}", lineterm="")
    return f"diff --git a/{path} b/{path}\n" + "\n".join(body) + "\n"


def new_file_patch(path: str, text: str) -> str:
    lines = text.rstrip("\n").splitlines()
    head = [
        f"diff --git a/{path} b/{path}",
        "new file mode 100644",
        "--- /dev/null",
        f"+++ b/{path}",
        f"@@ -0,0 +1,{len(lines)} @@",
    ]
    return "\n".join(head + [f"+{ln}" for ln in lines]) + "\n"


def remove_file_patch(path: str, text: str) -> str:
    lines = text.rstrip("\n").splitlines()
    head = [
        f"diff --git a/{path} b/{path}",
        "deleted file mode 100644",
        f"--- a/{path}",
        "+++ /dev/null",
        f"@@ -1,{len(lines)} +0,0 @@",
    ]
    return "\n".join(head + [f"-{ln}" for ln in lines]) + "\n"


def config_edit(
    gw: ReadOnlyGateway, files: list[str], wrong: str, right: str, summary: str, key_hint: str | None = None
) -> ConfigEdit | None:
    """The one-line edit that puts a setting back, if exactly one line in the config files can be the setting.

    A line qualifies when it holds the wrong value now and its key is the one the replay material names, or shares a
    word with the change's own description. Two candidates mean the file is ambiguous, so no edit is proposed."""
    words = {w for w in norm(summary).split("_") if len(w) > 3}
    found: list[ConfigEdit] = []
    for path in files:
        text = gw.read_text(path)
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            m = _SETTING.match(ln)
            if m is None or m.group(5).strip() != wrong.strip():
                continue
            key = m.group(2)
            if key_hint is not None and norm(key) != norm(key_hint):
                continue
            if key_hint is None and not words & set(norm(key).split("_")):
                continue
            fixed = f"{m.group(1)}{key}{m.group(3)}{m.group(4)}{right.strip()}{m.group(6)}{m.group(7)}"
            new = "\n".join([*lines[:i], fixed, *lines[i + 1 :]])
            found.append(ConfigEdit(path, i + 1, key, text_patch(path, text, new), gw.store.line_id(path, i + 1)))
    return found[0] if len(found) == 1 else None
