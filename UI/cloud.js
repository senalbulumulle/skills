import {api, el, emblem} from "./panel.js";

const $ = s => document.querySelector(s);
const names = {codex:"Codex", claude:"Claude"};
const chat = $("#team-chat");
const feedback = $("#chat-feedback");
let state, selected;
const previous = new Map();
const alerts = $("#team-alerts");
alerts.hidden = !("Notification" in window);
alerts.onclick = async () => {
  if (Notification.permission !== "granted") await Notification.requestPermission();
  if (Notification.permission !== "granted") {
    feedback.textContent = "Allow notifications in browser settings to receive alerts.";
    return;
  }
  localStorage.teamAlerts = localStorage.teamAlerts === "on" ? "off" : "on";
  render(state);
};
$("#team-mode").onclick = async () => {
  const modes = state.choices.autonomy;
  const mode = modes[(modes.indexOf(state.settings.autonomy)+1)%modes.length];
  if (!confirm("Use "+mode+" mode for future runs? Supervised requires start and publication approval. Semi-autonomous pauses before publication. Autonomous publishes verified changes automatically.")) return;
  try { render(await api("team/settings", {autonomy:mode, approval:mode==="supervised"})); }
  catch (e) { feedback.textContent = e.message; }
};

function board(r) {
  const columns = ["Pending","Running","Review","Blocked","Done"].map(title => {
    const column = el("section");
    column.append(el("strong","",title));
    return column;
  });
  function card(index, item) {
    const box = el("article", item.agent);
    box.append(el("small","",names[item.agent]+(item.stage ? " · Stage "+item.stage : "")),el("div","",item.task));
    columns[index].append(box);
  }
  for (const j of r.pending || []) {
    const busy = r.busy[j.agent] === j.task;
    card(["failed","interrupted","paused","approval"].includes(r.state) ? 3 :
      busy ? (j.final || j.peer_review ? 2 : 1) : 0, j);
  }
  for (const j of r.audit || []) card(4,j);
  $("#team-board").replaceChildren(...columns);
  $("#team-thread").textContent = r.messages.map(m => names[m.agent]+" · "+m.type+" · Round "+m.round+
    "\n"+m.text+(m.notes?.checks ? "\nChecks — "+m.notes.checks : "")).join("\n\n");
  $("#team-changes").hidden = !r.workspace;
  $("#team-changes div").textContent = (r.files || []).join("\n")+"\n"+(r.diff || "No changes staged");
  function audit(run) {
    return (run.audit || []).map(j =>
      new Date(j.at*1000).toLocaleTimeString()+" · "+names[j.agent]+" · "+j.task+
      (j.check ? " · Passed "+j.check : "")+" · "+j.tokens+" tokens"+
      (j.decision ? "\n"+j.decision : "")+(j.checks ? "\n"+j.checks : "")).join("\n");
  }
  $("#team-log").textContent = [r.workspace || "Text task",audit(r),
    ...(r.archive || []).slice().reverse().map(old =>
      new Date(old.started*1000).toLocaleString()+" · "+old.state+" · "+old.prompt+"\n"+audit(old))
  ].join("\n\n");
  $("#team-result").textContent = r.state === "complete" ? r.answer : "";
}

function usage(u) { return u.tokens.toLocaleString()+" tokens · ~$"+u.cost.toFixed(4); }
function elapsed() {
  const r = state?.run;
  if (!r) return;
  const seconds = ["running","paused"].includes(r.state) ? Date.now()/1000-r.started : r.elapsed;
  $("#progress-info").textContent = r.strategy+" · Round "+r.round+"/"+r.settings.rounds+
    " · "+r.completed+"/"+r.total+" steps · "+Math.max(0, Math.floor(seconds))+"s · "+
    (r.state==="running" && r.completed ? "~"+Math.ceil(seconds*(r.total-r.completed)/r.completed)+"s left · " : "")+
    usage(Object.values(r.usage).reduce((a,b) => ({tokens:a.tokens+b.tokens, cost:a.cost+b.cost})));
}
setInterval(elapsed, 1000);

function render(data) {
  const runs = data.runs || (data.run ? [data.run] : []);
  const r = runs.find(item => item.id === selected) || data.run;
  state = {...data, run:r};
  $("#team-mode").textContent = data.settings.approval && data.settings.autonomy !== "supervised" ? "Approval required" : data.settings.autonomy;
  const notify = !alerts.hidden && localStorage.teamAlerts === "on" && Notification.permission === "granted";
  alerts.textContent = notify ? "Disable notifications" : "Enable notifications";
  $("#team-projects").replaceChildren(...runs.map(item => {
    const last = previous.get(item.id);
    previous.set(item.id,item.state);
    if (notify && last && last !== item.state && item.state !== "running") {
      try { new Notification("Cloud team · "+item.state); } catch {}
    }
    const button = el("button","",(item.workspace?.split("/").pop() || "Text")+" · "+item.state);
    button.title = item.workspace || item.prompt;
    button.setAttribute("aria-pressed",item.id === r?.id);
    button.onclick = () => { selected = item.id; render(data); };
    return button;
  }));
  chat.hidden = !state.settings.enabled;
  const running = ["approval","paused","running","interrupted"].includes(r?.state);
  $("#team-status").textContent = r?.state || "Ready";
  $("#team-status").classList.toggle("failed", r?.state === "failed");
  $("#team-run").hidden = !r;
  if (!r) return;
  board(r);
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
  if (r.state === "approval") warnings.push("Approve sharing this task and its context with both providers. Usage charges may apply.");
  if (r.state === "paused") warnings.push("Paused after in-flight calls. The timeout continues.");
  $("#team-warnings").textContent = warnings.join("\n");
  $('#run-controls [data-action="resume"]').textContent = r.awaiting_publication ? "Publish changes" : "Resume";
  const actions = {direct:running && !r.awaiting_publication ? [r.state] : [], approve:["approval"],pause:["running"],resume:["paused","interrupted"],stop:running?[r.state]:[]};
  for (const btn of document.querySelectorAll("#run-controls button")) btn.hidden = !actions[btn.dataset.action].includes(r.state);
}

async function control(action) {
  feedback.textContent = "";
  try {
    const prompt = action === "direct" ? window.prompt("Direction for the team or @codex / @claude") : undefined;
    if (action === "direct" && !prompt) return;
    render(await api("team", {action, prompt, id:state.run?.id}));
  } catch (e) { feedback.textContent = e.message; }
}
for (const btn of document.querySelectorAll("#run-controls button")) btn.onclick = () => control(btn.dataset.action);

const stream = new EventSource("/api/team/events");
stream.onmessage = event => render(JSON.parse(event.data));
stream.onerror = () => { if (!chat.hidden) $("#team-status").textContent = "Reconnecting…"; };
