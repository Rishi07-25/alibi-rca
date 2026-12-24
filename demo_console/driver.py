"""Drives the real console demo in a Terminal window. Every command shown is typed, then really run with its real,
unedited output. Segment lengths = narration length + 0.5 s. Writes wall-clock segment starts to times.json."""

import json, os, random, subprocess, sys, time, wave
from pathlib import Path

REPO = Path(sys.argv[1]); HERE = Path(__file__).parent; GO = Path(sys.argv[2])
os.chdir(REPO)
os.environ["PATH"] = f"{REPO / '.venv/bin'}:{os.environ['PATH']}"
os.environ["COLUMNS"] = "108"
ORDER = "s01 s02 c03 s04 s05 s06 c07 c08 s09 s10 s11 s12".split()
DUR = {s: wave.open(str(HERE / f"{s}.wav")).getnframes() / 24000 + 0.5 for s in ORDER}


def out(t: str) -> None:
    sys.stdout.write(t); sys.stdout.flush()


def clear() -> None:
    out("\033[H\033[2J\033[3J")


def run(cmd: str) -> None:
    out("\033[1;32malibi-rca $\033[0m ")
    step = min(0.045, 1.5 / len(cmd))  # long commands type faster so the output gets screen time
    for ch in cmd:
        out(ch); time.sleep(random.uniform(0.6 * step, 1.4 * step))
    time.sleep(0.25); out("\n")
    subprocess.run(cmd, shell=True)


out("\033[8;26;108t"); out("\033[3;80;140t"); clear()
for p in ("out/demo", "out/false_alarm", "out/missing", "out/no_replay"):
    subprocess.run(["rm", "-rf", p])
(HERE / "ready").write_text("1")
while not GO.exists():
    time.sleep(0.05)
time.sleep(1.5)
times: dict[str, float] = {}
t = time.time()


def seg(name: str) -> float:
    global t
    times[name] = t
    return t + DUR[name]


def wait_until(end: float) -> None:
    global t
    time.sleep(max(0.0, end - time.time())); t = end


end = seg("s01"); run("cat examples/bundles/running_example/signal.json")
time.sleep(max(0.0, (times["s01"] + DUR["s01"] / 2) - time.time()))
run("tail -6 examples/bundles/running_example/logs/api_client.log"); wait_until(end)

end = seg("s02"); clear(); run("ls examples/bundles/running_example"); time.sleep(1.5)
run("grep -c ERROR examples/bundles/running_example/logs/api_client.log"); wait_until(end)

end = seg("c03"); clear(); run("alibi demo --out out/demo"); wait_until(end)
for s in ("s04", "s05", "s06"):
    wait_until(seg(s))

end = seg("c07"); clear(); run("cat examples/bundles/running_example/commits/f240528.diff"); wait_until(end)

end = seg("c08"); clear(); run("ls out/demo"); time.sleep(1.5)
run("jq '.human_gate | {state, options, applied}' out/demo/package.json"); wait_until(end)
# The browser view of out/demo/report.html is a separate take (report_take.sh): switching apps mid-take moves
# windows on this Mac (Stage Manager), which would bring other windows into the recorded area.

end = seg("s09"); clear(); run("alibi investigate examples/bundles/sample_false_alarm --out out/false_alarm --no-llm"); wait_until(end)
end = seg("s10"); clear(); run("alibi investigate examples/bundles/sample_missing_evidence --out out/missing --no-llm")
run("jq -r '.missing_evidence[] | \"- \\(.item)\"' out/missing/package.json"); wait_until(end)
end = seg("s11"); clear(); run("alibi investigate examples/bundles/sample_no_replay --out out/no_replay --no-llm"); wait_until(end)
end = seg("s12"); clear(); run('grep -A 4 "^| version" README.md'); wait_until(end)
times["end"] = t
(HERE / "times.json").write_text(json.dumps(times))
time.sleep(1.0)
