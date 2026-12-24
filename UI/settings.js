import { addIcons, api, button, drawHardware, el, emblem } from "./panel.js";

const panel = document.querySelector("#settings-panel");
const $ = selector => panel.querySelector(selector);
const query = $("#feature-query"), cards = $("#feature-cards"), save = $("#save-features");
const sections = [...panel.querySelectorAll("[data-section]")];
const defaults = {team_work_progress:true, team_work_max_rounds:3, team_work_local_model:""};
const catalog = {
  suggest_advanced_prompts: {
    title: "Suggest Advanced Prompts",
    description: "Turn a request into a structured prompt you can review and paste into Codex.",
    examples: [
      ["Use your last request", "$suggest_advanced_prompts"],
      ["Start with a new request", "$suggest_advanced_prompts Create a settings screen."]
    ]
  },
  team_work_mode: {
    title: "Team Work Mode",
    description: "Enable Codex and your local language model to collaborate, challenge each other's reasoning, and refine solutions through multiple rounds of discussion.",
    examples: [["Use your last request", "$team_work_mode"],
      ["Start with a new request", "$team_work_mode Investigate a performance bottleneck."]]
  },
  team_work_mode_cloud: {
    title: "Team Work Mode (Cloud)",
    description: "Use $team_work_mode_cloud in Codex to start both models together. Both agents edit project copies and review the merged result. Claude has full host permissions. Follow progress or stop a run on the dashboard.",
    warning: "Once enabled, tasks start without approval. Both providers can receive project data and charge for usage. Claude Code has full permissions to run commands and edit files.",
    examples: []
  }
};
const details = {
  local: {local_api: "Backend", local_model: "Model", local_timeout: "Timeout (seconds)"},
  cloud: {default_cloud: "Provider", mcp_cloud: "MCP provider", cloud_timeout: "Timeout (seconds)"},
  routing: {default_strategy: "Strategy", cascade_threshold: "Cascade threshold", compress_threshold: "Compress at (characters)"},
  server: {listen_addr: "Listen address", port: "Port", max_conns: "Max connections"},
  advanced: {max_depth: "Max cloud depth", max_output: "Max output (bytes)", chunk_chars: "Chunk size (characters)"}
};

let state, loading, saving = false;
const switches = new Map();
addIcons(panel);

function report(text, failed = false) {
  const message = $("#settings-feedback span");
  message.textContent = text;
  message.classList.toggle("warning", failed);
}

function value(input) {
  if (input.type === "checkbox") return input.checked;
  return input.name === "team_work_max_rounds" ? Number(input.value) : input.value;
}

function assign(input, v) {
  if (input.type === "checkbox") input.checked = v;
  else input.value = v;
}

function teamOptions() {
  const controls = el("div", "team-options");
  const rounds = el("select"), model = el("select"), progress = el("input");
  progress.type = "checkbox";
  for (let i=1; i<=8; i++) rounds.add(new Option(i, i));
  model.add(new Option("Current model", ""));
  const selected = state.features.team_work_local_model;
  if (selected) model.add(new Option(selected, selected));
  for (const [name, title, input] of [["max_rounds","Max rounds",rounds],
      ["local_model","Local model",model], ["progress","Show progress",progress]]) {
    const key = "team_work_" + name;
    input.name = key;
    assign(input, state.features[key]);
    switches.set(key, input);
    input.onchange = update;
    const label = el("label","",title);
    label.append(input);
    if (state.locked.includes(key)) label.append(" (locked)");
    controls.append(label);
  }
  api("models", null, loading.signal).then(data => {
    for (const name of data.models) if (name !== selected) model.add(new Option(name,name));
    if (!data.reachable) controls.append("Model inventory unavailable.");
  }).catch(() => controls.append("Model inventory unavailable."));
  return controls;
}

function changes() {
  const result = {};
  for (const [key, input] of switches) {
    if (value(input) !== state.features[key]) result[key] = value(input);
  }
  return result;
}

function update() {
  const dirty = Object.keys(changes()).length > 0;
  for (const [key, input] of switches) {
    input.disabled = saving || state.locked.includes(key);
    if (catalog[key]) input.previousElementSibling.textContent = input.checked ? "Enabled" : "Disabled";
  }
  for (const control of panel.querySelectorAll(".exit, #to-overview, #to-models, #cancel-features")) {
    control.disabled = saving;
  }
  $("#restore-features").disabled = saving || ![...switches].some(([key,input]) => !input.disabled && value(input) !== (defaults[key] ?? false));
  save.disabled = saving || !dirty;
  report(saving ? "Saving…" : dirty ? "Unsaved changes" : "");
}

function commandExample(label, command) {
  const example = el("div", "example");
  const copy = button("", async () => {
    try {
      await navigator.clipboard.writeText(command);
      report("Command copied.");
    } catch {
      report("Select the command text and copy it manually.", true);
    }
  }, "copy", "copy");
  copy.setAttribute("aria-label", "Copy command · " + label);
  const row = el("div", "command");
  row.append(el("code", "", command), copy);
  example.append(label, row);
  return example;
}

function featureCard(key, feature) {
  const card = el("article", "library-row feature-card");
  const header = el("header");
  const toggle = el("label", "feature-toggle");
  const input = el("input");
  input.type = "checkbox";
  input.setAttribute("role", "switch");
  input.setAttribute("aria-label", feature.title);
  input.name = key;
  input.checked = state.features[key];
  input.onchange = update;
  switches.set(key, input);
  toggle.append(el("span"), input);
  header.append(emblem(key), el("h4", "", feature.title), toggle);
  const examples = el("div", "examples");
  for (const [label, command] of feature.examples) examples.append(commandExample(label, command));
  card.append(header, el("p", "", feature.description));
  if (key === "team_work_mode") card.append(teamOptions());
  if (feature.warning) card.append(el("p", "warning", feature.warning));
  if (feature.examples.length) card.append(examples);
  card.dataset.search = [feature.title, feature.description, ...feature.examples.flat()].join(" ").toLowerCase();
  if (state.locked.includes(key)) {
    card.append(el("p", "warning", "Controlled by HYBRID_LLMS_" + key.toUpperCase() + "."));
  }
  return card;
}

function filter() {
  const text = query.value.trim().toLowerCase();
  for (const card of cards.children) card.hidden = !card.dataset.search.includes(text);
  $("#no-features").hidden = !state || !!cards.querySelector(".feature-card:not([hidden])");
}

function revealSection() {
  const active = $(".categories [aria-pressed=true]");
  const strip = $(".categories");
  strip.scrollLeft = active.offsetLeft - (strip.clientWidth - active.offsetWidth) / 2;
}
new ResizeObserver(revealSection).observe($(".categories"));

function show(section) {
  for (const item of sections) item.setAttribute("aria-pressed", item.dataset.section === section);
  revealSection();
  $("#features").hidden = $("footer").hidden = section !== "features";
  $("#general-settings").hidden = section !== "general";
  $("#runtime-settings").hidden = !details[section];
  if (details[section]) {
    $("#runtime-settings h3").textContent = $("[aria-pressed=true]").textContent;
    const list = $("#runtime-settings dl");
    list.replaceChildren();
    if (state) {
      for (const [key, label] of Object.entries(details[section])) {
        list.append(el("dt", "", label), el("dd", "", state.runtime[key] === "" ? "Automatic" : state.runtime[key]));
      }
    }
  }
}

async function load() {
  state = null;
  switches.clear();
  cards.replaceChildren();
  $("#settings-machine").replaceChildren();
  $("#config-location").textContent = "";
  $("#retry-features").hidden = true;
  update();
  filter();
  report("Loading settings…");
  loading?.abort();
  const request = new AbortController();
  loading = request;
  try {
    const [data, team] = await Promise.all([
      api("features", null, request.signal),
      api("team", null, request.signal).catch(() => null)
    ]);
    if (team) data.features.team_work_mode_cloud = team.settings.enabled;
    if (request.signal.aborted) return;
    state = data;
    $("#config-location").textContent = state.config_file || "~/.config/hybrid-llms/config";
    drawHardware($("#settings-machine"), state.hardware);
    for (const [key, feature] of Object.entries(catalog)) {
      if (typeof state.features[key] === "boolean") cards.append(featureCard(key, feature));
    }
    update();
    filter();
    show($("[aria-pressed=true]").dataset.section);
    if (!team) {
      report("Cloud team settings unavailable. Check the dashboard configuration.", true);
      $("#retry-features").hidden = false;
    }
  } catch (error) {
    if (request.signal.aborted) return;
    report(error.message, true);
    $("#retry-features").hidden = false;
  }
}

save.onclick = async () => {
  const {team_work_mode_cloud, ...pending} = changes();
  let cloudSaved = false;
  saving = true;
  update();
  try {
    if (team_work_mode_cloud !== undefined) {
      const team = await api("team/settings", team_work_mode_cloud ? {enabled:true, approval:false} : {enabled:false},
                             AbortSignal.timeout(20000));
      state.features.team_work_mode_cloud = team.settings.enabled;
      cloudSaved = true;
    }
    if (Object.keys(pending).length) {
      const data = await api("features", pending, AbortSignal.timeout(20000));
      Object.assign(state.features, data.features);
    }
    for (const [key, input] of switches) assign(input, state.features[key]);
    saving = false;
    update();
    report("Changes saved.");
  } catch (error) {
    saving = false;
    update();
    report((cloudSaved ? "Cloud switch saved. " : "") + error.message, true);
  }
};
$("#restore-features").onclick = () => {
  for (const [key,input] of switches) if (!input.disabled) assign(input, defaults[key] ?? false);
  query.value = "";
  filter();
  update();
};
$("#retry-features").onclick = load;
query.oninput = () => { show("features"); filter(); };
for (const item of sections) item.onclick = () => show(item.dataset.section);
$("#cancel-features").onclick = $(".exit").onclick = $("#to-overview").onclick = () => panel.close();
$("#to-models").onclick = () => {
  panel.close();
  document.querySelector('[aria-controls="models-panel"]').click();
};
panel.addEventListener("cancel", event => { if (saving) event.preventDefault(); });
panel.addEventListener("browse", () => {
  panel.scrollTop = 0;
  query.value = "";
  show("features");
  load();
});
panel.addEventListener("close", () => {
  if (panel.open) return;
  loading?.abort();
  if (location.hash === "#features") history.replaceState(null, "", location.pathname + location.search);
});
function openFeatures() {
  if (location.hash === "#features" && !panel.open) document.querySelector('[aria-controls="settings-panel"]').click();
}
window.addEventListener("hashchange", openFeatures);
window.addEventListener("DOMContentLoaded", openFeatures);
