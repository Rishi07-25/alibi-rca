"""Drives the Level 2 console demo in a real Terminal window. Every command shown is typed, then really run with its
real, unedited output. Long outputs are shown in steps, at reading speed, so each part is on screen while it is
explained. Segment lengths = narration length + 0.5 s. Writes wall-clock segment starts to times.json."""

import json
import os
import random
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

REPO, HERE, GO = Path(sys.argv[1]), Path(__file__).resolve().parent, Path(sys.argv[2])
os.chdir(REPO)
os.environ["PATH"] = f"{REPO / '.venv/bin'}:{os.environ['PATH']}"
os.environ["COLUMNS"] = "108"
ORDER = [f"v{i:02}" for i in range(1, 12)]


def length(name: str) -> float:
    with wave.open(str(HERE / f"{name}.wav")) as w:
        return w.getnframes() / w.getframerate() + 0.5


DUR = {s: length(s) for s in ORDER}
EX = "examples/bundles"


def out(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def run(cmd: str, hold: dict[str, float] | None = None) -> None:
    """Type and run a command. `hold` maps the start of an output line to the wall-clock time it may appear."""
    out("\033[1;32malibi-rca $\033[0m ")
    step = min(0.045, 2.0 / len(cmd))
    for ch in cmd:
        out(ch)
        time.sleep(random.uniform(0.6 * step, 1.4 * step))
    time.sleep(0.25)
    out("\n")
    if hold is None:
        subprocess.run(cmd, shell=True)
        return
    p = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout:
        for start, when in hold.items():
            if line.startswith(start):
                time.sleep(max(0.0, when - time.time()))
        out(line)
        time.sleep(0.03)
    p.wait()


out("\033[8;26;108t")
out("\033[3;80;140t")
out("\033[H\033[2J\033[3J")
for p in ("out/chennai", "out/delhi"):  # earlier practice runs of this same demo, ignored by git
    shutil.rmtree(p, ignore_errors=True)
(HERE / "ready").write_text("1")
while not GO.exists():
    time.sleep(0.05)
time.sleep(1.5)
times: dict[str, float] = {}
t = time.time()


def seg(name: str, clear: bool = True) -> float:
    global t
    time.sleep(max(0.0, t - time.time()))
    times[name] = t = time.time()
    if clear:
        out("\033[H\033[2J\033[3J")
    t += DUR[name]
    return t


end = seg("v01")
run(f"cat {EX}/running_example/signal.json")
time.sleep(max(0.0, times["v01"] + DUR["v01"] * 0.42 - time.time()))
run(f"tail -5 {EX}/running_example/logs/api_client.log")

end = seg("v02")
times["v03"], times["v04"] = end, end + DUR["v03"]
run(f"alibi investigate {EX}/running_example --out out/chennai --no-llm", {"Recommended": times["v04"]})
t = times["v04"] + DUR["v04"]

seg("v05")
run("cat out/chennai/proposed_fix.patch")

seg("v06")
run("ls out/chennai")
# The report itself is a separate take (report_take.sh), because switching apps mid-take moves windows on this Mac.

seg("v07")
run("jq -r '[.stage, .action, .reason] | join(\"  \")' out/chennai/trace.jsonl | cut -c1-106")

seg("v08")
run(
    'alibi review out/chennai --by "Rishi" --ask "Why not EVT-782? It has the most errors."',
    {"What broke": times["v08"] + DUR["v08"] - 1.6},
)

seg("v09")
run('alibi review out/chennai/revision-2 --by "Rishi" --approve')

seg("v10")
run(f"alibi investigate {EX}/sample_missing_evidence --out out/delhi --no-llm")

seg("v11")
run('grep -A 5 "^| first run" README.md')
time.sleep(max(0.0, t - time.time()))
times["end"] = t
(HERE / "times.json").write_text(json.dumps(times))
time.sleep(1.0)
