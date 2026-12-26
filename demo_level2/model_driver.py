"""Drives the short take with the local language model in a real Terminal window (Ollama has to be running). Every command shown is typed, then really run with its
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
ORDER = ["m1"]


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
for p in ("out/customs",):  # earlier practice runs of this same demo, ignored by git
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


CASE = "evaluation/tool_formats/v4/bundles/ti_tidy_drive"
seg("m1")
run(f"tail -4 {CASE}/job.log")
run(f"cat {CASE}/team_chat.txt")
run(f"alibi investigate {CASE} --out out/customs --config config/local.yaml", {"Verdict": 0.0})
time.sleep(max(0.0, t - time.time()))
times["end"] = t
(HERE / "times.json").write_text(json.dumps(times))
time.sleep(1.0)
