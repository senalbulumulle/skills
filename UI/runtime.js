"use strict";

const select = selector => document.querySelector(selector);
const windowMs = 15 * 60 * 1000;
const intervalSelect = select("#refresh-interval");
const intervalKey = "hybrid-llm.refresh-interval";

try {
  const saved = localStorage.getItem(intervalKey);
  if (Array.from(intervalSelect.options).some(option => option.value === saved)) intervalSelect.value = saved;
} catch { /* The control also works when browser storage is unavailable. */ }
intervalSelect.addEventListener("change", () => {
  try { localStorage.setItem(intervalKey, intervalSelect.value); } catch { /* Use the current tab's value. */ }
});

for (const button of document.querySelectorAll(".header-actions button")) {
  button.addEventListener("click", () => {
    const panel = document.getElementById(button.getAttribute("aria-controls"));
    panel.showModal();
    panel.dispatchEvent(new Event("browse"));
  });
}

function utc(timestamp) {
  return new Date(timestamp).toISOString().slice(11, 16);
}

function seconds(ms) {
  return String(Number((ms / 1000).toFixed(ms < 1000 ? 3 : 1)));
}

function showRequest(run, emptyStatus) {
  const stages = run?.stages ?? {};
  const reverse = Object.keys(stages)[0] === "cloud" && Boolean(stages.local);
  const order = reverse ? ["cloud", "local"] : ["local", "cloud"];
  const names = {local: "Local", cloud: "Codex"};
  const labels = {"local-draft": "Local draft", "cloud-review": "Codex review",
    "cloud-plan": "Codex plan", "local-execute": "Local execution", "condense": "Local condensation"};
  const statuses = {"start": "Routing", "complete": "Complete", "failed": "Failed",
    "step-start": "Running", "step-done": "Step finished", "step-failed": "Step failed",
    "host-review": "Host review requested"};
  const ribbon = select(".ribbon");
  const dots = ribbon.querySelectorAll(".stations span:not(.seam)");
  const durations = ribbon.querySelectorAll(".durations span");
  const descriptions = [];
  let sum = 0, count = 0;
  order.forEach((backend, i) => {
    const stage = stages[backend];
    const label = labels[stage?.step] ?? names[backend];
    const duration = stage?.count ? seconds(stage.ms) + " s" : "—";
    dots[i].textContent = label;
    dots[i].className = backend === "cloud" ? "codex" : "local";
    durations[i].textContent = duration;
    durations[i].title = stage?.count ? stage.count + " measured step(s)" : "No completed step";
    if (stage) {
      sum += stage.ms;
      count += stage.count;
      descriptions.push(label + ", " + duration);
    }
  });
  ribbon.classList.toggle("reverse", reverse);
  ribbon.dataset.signal = stages.local && stages.cloud ? "both" : Object.keys(stages)[0] ?? "none";
  const status = statuses[run?.phase] ?? emptyStatus;
  select(".seam").textContent = status;
  ribbon.setAttribute("aria-label", [status, ...descriptions].join(". "));
  select(".total span").textContent = count ? seconds(sum) : "—";
  select(".total i").hidden = !count;
  select(".metrics div:last-child dd").textContent = run?.strategy ?? "—";
}

function showTeam(team, now) {
  const summary = select("#team-progress");
  summary.hidden = !team;
  if (!team) return;
  const delta = Math.max(0, now - team.at);
  const stage = team.stage === "review" && delta >= 600000 ? "expired" : team.stage;
  const active = ["analysis","peer review","refinement","review"].includes(stage);
  const participant = stage === "review" ? "Codex" : "Local";
  const label = active ? participant + " · " + stage : stage;
  select(".seam").textContent = label;
  const ribbon = select(".ribbon");
  ribbon.dataset.signal = active ? participant.toLowerCase() === "codex" ? "cloud" : "local" : "none";
  ribbon.setAttribute("aria-label", "Team Work Mode · " + label);
  const elapsed = active ? delta : stage === "expired" ? 600000 : 0;
  const total = seconds(team.elapsed + elapsed) + " s";
  const durations = team.times.map((ms,i) => seconds(ms + (i === team.round - 1 ? elapsed : 0)) + " s");
  summary.textContent = ["Team Work Mode", "Round " + team.round + "/" + team.limit, label,
    team.model || "Current model", "Round times " + durations.join(" / "), "Total " + total,
    team.tokens ? team.tokens + " local tokens reported" : ""].filter(Boolean).join(" · ");
}

function showChart({now = null, samples = [], markers = []} = {}) {
  const start = now - windowMs;
  const x = at => Math.max(0, Math.min(600, (at - start) / windowMs * 600)).toFixed(2);
  const peak = Math.max(1, ...samples.map(s => s.ms / 1000));
  const scale = 10 ** Math.floor(Math.log10(peak));
  const ceiling = Math.ceil(peak / scale) * scale;
  const ticks = [ceiling, ceiling / 2, 0];
  document.querySelectorAll(".scale span").forEach((span, i) => {
    span.textContent = samples.length ? ticks[i] + " s" : "—";
  });
  for (const backend of ["local", "cloud"]) {
    const points = samples.filter(s => s.backend === backend);
    let path = "";
    for (const point of points) {
      const y = Math.min(99, Math.max(1, 99 - point.ms / 1000 / ceiling * 98)).toFixed(2);
      path += path ? "H" + x(point.at) + "V" + y : "M" + x(point.at) + " " + y;
    }
    // A single observation still needs a visible mark at its timestamp.
    if (points.length) path += Number(x(points[points.length - 1].at)) > 598 ? "h-2" : "h2";
    select(backend === "local" ? ".plot .local" : ".plot .codex").setAttribute("d", path);
  }
  select(".fault-ticks").setAttribute("d", markers.map(at => "M" + x(at) + " 92V100").join(" "));
  document.querySelectorAll(".times span").forEach((span, i) => {
    span.textContent = now === null ? "—" : utc(start + i * windowMs / 3);
  });
  const caption = now === null ? "Telemetry unavailable" : samples.length ? "Time (UTC)" : "Time (UTC) · Awaiting steps";
  select(".chart figcaption").textContent = caption;
  select(".chart").setAttribute("aria-label", now === null ? caption :
    samples.length + " measured steps and " + markers.length + " HTTP faults in the last 15 minutes.");
}

function showFaults(faults, emptyMessage) {
  const list = select(".faults ul");
  list.replaceChildren();
  for (const fault of faults) {
    const li = document.createElement("li");
    const heading = document.createElement("div");
    heading.className = "fault-head";
    const code = document.createElement("code");
    const number = document.createElement("b");
    number.textContent = fault.code;
    code.append(number, " " + fault.name);
    const time = document.createElement("time");
    time.dateTime = new Date(fault.at).toISOString();
    time.textContent = utc(fault.at) + " UTC";
    heading.append(code, time);
    const message = document.createElement("p");
    const descriptions = {503: "Capacity reached", 502: "Backend request failed", 401: "Authentication failed",
      404: "Unknown endpoint", 405: "Unsupported method", 400: "Invalid request"};
    message.textContent = descriptions[fault.code] ?? "HTTP request failed";
    li.append(heading, message);
    list.append(li);
  }
  if (!faults.length) {
    const li = document.createElement("li");
    li.textContent = emptyMessage;
    list.append(li);
  }
}

async function refresh() {
  const badge = select(".session");
  let status;
  try {
    const response = await fetch("/api/runtime", {cache: "no-store", signal: AbortSignal.timeout(5000)});
    if (!response.ok) throw new Error("Dashboard unavailable");
    const state = await response.json();
    showRequest(state.latest, "Awaiting request");
    showTeam(state.team, state.now);
    showChart(state);
    showFaults(state.faults, "No HTTP faults recorded");
    status = "Connected";
  } catch {
    status = "Disconnected";
    showRequest(null, status);
    showTeam(null);
    showChart();
    showFaults([], "Fault data unavailable");
  } finally {
    if (badge.textContent !== status) badge.textContent = status;
    setTimeout(refresh, document.hidden ? 5000 : Number(intervalSelect.value));
  }
}

refresh();
