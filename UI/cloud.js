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
  $("#technical div").textContent = [r.settings.codex+" / "+r.settings.claude, r.workspace || "Text only",
    ...r.instructions.map(v => "You · "+v), ...r.messages.map(m => names[m.agent]+" · "+m.task),
    r.references].join("\n");
  const warnings = [...r.warnings];
  if (r.workspace && ["approval","interrupted"].includes(r.state)) warnings.push("Claude Code has full permissions in "+r.workspace+". Check for prior changes before resuming.");
  if (r.state === "approval") warnings.push("Approve sharing this task and its context with both providers. Usage charges may apply. For future unattended runs, turn the feature off and save, then turn it on and save again.");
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
