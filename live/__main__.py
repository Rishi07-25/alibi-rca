"""Start the live platform: python -m live [--port 8800] [--alert-to http://127.0.0.1:8765/alert]"""

from __future__ import annotations

import argparse
import webbrowser
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alibi.config import REPO_ROOT
from live.faults import noise
from live.platform import Platform
from live.server import Live


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m live", description="A small parcel platform that you can break.")
    ap.add_argument("--port", type=int, default=8800)
    ap.add_argument("--alert-to", default="http://127.0.0.1:8765/alert", help="where alerts are sent")
    ap.add_argument("--folder", type=Path, default=REPO_ROOT / "out" / "live", help="holds the platform's Git repository")
    ap.add_argument("--pace", type=float, default=4.0, help="seconds for one hour of platform time")
    ap.add_argument("--quiet-logs", action="store_true", help="start without the harmless errors")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(days=30)
    platform = Platform(args.folder, start)
    print("Preparing 15 days of history", flush=True)
    platform.start()
    if not args.quiet_logs:
        noise(platform, True)
    live = Live(platform, args.port, args.pace, args.alert_to)
    print(
        f"Platform:  {live.url}\nEvidence:  {live.url}evidence  (read-only)\nPipeline:  {platform.repo}\nCtrl+C to stop",
        flush=True,
    )
    if not args.no_browser:
        webbrowser.open(live.url)
    try:
        live.serve_forever()
    except KeyboardInterrupt:
        print("stopped")


if __name__ == "__main__":
    main()
