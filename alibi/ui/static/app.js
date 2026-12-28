"use strict";
// Everything shown here comes from the agent's trace and package. Bundle text is untrusted: it is only ever set as text.

const $ = (id) => document.getElementById(id);
const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "onclick") node.addEventListener("click", v);
    else if (v === true) node.setAttribute(k, "");
    else if (v !== false && v !== null && v !== undefined) node.setAttribute(k, v);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined));
  return node;
};
const svg = (tag, attrs = {}, text) => {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
};
// Live regions are only written when the words change, so nothing is announced twice.
const setText = (node, text) => { if (node.textContent !== text) node.textContent = text; };
// Redrawn controls are found again by their data-key, so keyboard focus can be put back.
const heldKey = (box) => (box.contains(document.activeElement) ? document.activeElement.dataset.key : null);
const refocus = (box, key) => { if (key) box.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus({ preventScroll: true }); };
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const human = (name) => String(name ?? "").replace(/_/g, " ");
const sentence = (text) => (text ? text[0].toUpperCase() + text.slice(1) : "");
const percent = (x) => (x === null || x === undefined ? "n/a" : `${Math.round(x * 100)}%`);
const isShare = (...values) => values.every((v) => typeof v !== "number" || (v >= 0 && v <= 1));
const amount = (x, share) => (typeof x !== "number" ? "n/a" : share ? `${(x * 100).toFixed(x < 0.995 && x > 0.005 ? 1 : 0)}%` : x.toLocaleString("en", { maximumFractionDigits: 2 }));
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const plainDates = (text) => String(text).replace(/(\d{4})-(\d\d)-(\d\d)T(\d\d:\d\d)(?::\d\d(?:\.\d+)?)?(Z|\+00:00|[+-]\d\d:\d\d)/g,
  (_, y, m, d, time, zone) => `${+d} ${MONTHS[m - 1]} ${time} ${/^(Z|\+00:00)$/.test(zone) ? "UTC" : `(UTC${zone})`}`);
const clock = (iso) => plainDates(iso).replace(" UTC", "");

const STAGES = [
  { id: "detect", name: "Detect", idle: "Is this abnormal?" },
  { id: "investigate", name: "Investigate", idle: "Who could have done it?" },
  { id: "replay", name: "Replay", idle: "Undo and inject each suspect" },
  { id: "diagnose", name: "Diagnose", idle: "Name the cause, or say unknown" },
  { id: "recommend", name: "Recommend", idle: "Rehearse a fix, then stop" },
];
const CHECKS = { timing: "Timing", lineage: "Upstream", output: "Its output changed", control: "Peers stayed healthy", runs: "Job runs", wording: "The new error names it", model: "A model linked it" };
const CHECKS_UNKNOWN = { timing: "No time recorded", lineage: "Not in lineage", output: "No output data", control: "No peers to compare", runs: "No job runs", wording: "No error to compare", model: "" };
const DECISIONS = { make_change: "Make a change", confirm_first: "Confirm the cause first", wait: "Wait for the provider", escalate: "Hand over to the owner", no_change: "Change nothing", investigate_more: "Collect more evidence" };
const KINDS = { config: "Config change", schema: "Schema change", external: "Outside event", data: "Data shift" };
const PAUSE = { suspect_opened: 380, verdict: 1100, replay_done: 1500, diagnosis: 700, option_rehearsed: 900, recommendation: 900, tool_call: 260 };

const app = { bundles: [], selected: null, evidence: new Map(), busy: false, token: 0 };

async function api(path, body) {
  const options = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const reply = await fetch(path, options);
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || `request failed (${reply.status})`);
  return data;
}

function showProblem(text) {
  setText($("problem"), text || "");
  $("problem").hidden = !text;
}

// --- the list of incidents ------------------------------------------------------------------------------
function nameOf(bundle) {
  const s = bundle.signal;
  if (s.metric) return sentence(human(s.metric));
  if (s.job) return `Job ${s.job}`;
  if (s.text) return "Described in words";
  return s.name || human(bundle.id);
}

function drawIncidents() {
  const held = heldKey($("incidents"));
  $("incidents").replaceChildren(...app.bundles.map((b) => {
    const s = b.signal;
    const share = isShare(s.value, s.threshold);
    return el("button", { type: "button", class: "incident", "data-key": b.id, "aria-current": String(b === app.selected), onclick: () => select(b) },
      el("strong", {}, nameOf(b)),
      el("span", { class: "value" }, typeof s.value === "number" ? amount(s.value, share) : ""),
      el("small", {}, [s.segment, human(b.id)].filter(Boolean).join(", ")));
  }));
  refocus($("incidents"), held);
}

function select(bundle) {
  if (app.busy) return;
  app.selected = bundle;
  app.token += 1;
  drawIncidents();
  resetRun();
  const s = bundle.signal;
  const share = isShare(s.value, s.threshold);
  $("tag-data").hidden = !bundle.simulated;
  $("kicker").textContent = "New signal";
  $("kicker").className = "kicker wait";
  $("title").textContent = s.metric ? `${sentence(human(s.metric))}${s.segment ? ` in ${s.segment}` : ""} is at ${amount(s.value, share)}` : nameOf(bundle);
  $("subtitle").textContent = s.text || [s.name, s.component && `reported by ${s.component}`, s.observed_at].filter(Boolean).map(plainDates).join(", ") || "No signal file: the agent will look for one in the evidence.";
  $("numbers").replaceChildren(...(typeof s.value === "number" ? [
    figure(amount(s.value, share), "now", "bad"),
    typeof s.threshold === "number" ? figure(amount(s.threshold, share), "alert threshold") : null,
  ].filter(Boolean) : []));
  $("describe-hint").textContent = ` Uses the evidence in ${human(bundle.id)}.`;
  $("investigate").disabled = false;
  $("investigate").textContent = "Investigate";
  showPreview(bundle, app.token);
}

// Before a run: how much evidence there is, and the log that shouts loudest.
async function showPreview(bundle, token) {
  const { files, loudest } = await api(`/api/bundles/${encodeURIComponent(bundle.id)}`).catch(() => ({}));
  if (token !== app.token || !files) return;
  $("preview").replaceChildren(...(loudest
    ? [el("h2", {}, `The loudest log has ${loudest.count} error line${loudest.count === 1 ? "" : "s"}`), el("p", { class: "note" }, `${loudest.file}, one of ${files} files in the evidence. Loud isn't the same as guilty.`), el("pre", {}, loudest.lines.join("\n"))]
    : [el("h2", {}, "No log is shouting"), el("p", { class: "note" }, `${files} file${files === 1 ? "" : "s"} in the evidence, and no error lines.`)]));
  $("preview").hidden = false;
}

const figure = (value, label, kind = "") => el("div", { class: kind }, el("b", {}, value), el("span", {}, label));

function resetRun() {
  showProblem("");
  closeEvidence();
  app.evidence.clear();
  for (const id of ["preview", "chart", "suspects-section", "answer", "fix", "review", "trace"]) $(id).hidden = true;
  for (const id of ["suspects", "answer", "fix", "review", "trace-steps", "plot"]) $(id).replaceChildren();
  setText($("now"), "");
  setText($("outcome"), "");
  drawStages(null, {});
}

// --- a run ----------------------------------------------------------------------------------------------
function drawStages(active, notes) {
  const at = STAGES.findIndex((s) => s.id === active);
  $("stages").replaceChildren(...STAGES.map((s, i) => {
    const state = active === "finished" || i < at ? "done" : i === at ? "active" : "";
    return el("li", { class: `stage ${state}` }, el("b", {}, s.name), el("span", {}, notes[s.id] || s.idle));
  }));
}

async function investigate(description, sentBackAs) {
  if (app.busy || !app.selected) return;
  app.busy = true;
  // "Send back" starts a new run, which redraws the review panel that has focus.
  const held = heldKey($("review"));
  resetRun();
  if (!sentBackAs) app.described = Boolean(description);
  const token = (app.token += 1);
  // aria-disabled, not disabled: a disabled button drops keyboard focus. app.busy blocks a second run.
  $("investigate").setAttribute("aria-disabled", "true");
  $("investigate").textContent = "Investigating";
  $("kicker").textContent = "Investigating";
  $("kicker").className = "kicker wait";
  if (description) {
    $("title").textContent = "A problem described in words";
    $("subtitle").textContent = description;
    $("numbers").replaceChildren();
  }
  $("trace").hidden = false;
  try {
    const { id } = sentBackAs ? { id: sentBackAs } : await api("/api/runs", description ? { bundle: app.selected.id, description } : { bundle: app.selected.id });
    await follow(id, token);
  } catch (error) {
    showProblem(`The investigation did not finish. ${error.message}`);
    $("kicker").textContent = "Stopped";
  } finally {
    app.busy = false;
    $("investigate").removeAttribute("aria-disabled");
    $("investigate").textContent = "Investigate again";
    if (document.activeElement === document.body) refocus($("review"), held);
  }
}

async function follow(id, token) {
  const seen = { count: 0, notes: {}, stage: null, suspects: 0 };
  for (;;) {
    const update = await api(`/api/runs/${id}?after=${seen.count}`);
    if (token !== app.token) return;
    for (const step of update.steps) {
      seen.count += 1;
      showStep(step, seen);
      if (step.action === "verdict") drawChart(update.history);
      await wait(PAUSE[step.action] ?? 160);
    }
    if (update.state === "failed") throw new Error(update.error);
    if (update.state === "done") {
      finish(id, update, seen);
      return;
    }
    if (!update.steps.length) await wait(120);
  }
}

function showStep(step, seen) {
  const stage = STAGES.some((s) => s.id === step.stage) ? step.stage : step.stage === "load" ? "detect" : seen.stage;
  seen.stage = stage;
  if (step.action === "bundle_loaded") seen.notes.detect = `Read ${step.files} evidence files`;
  if (step.action === "verdict") seen.notes.detect = { incident: "Real incident", false_alarm: "False alarm", insufficient_data: "Not enough data" }[step.verdict] || step.verdict;
  if (step.action === "suspect_opened") {
    seen.suspects += 1;
    seen.notes.investigate = `${seen.suspects} suspect${seen.suspects === 1 ? "" : "s"}`;
    $("suspects-section").hidden = false;
    $("suspects-title").textContent = "Suspects";
    $("suspects-note").textContent = "Each recorded change or event before the drop. None is cleared or blamed yet.";
    $("suspects").append(el("article", { class: "suspect" }, el("header", {}, el("h3", {}, step.suspect), el("span", { class: "stamp" }, "Checking")), checks(step.checks)));
  }
  if (step.action === "option_rehearsed") seen.notes.recommend = step.result === "passed" ? "Fix rehearsed: it works" : "Trying the next fix";
  if (step.action === "replay_done") seen.notes.replay = step.reason.replace(/^1 suspect\(s\)/, "1 suspect").replace("(s)", "s");
  if (step.action === "skipped" && step.stage === "replay") seen.notes.replay = "No replay data";
  drawStages(stage, seen.notes);
  const what = sentence(human(step.action));
  const about = [step.suspect || step.tool, step.tool ? step.args?.pattern : null, step.reason].filter(Boolean).join(": ");
  setText($("now"), `${what}${about ? `: ${about}` : ""}`);
  $("trace-steps").append(el("li", {}, el("span", { class: "mono" }, `${step.t_ms} ms`), el("strong", {}, step.stage), el("span", {}, what), el("span", {}, about)));
}

// --- the result -----------------------------------------------------------------------------------------
function finish(id, update, seen) {
  const { package: pkg, path } = update;
  for (const item of pkg.evidence) app.evidence.set(item.id, item);
  const incident = pkg.verdict === "incident";
  if (pkg.suspects.length === 0) seen.notes.investigate = incident ? "No suspects on record" : "Not needed";
  if (!incident) for (const s of ["investigate", "replay"]) seen.notes[s] ??= "Not needed";
  if (pkg.replay.status === "not_available") seen.notes.replay = "No replay data";
  seen.notes.diagnose = incident ? sentence(pkg.confidence.level.toLowerCase()) : "Dismissed";
  seen.notes.recommend = DECISIONS[pkg.recommendation.decision];
  drawStages("finished", seen.notes);
  setText($("now"), `Finished in ${pkg.usage.wall_seconds.toFixed(1)} seconds of agent time, ${pkg.usage.llm_calls} model calls. The steps above were shown at reading speed.`);
  drawHeadline(pkg);
  setText($("outcome"), `${$("kicker").textContent}. ${$("title").textContent}.`);
  if (redraw) redraw(pkg);
  if (pkg.suspects.length) drawSuspects(pkg);
  drawAnswer(pkg, path);
  drawFix(pkg);
  drawReview(id, pkg);
}

function drawHeadline(pkg) {
  const signal = pkg.incident.signal;
  const level = sentence(pkg.confidence.level.toLowerCase());
  const root = pkg.root_cause;
  $("kicker").className = pkg.verdict === "false_alarm" ? "kicker good" : "kicker";
  if (pkg.verdict === "false_alarm") {
    $("kicker").textContent = "False alarm";
    $("title").textContent = "This dip is normal, so there is nothing to blame";
    $("subtitle").textContent = sentence(plainDates(pkg.verdict_reason));
  } else if (root) {
    $("kicker").textContent = `Root cause, ${level.toLowerCase()}`;
    $("title").textContent = `${KINDS[root.kind] || sentence(human(root.kind))} ${root.suspect_id} on ${root.component} caused it`;
    $("subtitle").textContent = `“${plainDates(root.summary)}”. ${sentence(plainDates(pkg.confidence.rule))}.`;
  } else {
    $("kicker").textContent = pkg.verdict === "incident" ? "Real incident, cause unknown" : "Not enough data";
    $("title").textContent = "Alibi won't name a cause on this evidence";
    $("subtitle").textContent = sentence(plainDates(pkg.confidence.rule));
  }
  const normal = pkg.symptom?.baseline?.median;
  const share = isShare(signal.value, signal.threshold, normal);
  const weekday = pkg.symptom?.baseline?.weekday?.median;
  $("numbers").replaceChildren(...[
    typeof normal === "number" ? figure(amount(normal, share), "normal for this hour") : null,
    pkg.verdict === "false_alarm" && typeof weekday === "number" ? figure(amount(weekday, share), "normal for this weekday") : null,
    typeof signal.value === "number" ? figure(amount(signal.value, share), "now", pkg.verdict === "false_alarm" ? "" : "bad") : null,
    pkg.verdict === "incident" ? figure(pkg.severity.level, "severity") : null,
    pkg.verdict === "incident" ? figure(level, "confidence, set by code") : null,
  ].filter(Boolean));
}

function chips(ids, limit = 4) {
  const known = ids.filter((id) => app.evidence.has(id));
  return known.slice(0, limit).map((id) => el("button", { type: "button", class: "chip", onclick: () => openEvidence(id) }, id));
}

function checks(results) {
  return el("div", { class: "checks" }, Object.entries(results)
    .map(([name, c]) => [name, typeof c === "string" ? { result: c } : c])
    .filter(([, c]) => c.result !== "neutral")
    .map(([name, c]) => el("span", { class: c.result, title: c.detail }, c.result === "against" && name === "lineage" ? "Not upstream" : c.result === "against" && name === "output" ? "Its output stayed normal" : c.result === "against" && name === "control" ? "Peers broke too" : c.result === "unknown" ? `${CHECKS_UNKNOWN[name] || name}` : CHECKS[name] || name)));
}

function stampFor(suspect, tested, verdict) {
  if (verdict !== "incident") return "Not blamed";
  if (suspect.status === "root_cause") return "Root cause";
  if (suspect.status === "contributor") return "Minor part";
  if (suspect.status !== "rejected") return "Not ruled out";
  if (tested) return "Has an alibi";
  if (suspect.checks.lineage?.result === "against") return "Not connected";
  if (suspect.reason.includes("effect of the root cause")) return "Only an effect";
  return "Ruled out";
}

function bar(kind, label, value, threshold) {
  const width = Math.max(0, Math.min(1, value ?? 0)) * 100;
  const fill = el("div", { class: `fill ${kind}` });
  const line = el("div", { class: "pass-line", title: `Pass mark ${percent(threshold)}` });
  line.style.left = `${threshold * 100}%`;
  requestAnimationFrame(() => requestAnimationFrame(() => { fill.style.width = `${width}%`; }));
  return [el("span", {}, label), el("div", { class: "track" }, fill, line), el("b", {}, percent(value))];
}

function drawSuspects(pkg) {
  const tests = new Map(pkg.replay.per_suspect.map((r) => [r.suspect_id, r]));
  const rank = { root_cause: 0, contributor: 1 };
  const ordered = [...pkg.suspects].sort((a, b) => (rank[a.status] ?? 2) - (rank[b.status] ?? 2) || tests.has(b.id) - tests.has(a.id));
  $("suspects-section").hidden = false;
  const dismissed = pkg.verdict !== "incident";
  $("suspects-title").textContent = dismissed ? "Changes on record around that time" : tests.size ? "Only a suspect that passes both tests is proven" : "How each suspect held up";
  $("suspects-note").replaceChildren(...(tests.size
    ? [el("span", { class: "key undo" }), "Undo: how much of the drop disappears without it", el("span", { class: "key inject" }), "Inject: how much of the drop it causes alone. ", `The dashed line is the ${percent(pkg.replay.threshold)} pass mark.`]
    : [dismissed ? "Alibi doesn't blame a change when there is no incident to explain." : "This bundle has no pipeline code and data to replay, so Alibi used timing, lineage and healthy peers instead."]));
  $("suspects").replaceChildren(...ordered.map((s) => {
    const test = tests.get(s.id);
    return el("article", { class: `suspect ${s.status}` },
      el("header", {}, el("strong", {}, s.id), el("span", { class: `stamp ${s.status}` }, stampFor(s, test, pkg.verdict))),
      el("h3", {}, sentence(shorten(s.summary))),
      test ? el("div", { class: "bars" }, bar("undo", "Undo", test.undo_recovery, pkg.replay.threshold), bar("inject", "Inject", test.inject_recreation, pkg.replay.threshold)) : null,
      el("p", {}, `${KINDS[s.kind] || sentence(human(s.kind))} on ${s.component || "an unknown component"}${beforeDrop(pkg, s)}${s.loudness ? `, ${s.loudness} error lines` : ""}.`),
      test || dismissed ? null : el("p", {}, `${sentence(plainDates(s.reason))}.`),
      checks(s.checks),
      el("div", {}, chips(s.evidence_ids, 2)));
  }));
}

// Data-shift summaries end with the series and its statistics; the card shows those in the evidence instead.
const shorten = (summary) => plainDates(summary.split(": ").length > 1 && summary.includes("@") ? summary.split(": ")[0] : summary);

function beforeDrop(pkg, suspect) {
  if (!suspect.ts_utc || !pkg.symptom?.onset_utc) return "";
  const minutes = Math.round((Date.parse(pkg.symptom.onset_utc) - Date.parse(suspect.ts_utc)) / 6e4);
  const size = Math.abs(minutes) < 120 ? `${Math.abs(minutes)} min` : `${(Math.abs(minutes) / 60).toFixed(1).replace(".0", "")} h`;
  return minutes === 0 ? ", as the drop began" : `, ${size} ${minutes > 0 ? "before" : "after"} the drop`;
}

function arrow() {
  const icon = svg("svg", { viewBox: "0 0 26 14", class: "arrow", "aria-hidden": "true" });
  icon.append(svg("path", { d: "M2 7h20M16 2l6 5-6 5" }));
  return icon;
}

function block(title, ...children) {
  return el("div", { class: "block" }, el("h2", {}, title), ...children);
}

function list(items) {
  return el("ul", { class: "plain" }, items.map((parts) => el("li", {}, parts)));
}

function drawAnswer(pkg, path) {
  const parts = [];
  if (path.length > 1) {
    const last = path.length - 1;
    const down = pkg.dependencies.downstream.map((d) => d.component);
    parts.push(el("div", { class: "wide" }, el("h2", {}, "How the fault travelled"),
      el("div", { class: "path" }, path.flatMap((name, i) => [
        i ? arrow() : null,
        el("div", { class: `node ${i === 0 ? "start" : i === last ? "end" : ""}` }, name, el("small", {}, i === 0 ? "the cause is here" : i === last ? "the alert fired here" : "passed it on")),
      ]), down.length ? [arrow(), el("div", { class: "node" }, down.join(", "), el("small", {}, "also affected downstream"))] : [])));
  }
  if (pkg.flagged_text.length) {
    const first = pkg.flagged_text[0];
    parts.push(el("div", { class: "wide warning" }, el("h2", {}, "The evidence tried to give Alibi orders"),
      el("p", {}, `“…${first.excerpt}…”`), el("p", {}, "Alibi flagged this text and ignored it. ", chips([first.evidence_id]))));
  }
  const explained = pkg.root_cause && pkg.causal_chain.length > 0;
  if (explained) parts.push(block("Why Alibi says so", el("ol", { class: "chain" }, pkg.causal_chain.map((c) => el("li", {}, el("div", {}, sentence(plainDates(c.text)), el("div", {}, chips(c.evidence_ids))))))));
  const unsure = [];
  if (pkg.missing_evidence.length) unsure.push(block(explained || pkg.verdict !== "incident" ? "What is missing" : "What Alibi would need to name one", list(pkg.missing_evidence.map((m) => [el("strong", {}, `${sentence(m.item)}. `), m.impact.replace(/^No [^:]+: /, "")].map((x) => (typeof x === "string" ? sentence(x) : x))))));
  if (pkg.assumptions.length) unsure.push(block("What it assumed", list(pkg.assumptions.map((a) => [`${sentence(a.assumption)}, because ${a.basis}.`]))));
  parts.push(...(explained && unsure.length ? [el("div", {}, unsure)] : unsure));
  $("answer").replaceChildren(...parts);
  $("answer").hidden = !parts.length;
}

// The proposed fix. It is text for a person to act on: nothing on this page can apply it.
function drawFix(pkg) {
  const rec = pkg.recommendation;
  const tried = rec.rehearsal.metric_after !== null;
  const share = isShare(rec.rehearsal.metric_before, rec.rehearsal.metric_after, rec.rehearsal.metric_healthy);
  const worse = rec.rehearsal.tables.reduce((n, t) => n + t.rows_made_worse, 0);
  const wide = [el("p", { class: "proposed" }, "Proposed, not applied"), el("h2", {}, rec.actions.length ? `${rec.decision === "confirm_first" ? "If the cause is confirmed: " : ""}${rec.actions.map((a) => a.title).join(", and ")}` : rec.headline)];
  if (tried) {
    wide.push(el("div", { class: "numbers" },
      figure(amount(rec.rehearsal.metric_before, share), "now", "bad"), figure(amount(rec.rehearsal.metric_after, share), "with this fix, rehearsed offline", "better"),
      figure(amount(rec.rehearsal.metric_healthy, share), "healthy"), figure(String(worse), "rows made worse")));
  } else if (rec.actions.length) wide.push(el("p", {}, `${sentence(rec.rehearsal.reason)}.`));
  const left = [], right = [];
  for (const a of rec.actions) {
    if (a.patch) left.push(block(a.repository_path, el("pre", { class: "diff" }, a.patch.split("\n").filter((x) => x && !/^(diff|index|---|\+\+\+|@@)/.test(x)).map((x) => el("span", { class: x[0] === "+" ? "added" : x[0] === "-" ? "removed" : "" }, x)))));
    left.push(block(rec.actions.length > 1 ? a.title : "What a person would do", el("ol", { class: "chain" }, a.steps.map((x) => el("li", {}, el("div", {}, x))))));
  }
  if (rec.next_steps.length) left.push(block("What to do next", el("ol", { class: "chain" }, rec.next_steps.map((x) => el("li", {}, el("div", {}, plainDates(x.text), el("div", {}, chips(x.evidence_ids, 2))))))));
  if (rec.actions.length) right.push(block(`Risk: ${rec.risk_level.level.toLowerCase()}`, el("p", { class: "note" }, `${sentence(rec.risk_level.factors.join("; "))}.`)));
  right.push(block(rec.actions.length ? "What could go wrong" : "Risk", list(rec.risks.map((r) => [el("strong", {}, `${plainDates(r.risk)} `), r.mitigation]))));
  const more = [];
  const others = rec.alternatives.filter((a) => a.recovery !== null || rec.actions.length);
  if (others.length) more.push(fold("Other options, and why not", list(others.map((a) => [el("strong", {}, `${a.title}. `), plainDates(a.outcome)]))));
  more.push(fold("Impact", el("p", {}, `${rec.impact.summary} If nothing is done: ${rec.impact.if_nothing_is_done[0].toLowerCase()}${rec.impact.if_nothing_is_done.slice(1)}`), rec.impact.recalculate_in_order.length ? el("p", {}, `Recalculate in this order: ${rec.impact.recalculate_in_order.join(", ")}.`) : null));
  if (rec.validation.length) more.push(fold("How to check that it worked", list(rec.validation.map((v) => [el("strong", {}, `${sentence(v.when)}: ${v.check}. `), plainDates(v.pass_if), "."]))));
  if (rec.rollback.needed) more.push(fold("How to undo it", el("p", {}, `Roll back if: ${rec.rollback.roll_back_if.join("; ")}.`), el("ol", { class: "chain" }, rec.rollback.steps.map((x) => el("li", {}, el("div", {}, x))))));
  $("fix").replaceChildren(...[
    pkg.review_request ? el("div", { class: "wide reply" }, el("h2", {}, `You asked: “${pkg.review_request.question}”`), list(pkg.review_request.answers.map((a) => [el("strong", {}, `${a.subject}. `), plainDates(a.answer), el("div", {}, chips(a.evidence_ids, 3))]))) : null,
    el("div", { class: "wide" }, wide), el("div", {}, left), el("div", {}, right), el("div", { class: "wide folds" }, more)].filter(Boolean));
  $("fix").hidden = false;
}

function fold(title, ...children) {
  return el("details", {}, el("summary", {}, title), ...children);
}

function drawReview(id, pkg) {
  const status = el("p", { role: "status" }, "Alibi stops here and waits for a person. It can't approve its own answer, and nothing has been changed or applied.");
  const reviewer = el("input", { id: "reviewer", "data-key": "reviewer", autocomplete: "name", maxlength: "80" });
  const note = el("input", { id: "review-note", "data-key": "review-note", maxlength: "1000" });
  const labels = { approve: "Approve", reject: "Reject", request_more_investigation: "Send back with a question" };
  const buttons = pkg.human_gate.options.map((option) => el("button", {
    type: "button", "aria-pressed": "false", "data-key": option,
    onclick: async (event) => {
      const pressed = event.currentTarget;
      try {
        const saved = await api(`/api/runs/${id}/review`, { decision: option, reviewer: reviewer.value, note: note.value });
        if (saved.next_run) {
          await investigate(null, saved.next_run);
          return;
        }
        for (const b of buttons) b.setAttribute("aria-pressed", String(b === pressed));
        status.textContent = `${labels[saved.decision] || human(saved.decision)}: recorded for ${saved.decided_by}. Saved in review.json next to the report. Nothing was applied.`;
      } catch (error) {
        status.textContent = `Not saved: ${error.message}.`;
        (reviewer.value.trim() ? note : reviewer).focus();
      }
    },
  }, labels[option] || human(option)));
  const file = (name, text) => el("a", { href: `/runs/${id}/${name}`, target: "_blank", rel: "noopener" }, text);
  $("review").replaceChildren(
    el("div", {}, el("h2", {}, "A person decides"), status, el("div", { class: "files" }, ...[file("report.html", "Full report"), file("package.json", "JSON package"), file("trace.jsonl", "Trace"), pkg.recommendation.actions.some((a) => a.patch) ? file("proposed_fix.patch", "Patch") : null].filter(Boolean))),
    el("form", {}, el("label", { for: "reviewer" }, "Your name", reviewer), el("label", { for: "review-note" }, "Reason or question", note), el("div", { class: "choices" }, buttons)));
  $("review").querySelector("form").addEventListener("submit", (event) => event.preventDefault());
  $("review").hidden = false;
}

// --- the signal's history -------------------------------------------------------------------------------
let redraw = null;
function drawChart(history) {
  redraw = null;
  if (!history || history.points.length < 3) return;
  $("chart").hidden = false;
  const signal = app.described ? {} : app.selected.signal;
  const label = signal.metric ? `${sentence(human(signal.metric))}${signal.segment ? ` in ${signal.segment}` : ""}` : history.label;
  $("chart-title").textContent = `${label} over the ${Math.round((Date.parse(history.points.at(-1).t) - Date.parse(history.points[0].t)) / 36e5)} hours before the alert. Solid: actual. Dashed: normal for that hour.${typeof history.threshold === "number" ? " Dotted: alert threshold." : ""}`;
  let result = null;
  redraw = (pkg) => plot((result = pkg ?? result), history);
  redraw();
}

function plot(pkg, history) {
  const box = $("plot");
  const width = box.clientWidth, height = 156, left = 48, right = 14, top = 30, bottom = 24;
  const points = history.points.map((p) => ({ ...p, at: Date.parse(p.t) }));
  const values = points.flatMap((p) => [p.value, p.normal]).concat(history.threshold).filter((v) => typeof v === "number");
  const share = isShare(...values);
  const high = share ? 1 : Math.max(...values) * 1.05, low = share && Math.min(...values) > 0.6 ? Math.floor(Math.min(...values) * 10 - 0.5) / 10 : Math.min(0, ...values);
  const t0 = points[0].at, t1 = points.at(-1).at;
  const x = (t) => left + ((t - t0) / (t1 - t0)) * (width - left - right);
  const y = (v) => top + (1 - (v - low) / (high - low)) * (height - top - bottom);
  const path = (key) => points.filter((p) => typeof p[key] === "number").map((p, i) => `${i ? "L" : "M"}${x(p.at).toFixed(1)} ${y(p[key]).toFixed(1)}`).join("");
  const root = svg("svg", { height, role: "img", "aria-label": $("chart-title").textContent });
  for (const v of [low, high]) root.append(svg("text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, amount(v, share)));
  root.append(svg("path", { d: `M${left} ${y(low)}H${width - right}`, stroke: "#b9c6cd" }));
  if (typeof history.threshold === "number") root.append(svg("path", { d: `M${left} ${y(history.threshold)}H${width - right}`, stroke: "#5a6a76", "stroke-dasharray": "2 4" }));
  root.append(svg("path", { d: path("normal"), fill: "none", stroke: "#1c5fb8", "stroke-width": 2, "stroke-dasharray": "6 4" }));
  root.append(svg("path", { d: path("value"), fill: "none", stroke: "#c4500f", "stroke-width": 3, "stroke-linejoin": "round" }));
  const first = points[0];
  root.append(svg("text", { x: left, y: height - 4 }, clock(first.t)), svg("text", { x: width - right, y: height - 4, "text-anchor": "end" }, clock(points.at(-1).t)));
  const cause = pkg?.suspects.find((s) => s.status === "root_cause" && s.ts_utc);
  if (cause && Date.parse(cause.ts_utc) >= t0 && Date.parse(cause.ts_utc) <= t1) {
    const cx = x(Date.parse(cause.ts_utc));
    root.append(svg("path", { d: `M${cx} ${top - 8}V${y(low)}`, stroke: "#14212e", "stroke-width": 2 }));
    root.append(svg("text", { x: cx - 8, y: top - 12, "text-anchor": "end", class: "marker" }, `${cause.id} lands`));
  }
  const tip = el("div", { class: "tip", hidden: true });
  const dot = svg("circle", { r: 5, fill: "#c4500f", stroke: "#fff", "stroke-width": 2, visibility: "hidden" });
  root.append(dot);
  root.addEventListener("pointermove", (event) => {
    const t = t0 + ((event.offsetX - left) / (width - left - right)) * (t1 - t0);
    const p = points.reduce((a, b) => (Math.abs(b.at - t) < Math.abs(a.at - t) ? b : a));
    dot.setAttribute("cx", x(p.at)); dot.setAttribute("cy", y(p.value)); dot.setAttribute("visibility", "visible");
    tip.textContent = `${clock(p.t)}: ${amount(p.value, share)}${typeof p.normal === "number" ? `, normal ${amount(p.normal, share)}` : ""}`;
    tip.hidden = false;
    tip.style.left = `${Math.max(110, Math.min(width - 110, x(p.at)))}px`;
    tip.style.top = `${box.offsetTop + y(p.value)}px`;
  });
  root.addEventListener("pointerleave", () => { tip.hidden = true; dot.setAttribute("visibility", "hidden"); });
  box.replaceChildren(root, tip);
}
const resizer = new ResizeObserver(() => { if (redraw && !$("chart").hidden) redraw(); });

// --- evidence -------------------------------------------------------------------------------------------
let opener = null;
function openEvidence(id) {
  const item = app.evidence.get(id);
  // A chip followed from inside the drawer is redrawn away, so keep the original opener.
  if ($("drawer").hidden) opener = document.activeElement;
  const lines = item.context.length ? item.context : item.text.split("\n");
  const start = item.context.length ? item.context_start : item.line_start;
  const hit = (n) => item.line_start === null || !item.context.length || (n >= item.line_start && n <= item.line_end);
  const mark = (text, n) => {
    if (item.source.endsWith(".diff")) return /^-(?!--)/.test(text) ? "removed" : /^\+(?!\+\+)/.test(text) ? "added" : "";
    return hit(n) ? "hit" : "";
  };
  const close = el("button", { type: "button", class: "quiet", onclick: closeEvidence }, "Close");
  $("drawer").replaceChildren(
    el("header", {}, el("div", {}, el("h2", { id: "drawer-title" }, "Evidence"), el("p", { class: "mono" }, item.id)), close),
    el("pre", {}, lines.map((text, i) => el("span", { class: mark(text, start + i) }, start ? el("i", {}, String(start + i)) : null, pretty(text)))),
    el("p", {}, item.kind === "derived" ? "Worked out by code from the records below." : `Read from ${item.source} in the bundle. Personal data is masked before anyone sees it.`),
    el("div", {}, chips(item.derived_from, 12)));
  $("drawer").hidden = false;
  setBackground(true);
  close.focus();
}

function pretty(text) {
  try {
    const data = JSON.parse(text);
    if (data && typeof data === "object") return JSON.stringify(data, null, 2);
  } catch { /* not JSON: show it as it is */ }
  return text;
}

// While the drawer is open, the page behind it is out of reach of the keyboard and screen readers.
function setBackground(inert) {
  for (const node of document.querySelectorAll(".top, .layout")) node.inert = inert;
}

function closeEvidence() {
  if ($("drawer").hidden) return;
  $("drawer").hidden = true;
  setBackground(false);
  if (opener?.isConnected) opener.focus();
  opener = null;
}

// --- start ----------------------------------------------------------------------------------------------
document.addEventListener("keydown", (event) => { if (event.key === "Escape") closeEvidence(); });
$("investigate").addEventListener("click", () => investigate());
$("describe").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("description").value.trim();
  if (text) investigate(text);
  else $("description").focus();
});
resizer.observe($("plot"));
drawStages(null, {});
api("/api/overview").then((data) => {
  app.bundles = data.bundles;
  $("tag-model").textContent = data.model ? `Model: ${data.model}` : "No-LLM mode";
  if (data.watching) watch(data);
  else if (app.bundles.length) select(app.bundles[0]);
  else showProblem("No incident bundles were found in the folder given with --bundles.");
}).catch((error) => showProblem(`The dashboard could not load. ${error.message}`));

// With --source, an alert starts an investigation by itself. This page finds out and follows it.
async function watch(data) {
  $("describe").hidden = true;
  $("investigate").hidden = true;
  if (!Object.keys(data.live_runs).length) {
    $("kicker").textContent = "Watching";
    $("title").textContent = "Waiting for an alert";
    $("subtitle").textContent = "The next alert from the platform starts an investigation here. Nobody has to press anything.";
  }
  let shown = null;
  for (;;) {
    const latest = data.bundles.filter((b) => b.live && data.live_runs[b.id]).at(-1);
    if (latest && latest.id !== shown && !app.busy) {
      shown = latest.id;
      app.bundles = data.bundles;
      select(latest);
      await investigate(null, data.live_runs[latest.id]);
      $("investigate").hidden = false;
    }
    await wait(700);
    data = await api("/api/overview").catch(() => data);
  }
}
