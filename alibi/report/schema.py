"""Publish the package JSON schema: python -m alibi.report.schema"""

from __future__ import annotations

import json

from alibi.config import REPO_ROOT
from alibi.report.package import package_json_schema

if __name__ == "__main__":
    path = REPO_ROOT / "schemas" / "package.schema.json"
    path.write_text(json.dumps(package_json_schema(), indent=2) + "\n")
    print(f"wrote {path}")
