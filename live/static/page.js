"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === "onclick" ? node.addEventListener("click", v) : node.setAttribute(k, v);
  node.append(...children);
  return node;
};
const svg = (tag, attrs) => {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
};
const FILES = ["sql/01_load.sql", "sql/02_parse.sql", "sql/03_on_time.sql", "config/pipeline.yaml"];
const when = (iso) => new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
// Live regions are only written when the words change, or a screen reader repeats them every second.
const setText = (node, text) => { if (node.textContent !== text) node.textContent = text; };
const percent = (v) => (v === null ? "no data" : `${(v * 100).toFixed(1)}%`);

async function ask(path, body) {
  const options = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const reply = await fetch(path, options);
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || String(reply.status));
  return data;
}

async function act(name, body) {
  try {
    say((await ask(`/api/${name}`, body)).done);
  } catch (error) {
    say(`Not done: ${error.message}.`, true);
  }
}

function say(text, bad = false) {
  setText($("reply"), text);
  $("reply").classList.toggle("bad", bad);
}

function chart(hub, state) {
  const w = 300, h = 92, y = (v) => 6 + (1 - v) * (h - 12), x = (i) => (i / (state.hours.length - 1)) * w;
  const root = svg("svg", { viewBox: `0 0 ${w} ${h}`, preserveAspectRatio: "none", role: "img", "aria-label": `${hub.name}, on-time rate in the last ${state.hours.length} hours` });
  let d = "", pen = "M";
  hub.values.forEach((v, i) => {
    if (v === null) pen = "M";
    else { d += `${pen}${x(i).toFixed(1)} ${y(v).toFixed(1)}`; pen = "L"; }
  });
  const line = { fill: "none", "vector-effect": "non-scaling-stroke" };
  root.append(svg("path", { ...line, d: `M0 ${y(0)}H${w}`, stroke: "#b9c6cd" }));
  root.append(svg("path", { ...line, d: `M0 ${y(state.alert_below)}H${w}`, stroke: "#5a6a76", "stroke-dasharray": "2 4" }));
  root.append(svg("path", { ...line, d, stroke: "#1c5fb8", "stroke-width": 2.5, "stroke-linejoin": "round" }));
  return root;
}

function draw(state) {
  $("clock").textContent = `${when(state.now)} UTC, one hour every ${state.pace} seconds`;
  $("hubs").replaceChildren(...state.hubs.map((hub) => {
    const last = hub.values.at(-1);
    return el("article", { class: `hub ${last === null || last < state.alert_below ? "bad" : ""}` }, el("header", {}, el("strong", {}, hub.name), el("b", {}, percent(last))), chart(hub, state));
  }));
  $("chart-note").textContent = `Parcels delivered on time in the last ${state.hours.length} hours, from 0 to 100%. Dotted line: alert below ${Math.round(state.alert_below * 100)}%.`;
  const alert = state.alert, open = alert && !alert.recovered;
  $("status").classList.toggle("bad", Boolean(open));
  setText($("headline"), open ? "Alert: something broke" : alert ? "Back to normal" : "All hubs are healthy");
  setText($("detail"), state.problem ? `The last run stopped: ${state.problem}`
    : open ? `${alert.text}. ${alert.told === "sent" ? "Alibi got the alert and is reading the evidence." : `Alibi did not get it: ${alert.told}.`}`
    : alert ? `The alert from ${when(alert.at)} ended at ${when(alert.recovered)}.`
    : "The pipeline runs every hour. Break it, and an alert goes to Alibi.");
  $("alibi").hidden = !alert || alert.told !== "sent" || !state.alibi;
  if (state.alibi) $("alibi").href = state.alibi;
  if (!$("faults").children.length) {
    $("faults").append(...state.faults.map((f) => el("li", {}, el("button", { type: "button", onclick: () => act("break", { fault: f.id }) }, el("strong", {}, f.title), el("span", {}, f.detail)))));
  }
  $("noise").checked = state.noise;
  $("commits").replaceChildren(...state.commits.map((c) => el("li", {}, el("code", {}, c.id), el("div", {}, c.summary, " ", el("span", {}, c.author)))));
  $("errors").textContent = state.errors.map((e) => `${e.timestamp.slice(5, 16).replace("T", " ")} ${e.service}: ${e.message}`).join("\n") || "No errors.";
  $("reads").textContent = state.reads;
  $("writes").textContent = state.refused_writes;
  $("repo").textContent = state.repo;
}

let open = FILES[1];
async function show(path) {
  open = path;
  // The tabs are built once and then only updated, so the focused one keeps focus.
  if (!$("tabs").children.length) $("tabs").append(...FILES.map((f) => el("button", { type: "button", onclick: () => show(f) }, f)));
  for (const tab of $("tabs").children) tab.setAttribute("aria-pressed", String(tab.textContent === open));
  $("text").value = await (await fetch(`/api/files/${path}`)).text();
}

$("restore").addEventListener("click", async () => { await act("restore", {}); if ($("editor").open) show(open); });
$("noise").addEventListener("change", (event) => act("noise", { on: event.target.checked }));
$("save").addEventListener("click", () => act("edit", { path: open, text: $("text").value }));
$("editor").addEventListener("toggle", () => { if ($("editor").open) show(open); });

(async () => {
  for (;;) {
    try {
      draw(await ask("/api/state"));
    } catch {
      setText($("headline"), "The platform stopped answering");
      setText($("detail"), "Start it again with: python -m live");
    }
    await new Promise((done) => setTimeout(done, 1000));
  }
})();
