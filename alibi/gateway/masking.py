"""Masking of secrets and personal data. Runs inside the gateway, before text reaches anything else.

Placeholders are stable within one run (the same email always becomes ``<EMAIL_1>``) so that
correlation across files still works after masking.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

# A key word on its own ("password", "tokens") or ending a longer name ("DB_PASSWORD"), with the usual endings.
# In a longer name only the singular counts: "max_tokens" is a setting.
_WORDS = (
    r"(?:password|passwd|pwd|secret|api[_-]?key|apikey|access[_-]?key|client[_-]?secret|auth[_-]?token|token|credential"
    r"|account[_-]?key|shared[_-]?access[_-]?key)"
)
_KEY = (
    rf"(?i)(?:\b{_WORDS}s?|(?<=_){_WORDS}|(?<=[a-z0-9])(?:password|passwd))(?:[_-](?:access[_-]?key|key|value|string|raw|plain|b64|base64)){{0,3}}"
    r"(?![A-Za-z0-9_])[\"']?\s*[:=]\s*"
)
_NOT_SECRET_WORDS = frozenset({"true", "false", "null", "none"})
# what follows a longer name ("dbPassword: string") or a command-line flag in prose ("--password is required")
_TYPE_WORDS = frozenset({"str", "string", "bool", "boolean", "int", "undefined", "required", "optional"})
_PROSE_WORDS = frozenset({"a", "an", "and", "the", "is", "was", "are", "be", "or", "not", "for", "to", "of", "in", "on"})
_PROSE_WORDS |= {"flag", "option", "argument", "parameter", "must", "should", "can", "cannot", "has", "from", "with"}
# a dotted or snake_case name, which after a quoted key is code ('"update_credential": handlers.update_credential')
_CODE_NAME = re.compile(r"[A-Za-z]+(?:[_.][A-Za-z]+)+(?:\(\))?")
_AFTER_QUOTED_KEY = re.compile(r"[\"']\s*:\s*$")
_PLACEHOLDER = re.compile(r"<[A-Z_]+_\d+>")

# Every repeat that can be retried from many starting points is bounded, so that one long line cannot take
# quadratic time. Order matters: multi-line and structured secrets first, then generic key=value, then personal data.
_PATTERNS: list[tuple[str, re.Pattern[str], int]] = [
    (
        "PRIVATE_KEY",
        re.compile(  # a body never holds another BEGIN, so a run of BEGINs is not scanned again from each one
            r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----(?:(?!-----BEGIN ).){0,16384}?-----END [A-Z ]{0,40}PRIVATE KEY-----",
            re.S,
        ),
        0,
    ),
    # a key that was cut off: the lines after BEGIN that hold nothing but key material
    (
        "PRIVATE_KEY",
        re.compile(
            r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----(?:(?:\r?\n|\\r|\\n)+[ \t]{0,32}"
            r"(?:(?:Proc-Type|DEK-Info|Comment|Version):[^\n\\]{0,200}|[A-Za-z0-9+/=]{1,512}(?=[ \t\r]{0,32}(?:[\n\\\"']|$))))"
            r"{1,400}"
        ),
        0,
    ),
    # and one that lost its beginning
    (
        "PRIVATE_KEY",
        re.compile(
            r"(?m)(?:^[ \t]{0,32}[A-Za-z0-9+/=]{16,128}\n){0,100}(?:^[ \t]{0,32}[A-Za-z0-9+/=]{0,128})?"
            r"-----END [A-Z ]{0,40}PRIVATE KEY-----"
        ),
        0,
    ),
    ("SECRET", re.compile(r"(?i)\"private_key\"\s*:\s*\"([^\"]+)\""), 1),
    ("TOKEN", re.compile(r"\beyJ[A-Za-z0-9_-]{8,8192}\.[A-Za-z0-9_-]{8,8192}\.[A-Za-z0-9_-]{8,8192}\b"), 0),
    ("TOKEN", re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{12,})"), 1),
    ("SECRET", re.compile(r"(?i)\bauthorization[\"']?\s*[:=]\s*[\"']?(?:basic|token|apikey)\s+([A-Za-z0-9._~+/=-]{8,})"), 1),
    ("SECRET", re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b"), 0),
    ("SECRET", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), 0),
    ("SECRET", re.compile(r"\b(?:sk|pk|rk)[-_](?:live|test|ant|proj)?[-_]?[A-Za-z0-9_-]{16,8192}\b"), 0),
    ("SECRET", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), 0),
    ("SECRET", re.compile(r"\bglpat-[A-Za-z0-9_-]{16,512}"), 0),
    ("SECRET", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,512}"), 0),
    ("SECRET", re.compile(r"(?i)[?&;]sig=([A-Za-z0-9%+/=_.~-]{16,1024})"), 1),  # storage access signatures
    (
        "SECRET",
        re.compile(
            r"(?i)(?<![\w-])--(?!no-)(?:[a-z0-9]{1,20}-){0,4}"
            r"(?:password|passwd|pwd|secret|token|api-?key|access-key|account-key|client-secret)"
            r"(?:=|[ \t]{1,8})[\"']?(?![-$<{\"'])([^\s\"']{1,512})"
        ),
        1,
    ),
    # a quoted value is masked whole, spaces and all; "${...}" and "{{...}}" are references, not values
    ("SECRET", re.compile(_KEY + r"\"(?![${])((?:\\.|[^\"\\\n]){4,512})\""), 1),
    ("SECRET", re.compile(_KEY + r"'(?![${])((?:\\.|[^'\\\n]){4,512})'"), 1),
    ("SECRET", re.compile(_KEY + r"[\"']?([^\s\"',;}{]{4,})"), 1),
    # a password that itself holds "@" is taken up to the last one before the host
    (
        "SECRET",
        re.compile(r"(?i)\b[a-z][a-z0-9+.-]{0,31}://[^\s:/@]{0,256}:([^\s@/\"',;?#]{0,256}@[^\s/\"',;?#]{0,768})@"),
        1,
    ),
    ("SECRET", re.compile(r"(?i)\b[a-z][a-z0-9+.-]{0,31}://[^\s:/@]{0,256}:([^\s@/]{1,1024})@"), 1),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]{1,128}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}\b"), 0),
    ("CARD", re.compile(r"\b(?:\d{4}[ -]){3}\d{4}\b"), 0),
    ("GOVID", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b"), 0),
    ("GOVID", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), 0),
    ("PHONE", re.compile(r"(?<![\w.:-])\+\d{1,3}[\s-]?\d{2,5}[\s-]?\d{3,5}[\s-]?\d{0,5}(?![\w.:])"), 0),
    ("PHONE", re.compile(r"(?<![\w.:-])(?:0)?[6-9]\d{4}[\s-]?\d{5}(?![\w.:])"), 0),
    (
        "PERSON",
        re.compile(
            r"(?i)\b(?:customer[_ ]?name|recipient(?:[_ ]?name)?|full[_ ]?name|consignee|contact[_ ]?name|"
            r"home[_ ]?address|address)\b[\"']?\s*[:=]\s*[\"']?([^\"',;\n}]{2,60})"
        ),
        1,
    ),
]

# "address" is also what infrastructure tools call a resource, as in google_pubsub_subscription.orders
# and "fullName" is what build servers call the path of a job, as in team/nightly-load
_RESOURCE_NAME = re.compile(r"^(?:[a-z][a-z0-9]*_[a-z0-9_]+(\.[A-Za-z0-9_\-\[\]]+)+|[A-Za-z][\w.\-]*(?:/[A-Za-z][\w.\-]*)+)$")

_PII_COLUMNS = re.compile(
    r"(?i)^(customer[_ ]?name|recipient(_name)?|full[_ ]?name|consignee|contact[_ ]?name|address|home_address|"
    r"email|phone|mobile|password|secret|token|api_key)$"
)

# any column whose name ends like a secret: db_password, client_secret, dbPassword. "max_tokens" is a count.
_SECRET_COLUMNS = re.compile(
    r"(?i)(?:password|passwd|(?:^|[_ .-])pwd|secrets?|credentials?|token|(?:api|access|private|account)[_ .-]?key)"
    r"(?:[_ .-](?:key|value|hash|raw|plain|b64|base64))?$"
)


@dataclass
class Masker:
    mapping: dict[tuple[str, str], str] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)

    def placeholder(self, category: str, value: str) -> str:
        key = (category, value)
        if key not in self.mapping:
            self.counters[category] = self.counters.get(category, 0) + 1
            self.mapping[key] = f"<{category}_{self.counters[category]}>"
        return self.mapping[key]

    def mask(self, text: str) -> str:
        for category, pattern, group in _PATTERNS:
            text = pattern.sub(lambda m, c=category, g=group: self._sub(m, c, g), text)
        return text

    def _sub(self, m: re.Match[str], category: str, group: int) -> str:
        whole = m.group(0)
        value = m.group(group) if group else whole
        if value.startswith("<") and value.endswith(">"):
            return whole
        if category == "SECRET" and group:
            before = whole[: m.start(group) - m.start()]
            if before.startswith("--") and value.lower().rstrip(".,:;") in _PROSE_WORDS | _TYPE_WORDS:
                return whole
            if _AFTER_QUOTED_KEY.search(before) and _CODE_NAME.fullmatch(value):
                return whole
        if category == "SECRET" and group:
            previous = m.string[m.start() - 1] if m.start() else ""
            longer_name = previous == "_" or previous.isalnum()
            if _PLACEHOLDER.search(value) or (longer_name and value.lower() in _NOT_SECRET_WORDS | _TYPE_WORDS):
                return whole
        if category == "PERSON" and _RESOURCE_NAME.match(value.strip()):
            return whole
        ph = self.placeholder(category, value.strip())
        if group == 0:
            return ph
        start, end = m.span(group)
        return whole[: start - m.start()] + ph + whole[end - m.start() :]

    def mask_csv(self, text: str, delimiter: str | None = None) -> str:
        """Mask whole columns whose header names personal or secret data, then mask the rest as text."""
        if delimiter is None:  # some exports separate with ";"
            header = text.split("\n", 1)[0]
            delimiter = ";" if header.count(";") > header.count(",") else ","
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        except csv.Error:
            return self.mask(text)
        if not rows:
            return text
        names = [h.strip() for h in rows[0]]
        secret_cols = {i for i, h in enumerate(names) if _SECRET_COLUMNS.search(h)}
        hidden = secret_cols | {i for i, h in enumerate(names) if _PII_COLUMNS.match(h)}
        if not hidden:
            return self.mask(text)

        def cell(i: int, v: str) -> str:
            if i not in hidden or not v or v.strip().lower() in _NOT_SECRET_WORDS:
                return v
            return self.placeholder("SECRET" if i in secret_cols else _category(names[i]), v)

        out = io.StringIO()
        writer = csv.writer(out, delimiter=delimiter, lineterminator="\n")
        writer.writerow(rows[0])
        for row in rows[1:]:
            writer.writerow([cell(i, v) for i, v in enumerate(row)])
        return self.mask(out.getvalue())

    def stats(self) -> dict[str, int]:
        return dict(sorted(self.counters.items()))


def _category(header: str) -> str:
    h = header.lower()
    if "mail" in h:
        return "EMAIL"
    if "phone" in h or "mobile" in h:
        return "PHONE"
    return "PERSON"
