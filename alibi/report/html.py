"""report.html is rendered from package.json only. Autoescaping is on: all bundle text is untrusted."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

_ENV = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(default=True, default_for_string=True),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def _anchor(evidence_id: str) -> str:
    digest = hashlib.sha1(evidence_id.encode()).hexdigest()[:6]
    return "ev-" + re.sub(r"[^A-Za-z0-9]+", "-", evidence_id)[:60] + "-" + digest


def _bar(x: float | None) -> float:
    return 0.0 if x is None else max(0.0, min(1.0, x))


_ENV.filters["pct"] = _pct
_ENV.filters["bar"] = _bar
_ENV.filters["anchor"] = _anchor


def render_html(package: dict[str, Any]) -> str:
    evidence = {e["id"]: e for e in package["evidence"]}
    return _ENV.get_template("report.html.j2").render(p=package, ev=evidence)
