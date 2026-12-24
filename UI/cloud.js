import {api, el, emblem} from "./panel.js";

const $ = s => document.querySelector(s);
const names = {codex:"Codex", claude:"Claude"};
const chat = $("#team-chat");
const feedback = $("#chat-feedback");
let state;

function usage(u) { return u.tokens.toLocaleString()+" tokens · ~$"+u.cost.toFixed(4); }
function elapsed() {
  const r = state?.run;
  if (!r) return;
  const seconds = ["running","paused"].includes(r.state) ? Date.now()/1000-r.started : r.elapsed;
  $("#progress-info").textContent = r.strategy+" · Round "+r.round+"/"+r.settings.rounds+
    " · "+r.completed+"/"+r.total+" steps · "+Math.max(0, Math.floor(seconds))+"s · "+
    usage(Object.values(r.usage).reduce((a,b) => ({tokens:a.tokens+b.tokens, cost:a.cost+b.cost})));
}
setInterval(elapsed, 1000);

function render(data) {
  const r = data.run;
  state = data;
  chat.hidden = !state.settings.enabled;
  const running = ["approval","paused","running","interrupted"].includes(r?.state);
  $("#team-status").textContent = r?.state || "Ready";
  $("#team-status").classList.toggle("failed", r?.state === "failed");
  $("#team-run").hidden = !r;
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
  const warnings = [...r.warnings];
  if (r.workspace && ["approval","interrupted"].includes(r.state)) warnings.push("Claude Code has full permissions in "+r.workspace+". Check for prior changes before resuming.");
  if (r.state === "approval") warnings.push("Approve sharing this task and its context with both providers. Usage charges may apply. For future unattended runs, turn the feature off and save, then turn it on and save again.");
  if (r.state === "paused") warnings.push("Paused after in-flight calls. The timeout continues.");
  $("#team-warnings").textContent = warnings.join("\n");
  const actions = {approve:["approval"],pause:["running"],resume:["paused","interrupted"],stop:running?[r.state]:[]};
  for (const btn of document.querySelectorAll("#run-controls button")) btn.hidden = !actions[btn.dataset.action].includes(r.state);
}

async function control(action) {
  feedback.textContent = "";
  try {
    render(await api("team", {action, id:state.run?.id}));
  } catch (e) { feedback.textContent = e.message; }
}
for (const btn of document.querySelectorAll("#run-controls button")) btn.onclick = () => control(btn.dataset.action);

const stream = new EventSource("/api/team/events");
stream.onmessage = event => render(JSON.parse(event.data));
stream.onerror = () => { if (!chat.hidden) $("#team-status").textContent = "Reconnecting…"; };
