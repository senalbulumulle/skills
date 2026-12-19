import {api, el, emblem} from "./panel.js";

const $ = s => document.querySelector(s);
const names = {codex:"Codex", claude:"Claude"};
const labels = {lead:"Primary agent", strategy:"Strategy", output:"Response"};
const chat = $("#team-chat"), form = $("#team-form");
const feedback = $("#chat-feedback");
const input = $("textarea[aria-label='Team message']");
let state, running;

function field(key, options) {
  const control = el("select");
  control.name = key;
  for (const v of options) {
    control.add(new Option(names[v] || v[0].toUpperCase()+v.slice(1), v));
  }
  control.value = state.settings[key];
  const label = el("label", "", labels[key]);
  label.append(control);
  return label;
}

function usage(u) { return u.tokens.toLocaleString()+" tokens · ~$"+u.cost.toFixed(4); }
function elapsed() {
  const r = state?.run;
  if (!r) return;
  const seconds = ["running","paused"].includes(r.state) ? Date.now()/1000-r.started : r.elapsed;
  $("#progress-info").textContent = r.strategy+" · Round "+r.round+"/"+r.settings.rounds+
    " · "+r.completed+"/"+r.total+" tasks · "+Math.max(0, Math.floor(seconds))+"s · "+
    usage(Object.values(r.usage).reduce((a,b) => ({tokens:a.tokens+b.tokens, cost:a.cost+b.cost})));
}
setInterval(elapsed, 1000);

function render(data) {
  const r = data.run;
  const reset = !state || JSON.stringify(state.settings) !== JSON.stringify(data.settings);
  state = data;
  chat.hidden = !state.settings.enabled;
  if (reset) $("#overrides").replaceChildren(...["strategy","lead","output"].map(k => field(k, data.choices[k])));
  running = ["approval","paused","running","interrupted"].includes(r?.state);
  $("#team-status").textContent = r?.state || "Ready";
  $("#team-run").hidden = !r;
  $("#overrides").hidden = running;
  for (const label of form.querySelectorAll(".send-row label")) label.hidden = running;
  form.querySelector("button").textContent = running ? "Direct agents" : "Send";
  input.maxLength = running ? 1500 : 8000;
  if (!r) return;
  $("#objective").textContent = r.prompt;
  $("#team-history").hidden = !r.history.length;
  $("#team-history div").textContent = r.history.flat().join("\n\n");
  $("#team-chat .agents").replaceChildren(...Object.entries(r.usage).map(([agent, u]) => {
    const row = el("div",agent);
    const name = names[agent]+(r.lead === agent ? " · Lead" : "");
    const status = r.failed.includes(agent) ? "Unavailable" : r.busy[agent] || (running ? "Waiting" : r.state);
    row.append(emblem(agent),el("strong","",name),el("small","",usage(u)),el("span","",status));
    return row;
  }));
  const bar = $("#team-chat progress");
  bar.max = r.total;
  bar.value = r.completed;
  elapsed();
  $("#activity").hidden = !r.messages.length;
  const list = $("#activity div");
  const atEnd = list.scrollHeight-list.scrollTop-list.clientHeight < 32;
  if (list.dataset.run !== r.id || list.childElementCount !== r.messages.length) {
    list.dataset.run = r.id;
    list.replaceChildren();
  }
  if (!list.childElementCount) list.append(...r.messages.map(m => {
    const row = el("article");
    row.append(el("strong",m.agent,names[m.agent]+" → "+(m.agent==="codex"?"Claude":"Codex")+" · "+m.type+" · Round "+m.round),
      el("p","",m.text));
    for (const [key, value] of Object.entries(m.notes || {})) {
      if (key !== "summary") row.append(el("p", "", key[0].toUpperCase()+key.slice(1)+" · "+value));
    }
    if (m.file) {
      const changes = el("details");
      changes.append(el("summary", "", "Review file · "+m.file.check), el("pre", "", m.file.diff));
      if (m.file.valid) {
        const download = el("button", "", "Save reviewed copy");
        download.onclick = () => {
          const a = el("a");
          a.download = "team-proposal.txt";
          a.href = URL.createObjectURL(new Blob([m.file.source], {type:"text/plain"}));
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        };
        changes.append(download);
      }
      row.append(changes);
    }
    return row;
  }));
  if (atEnd) list.scrollTop = list.scrollHeight;
  $("#technical div").textContent = [r.settings.codex+" / "+r.settings.claude,
    ...r.instructions.map(v => "You · "+v), ...r.messages.map(m => names[m.agent]+" · "+m.task),
    r.references].join("\n");
  const warnings = [...r.warnings];
  if (["approval","interrupted"].includes(r.state)) warnings.push("Claude Code has full permissions. Commands and file changes can run without additional prompts. Check for prior changes before resuming.");
  if (r.state === "approval") warnings.push("Approve sending this request, recent history, shared references and subsequent directions to both cloud providers. Usage charges may apply.");
  if (r.state === "paused") warnings.push("Paused after in-flight calls. The timeout continues.");
  $("#team-warnings").textContent = warnings.join("\n");
  const answer = $("#team-answer");
  answer.textContent = r.state === "complete" ? r.answer : "";
  if (r.state === "complete" && r.settings.output === "individual") {
    answer.textContent = Object.keys(names).map(a => {
      const last = r.messages.filter(m => m.agent===a).pop();
      return last ? names[a]+"\n"+last.text : "";
    }).join("\n\n");
  }
  if (!running && $("#activity").dataset.finished !== r.id) {
    $("#activity").dataset.finished = r.id;
    $("#activity").open = r.settings.output === "transcript" || r.state !== "complete";
  } else if (running && $("#activity").dataset.active !== r.id) {
    $("#activity").dataset.active = r.id;
    $("#activity").open = true;
  }
  const actions = {approve:["approval"],pause:["running"],resume:["paused","interrupted"],stop:running?[r.state]:[]};
  for (const btn of document.querySelectorAll("#run-controls button")) btn.hidden = !actions[btn.dataset.action].includes(r.state);
}

async function control(action, extra={}) {
  feedback.textContent = "";
  try {
    render(await api("team", {action, id:state.run?.id, ...extra}));
    return true;
  } catch (e) { feedback.textContent = e.message; return false; }
}
for (const btn of document.querySelectorAll("#run-controls button")) btn.onclick = () => control(btn.dataset.action);

async function command(cmd) {
  if (["pause","resume","stop"].includes(cmd)) return control(cmd);
  if (cmd==="status") feedback.textContent = $("#team-status").textContent+" · "+$("#progress-info").textContent;
  else if (cmd==="budget") feedback.textContent = state.settings.tokens+" tokens · $"+state.settings.dollars+" per run";
  else if (["on","off"].includes(cmd)) render(await api("team/settings",{enabled:cmd==="on"}));
  else if (["review","debate","parallel","consensus"].includes(cmd) && !running) {
    form.elements.strategy.value = cmd==="review" ? "review and refine" : cmd;
    feedback.textContent = "Strategy selected for your next request.";
  } else throw new Error("Use /team status, budget, on, off, pause, resume, stop, review, debate, parallel or consensus.");
  return true;
}

form.onsubmit = async e => {
  e.preventDefault();
  const prompt = input.value.trim();
  const file = $("#reference").files[0];
  form.querySelector("button").disabled = true;
  try {
    let ok;
    if (prompt.startsWith("/team ")) ok = await command(prompt.slice(6).trim());
    else if (running) ok = await control("direct",{prompt});
    else {
      if (file?.size > 15500) throw new Error("Choose a text file under 15.5 KB.");
      const references = file ? file.name+"\n"+await file.text() : "";
      ok = await control("start",{prompt, references, fresh:$("#fresh").checked,
        ...Object.fromEntries(new FormData(form))});
    }
    if (ok) {
      input.value = "";
      if (!prompt.startsWith("/team ")) {
        $("#reference").value = "";
        $("#fresh").checked = false;
      }
    }
  } catch (error) { feedback.textContent = error.message; }
  finally { form.querySelector("button").disabled = false; }
};

const stream = new EventSource("/api/team/events");
stream.onmessage = event => render(JSON.parse(event.data));
stream.onerror = () => { if (!chat.hidden) $("#team-status").textContent = "Reconnecting…"; };
