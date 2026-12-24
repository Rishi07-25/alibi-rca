#!/bin/bash
# Separate take of the real out/demo/report.html (made by the console take's `alibi demo`), in Chrome with a
# throwaway profile, in the same screen region as the Terminal take. Scrolls to the replay results, then the
# human review gate. Records 24 s.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="${1:?repo}"; OUT="$HERE/report_take.mov"
read -r X Y W H < <(python3 -c "import json;g=json.load(open('$HERE/geometry.json'));print(g['x'],g['y'],g['w'],g['h'])")
PROF=$(mktemp -d -t alibi-demo-chrome); WRAP="$PROF/view.html"; REPORT="file://$REPO/out/demo/report.html"
cat > "$WRAP" <<HTML
<!doctype html><html><body style="margin:0;overflow:hidden;background:#fff">
<iframe id=f src="$REPORT" style="border:0;width:100vw;height:100vh"></iframe><script>
const f=document.getElementById('f');
f.onload=()=>{const d=f.contentDocument;
 const rep=[...d.querySelectorAll('summary')].find(e=>/^Replay/.test(e.textContent.trim()));
 const go=(el,ms)=>setTimeout(()=>{if(!el)return; if(el.tagName==='SUMMARY')el.parentElement.open=true;
   el.scrollIntoView({behavior:'smooth',block:'start'});},ms);
 go(rep,6000); go(d.querySelector('.gate'),15000);};
</script></body></html>
HTML
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --user-data-dir="$PROF" --allow-file-access-from-files \
  --no-first-run --no-default-browser-check --disable-features=Translate --window-position=$X,$((Y-28)) \
  --window-size=$W,$((H+28)) --app="file://$WRAP" >/dev/null 2>&1 &
PID=$!; sleep 3.5
osascript -e "tell application \"System Events\" to tell (first process whose unix id is $PID) to set position of window 1 to {$X, $((Y-28))}" \
  -e "tell application \"System Events\" to tell (first process whose unix id is $PID) to set size of window 1 to {$W, $((H+28))}" || true
sleep 1
screencapture -v -V 24 -R "$X,$Y,$W,$H" -x "$OUT"
kill $PID; wait $PID 2>/dev/null || true; rm -rf "$PROF"
echo done
