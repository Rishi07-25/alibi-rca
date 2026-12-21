"""Step-by-step trace written as JSON lines. Every stage, tool call, hypothesis change and loop is recorded."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Trace:
    steps: list[dict[str, Any]] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)

    def step(self, stage: str, action: str, reason: str = "", **data: Any) -> None:
        record: dict[str, Any] = {
            "seq": len(self.steps) + 1,
            "t_ms": round((time.monotonic() - self.started) * 1000),
            "stage": stage,
            "action": action,
        }
        if reason:
            record["reason"] = reason
        record.update({k: v for k, v in data.items() if v is not None})
        self.steps.append(record)

    def write(self, path: Path) -> None:
        with path.open("w", encoding="utf-8") as fh:
            for record in self.steps:
                fh.write(json.dumps(record, default=str, sort_keys=False) + "\n")
