#!/bin/bash
# Separate take of the real out/chennai/report.html (written by the console take), in Chrome with a throwaway
# profile, in the same screen region as the Terminal take. Scrolls through the recommendation. Records 26 s with
# ffmpeg (avfoundation): on this Mac `screencapture -v` hung whenever this Chrome window was open.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="${1:?repo}"; OUT="$HERE/report_take.mov"
read -r X Y W H < <(python3 -c "import json;g=json.load(open('$HERE/geometry.json'));print(g['x'],g['y'],g['w'],g['h'])")
PROF=$(mktemp -d -t alibi-demo-chrome); WRAP="$PROF/view.html"; REPORT="file://$REPO/out/chennai/report.html"
cat > "$WRAP" <<HTML
<!doctype html><html><body style="margin:0;overflow:hidden;background:#fff">
<iframe id=f src="$REPORT" style="border:0;width:100vw;height:100vh"></iframe><script>
const f=document.getElementById('f');
f.onload=()=>{const d=f.contentDocument;
 const h=t=>[...d.querySelectorAll('#recommendation h3, #recommendation h4, #recommendation th, #recommendation summary')].find(e=>e.textContent.trim().startsWith(t));
 const go=(el,ms)=>setTimeout(()=>el&&f.contentWindow.scrollTo({top:el.getBoundingClientRect().top+f.contentWindow.scrollY-24,behavior:'smooth'}),ms);
 go(d.querySelector('#recommendation'),4000); go(h('Risks'),10000); go(h('How to check'),15000); go(h('How to undo'),20000);};
</script></body></html>
HTML
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --user-data-dir="$PROF" --allow-file-access-from-files \
  --no-first-run --no-default-browser-check --disable-features=Translate --window-position=$X,$((Y-28)) \
  --window-size=$W,$((H+28)) --app="file://$WRAP" >/dev/null 2>&1 &
PID=$!; sleep 3.5
osascript -e "tell application \"System Events\" to tell (first process whose unix id is $PID) to set position of window 1 to {$X, $((Y-28))}" \
  -e "tell application \"System Events\" to tell (first process whose unix id is $PID) to set size of window 1 to {$W, $((H+28))}" || true
sleep 1
/opt/homebrew/bin/ffmpeg -loglevel error -y -f avfoundation -capture_cursor 0 -framerate 30 -i "Capture screen 0:none" -t 26 -vf "crop=$((W*2)):$((H*2)):$((X*2)):$((Y*2)),format=yuv420p" -c:v libx264 -crf 18 -preset veryfast "$OUT"
kill $PID; wait $PID 2>/dev/null || true; rm -rf "$PROF"
echo done
