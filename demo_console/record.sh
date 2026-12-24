#!/bin/bash
# Opens a fresh Terminal window, makes the font bigger (View > Bigger, this window only), starts driver.py,
# records only that window's content area with screencapture, then writes log.json relative to recording start.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="${1:?repo}"; OUT="$HERE/console_take.mov"
rm -f "$HERE/ready" "$HERE/go" "$HERE/times.json" "$OUT"
osascript -e "tell application \"Terminal\" to do script \"clear; printf '\\\\033]0;alibi-rca\\\\007'; sleep 4; exec '$REPO/.venv/bin/python' '$HERE/driver.py' '$REPO' '$HERE/go'\"" >/dev/null
sleep 1.2
osascript -e 'tell application "Terminal" to activate' -e 'tell application "System Events" to keystroke "+" using command down' \
  -e 'tell application "System Events" to keystroke "+" using command down' -e 'tell application "System Events" to keystroke "+" using command down' >/dev/null
while [ ! -f "$HERE/ready" ]; do sleep 0.1; done; sleep 0.8
B=$(osascript -e 'tell application "Terminal" to get bounds of front window')
IFS=', ' read -r X1 Y1 X2 Y2 <<<"$B"; TB=28
X=$X1; Y=$((Y1+TB)); W=$((X2-X1)); H=$((Y2-Y1-TB))
echo "{\"x\":$X,\"y\":$Y,\"w\":$W,\"h\":$H}" > "$HERE/geometry.json"; cat "$HERE/geometry.json"
DUR=$("$REPO/.venv/bin/python" -c "import wave;print(int(sum(wave.open(f'$HERE/{s}.wav').getnframes()/24000+0.5 for s in 's01 s02 c03 s04 s05 s06 c07 c08 s09 s10 s11 s12'.split())+6))")
T0=$(python3 -c 'import time;print(time.time())')
screencapture -v -V "$DUR" -R "$X,$Y,$W,$H" -x "$OUT" &
CAP=$!; sleep 1.0; touch "$HERE/go"
wait $CAP
python3 - "$HERE" "$T0" <<'PY'
import json,sys
h,t0=sys.argv[1],float(sys.argv[2]); t=json.load(open(f"{h}/times.json"))
json.dump({"seg":[[k,round(v-t0,2)] for k,v in t.items() if k!="end"],"end":round(t["end"]-t0,2),
 "note":"seconds from screencapture launch; first frame may lag launch by a fraction of a second"},open(f"{h}/log.json","w"),indent=1)
PY
cat "$HERE/log.json"
