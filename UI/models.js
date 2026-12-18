"use strict";
(() => {
  const $ = selector => document.querySelector(selector);
  const panel = $("#models-panel"), detail = $("#model-detail"), query = $("#model-query");
  const filters = $("#model-filters"), sort = $("#model-sort"), catalog = $("#catalog");
  const categories = {
    recommended: "Recommended for your Mac", trending: "Trending small models",
    coding: "Coding and development", reasoning: "Reasoning", general: "General purpose",
    tiny: "Ultra-lightweight models under 1B", recent: "Recently updated"
  };
  const paths = {
    compass: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M16 8l-2.5 5.5L8 16l2.5-5.5Z",
    layers: "M2 7l10-5 10 5-10 5Z M2 12l10 5 10-5 M2 17l10 5 10-5",
    download: "M12 3v12m-5-5 5 5 5-5 M4 15v5h16v-5",
    search: "M17 10a7 7 0 1 0-14 0 7 7 0 1 0 14 0 M15 15l6 6",
    close: "M5 5l14 14M19 5 5 19", trend: "M2 18l7-8 5 4 8-9m-7 0h7v7",
    spark: "M10 3Q10 12 2 12Q10 12 10 21Q10 12 18 12Q10 12 10 3ZM19 2v6m-3-3h6",
    code: "M7 7l-5 5 5 5M17 7l5 5-5 5M14 4l-4 16",
    orbit: "M2 12a10 5 40 1 0 20 0 10 5 40 1 0-20 0 M2 12a10 5-40 1 0 20 0 10 5-40 1 0-20 0",
    globe: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 2q-9 10 0 20 9-10 0-20 M2 12h20",
    bolt: "M14 2 4 14h7l-1 8 10-12h-7Z", clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 6v6l4 2",
    filter: "M3 6h4m4 0h10M3 18h10m4 0h4M7 4h4v4H7ZM13 16h4v4H13Z",
    chip: "M5 5h14v14H5ZM9 9h6v6H9ZM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
    heart: "M12 21 3 12C-2 5 7 0 12 7c5-7 14-2 9 5Z"
  };
  const svgNS = "http://www.w3.org/2000/svg";
  function svg(tag, attrs) {
    const node = document.createElementNS(svgNS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    return node;
  }
  function icon(name) {
    const node = svg("svg", {viewBox:"0 0 24 24", "aria-hidden":true, fill:"none", stroke:"currentColor",
      "stroke-width":1.65, "stroke-linejoin":"round", "stroke-linecap":"round"});
    node.append(svg("path", {d:paths[name]}));
    return node;
  }
  panel.querySelectorAll("[data-icon]").forEach(el => el.prepend(icon(el.dataset.icon)));
  function emblem(seed) {
    const n = [...seed].reduce((sum,c) => sum + c.charCodeAt(0), 0);
    const art = svg("svg", {viewBox:"-24 -24 48 48", "aria-hidden":true, class:"emblem", fill:"none"});
    const colors = ["#ecabff","#f4b692","#bfafff","#ffce76","#9adfcf","#f4a8ce"];
    for (let i=0; i<16; i++) {
      art.append(svg("ellipse", {rx: 8 + n%6, ry: 16, cy: 5, transform:"rotate(" + i*22.5 + ")",
        stroke:colors[n%colors.length], "stroke-width":.85, opacity:.56 + i/40}));
    }
    return art;
  }
  function el(tag, cls="", text="") {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    node.textContent = text;
    return node;
  }
  function button(text, run, cls="", symbol) {
    const node = el("button", cls, text);
    node.type = "button";
    if (symbol) node.prepend(icon(symbol));
    node.onclick = run;
    return node;
  }
  function link(repo) {
    const a = el("a", "", "Hugging Face ↗");
    a.href = "https://huggingface.co/" + repo;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }
  const count = n => n == null ? "—" : new Intl.NumberFormat("en", {notation:"compact", maximumFractionDigits:2}).format(n);
  const bytes = n => n >= 1e9 ? +(n/1e9).toFixed(2) + " GB" : +(n/1e6).toFixed(1) + " MB";
  const ram = n => n ? +(n/2**30).toFixed(1) + " GiB" : "Unknown";
  const stateText = s => s[0].toUpperCase() + s.slice(1);
  let tab = "discover", category = "recommended", inventory, jobs = [], stream;
  let results = [], next, loading, timer, lastSearch, busy = false;
  const report = text => { $("#models-status").textContent = text; };
  async function api(path, body, signal) {
    const response = await fetch("/api/" + path, body ? {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
    } : {signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Request failed. Try again.");
    return data;
  }
  function drawMachine() {
    const hw = inventory.hardware;
    const title = el("div","machine-title",hw.chip);
    title.prepend(icon("chip"));
    const specs = el("div","specs");
    for (const [name,value] of [[hw.mac ? "Unified memory" : "Memory",ram(hw.total)],["Available",ram(hw.available)],["Disk free",bytes(hw.free)]]) {
      const item = el("div","",name);
      item.append(el("strong","",value));
      specs.append(item);
    }
    $("#machine").replaceChildren(title,specs);
    const active = el("span","","Local model  ");
    active.append(el("b","",inventory.selected_model || (inventory.configured_model === "(first model found)" ?
      "None selected" : inventory.configured_model)));
    const cli = el("span","","Codex CLI  ");
    cli.append(el("b","",inventory.codex_installed ? "Installed" : "Unavailable"));
    $("#local-summary").replaceChildren(active,cli);
    if (inventory.backend !== "managed") $("#local-summary").append(el("span","","Switch to the managed backend to install GGUF files."));
  }
  async function refreshInventory() {
    if (busy) return;
    try {
      inventory = await api("models");
      drawMachine();
      if (tab === "installed") installed();
      updateButtons();
    } catch {
      report("Model inventory unavailable. Check Hybrid-LLM and refresh.");
      if (tab === "installed") installed();
    }
  }
  function navigate(dest) {
    tab = dest;
    report("");
    panel.scrollTop = 0;
    for (const btn of panel.querySelectorAll("[data-tab]")) {
      const key = btn.dataset.tab;
      if (key === tab) btn.setAttribute("aria-current","page");
      else btn.removeAttribute("aria-current");
      $("#" + key).hidden = key !== tab;
    }
    const [title, emphasis, subtitle] = {
      discover:["Discover ", "models", "Hugging Face  ·  GGUF  ·  Up to 4B parameters"],
      installed:["Installed ", "models", "Manage the models available to Hybrid-LLM."],
      downloads:["Model ", "downloads", "Downloads continue while the dashboard server is running."]
    }[tab];
    $("#library-heading").replaceChildren(title,el("i","",emphasis));
    $("#library-subtitle").textContent = subtitle;
    if (tab === "discover") {
      if (!loading && (!lastSearch || Date.now() - lastSearch > 300000)) search();
    } else if (tab === "installed") {
      installed();
      refreshInventory();
    } else transfers();
  }
  panel.querySelectorAll("[data-tab]").forEach(btn => btn.onclick = () => navigate(btn.dataset.tab));
  panel.querySelectorAll("[data-category]").forEach(btn => btn.onclick = () => {
    category = btn.dataset.category;
    panel.querySelectorAll("[data-category]").forEach(b => b.setAttribute("aria-pressed", b === btn));
    sort.value = "best";
    search();
  });
  $("#filter-toggle").onclick = () => {
    filters.hidden = !filters.hidden;
    $("#filter-toggle").setAttribute("aria-expanded", !filters.hidden);
  };
  filters.onchange = render;
  filters.onreset = () => setTimeout(render);
  sort.onchange = () => search();
  query.onkeydown = event => {
    if (event.key === "Escape") {
      event.preventDefault();
      panel.close();
    }
  };
  query.oninput = () => {
    if (tab !== "discover") {
      lastSearch = Date.now();
      navigate("discover");
    }
    panel.scrollTop = 0;
    clearTimeout(timer);
    loading?.abort();
    timer = setTimeout(() => search(), 400);
  };
  function updateOptions() {
    for (const key of ["family","license","quant"]) {
      const select = filters.elements[key];
      const value = select.value;
      const options = new Set(results.flatMap(m => key === "quant" ? m.variants.map(v=>v.quant) : m[key]));
      if (value) options.add(value);
      select.length = 1;
      for (const text of [...options].sort()) select.add(new Option(text,text));
      select.value = value;
    }
  }
  async function search(more=false) {
    clearTimeout(timer);
    loading?.abort();
    const current = loading = new AbortController();
    const term = query.value.trim();
    if (!more) report("");
    $("#category-heading").textContent = term ? "Results for “" + term + "”" : categories[category];
    $("#more").replaceChildren("Checking Hugging Face metadata…");
    if (!more) {
      results = [];
      next = null;
      catalog.replaceChildren(...Array.from({length:6},()=>el("div","placeholder")));
    }
    try {
      for (let i=0; i<3; i++) {
        const params = new URLSearchParams({q:term,category,sort:sort.value});
        if (next) params.set("page",next);
        const data = await api("discover?" + params, null, current.signal);
        if (current.signal.aborted) return;
        for (const item of data.models) if (!results.some(m=>m.id===item.id)) results.push(item);
        next = data.next;
        if (data.warning) report(data.warning);
        if (!next || data.models.length) break;
      }
      lastSearch = Date.now();
      loading = null;
      updateOptions();
      render();
    } catch (err) {
      if (current.signal.aborted) return;
      loading = null;
      lastSearch = null;
      if (!more) catalog.replaceChildren();
      $("#more").replaceChildren(err.message, button("Retry",()=>search(more)));
    }
  }
  function render() {
    if (loading && !results.length) return;
    const f = Object.fromEntries(new FormData(filters));
    const entries = [];
    for (const m of results) {
      if (["license","family","use"].some(k => f[k] && f[k] !== m[k])) continue;
      if (f.params && (m.params < 1e9 ? "1" : m.params < 2e9 ? "2" : "4") !== f.params) continue;
      const choices = m.variants.filter(v=>(!f.quant || f.quant===v.quant) && (!f.fit || f.fit===v.fit)
        && (!f.size || v.size<=Number(f.size)*1e9));
      if (choices.length) entries.push([m,choices.find(v=>v.file===m.recommended) || choices[0]]);
    }
    if (sort.value === "size") entries.sort((a,b)=>a[1].size-b[1].size);
    catalog.replaceChildren(...entries.map(([m,v])=>tile(m,v)));
    const footer = $("#more");
    footer.replaceChildren();
    if (!entries.length) footer.append("No matching small models here. Try another search or clear filters.");
    if (next) footer.append(button("Load more",()=>search(true)));
    const active = Object.values(f).filter(Boolean).length;
    if (active && next && !entries.length) footer.prepend("Filters apply to loaded results. ");
    $("#filter-toggle").replaceChildren(icon("filter"),active ? "Filters (" + active + ")" : "Filters");
  }
  function fit(v) {
    const label = el("span","fit",v.fit);
    label.dataset.level = v.fit;
    label.title = v.explanation;
    return label;
  }
  function tile(m,v) {
    const [author,name] = m.id.split("/");
    const card = el("article","model-tile");
    const top = el("div","byline");
    top.append(emblem(m.family + author),el("span","",author),fit(v));
    const title = button(name.replace(/[-_]GGUF$/i,""),()=>inspect(m,v),"tile-name");
    title.title = m.id;
    const stats = el("div","file-stats");
    for (const text of [count(m.params),v.quant,bytes(v.size)]) stats.append(el("span","",text));
    const bottom = el("div","model-bottom");
    const popularity = el("div","popularity");
    popularity.append(icon("download"),count(m.downloads),icon("heart"),count(m.likes));
    popularity.title = (m.downloads ?? "Unknown") + " downloads · " + (m.likes ?? "Unknown") + " likes";
    popularity.setAttribute("aria-label",popularity.title);
    bottom.append(popularity,installButton(m,v));
    card.append(top,title,el("p","caption",m.description),stats,
      el("p","caption","Est. " + ram(v.memory) + " RAM  ·  " + m.license),bottom);
    return card;
  }
  function installButton(m,v) {
    const btn = button("Install",async ()=>{
      btn.disabled = true;
      const error = detail.open ? $("#variant-error") : $("#models-status");
      error.textContent = "";
      try {
        await api("downloads",{action:"install",repo:m.id,revision:m.revision,file:v.file});
        if (detail.open) detail.close();
        navigate("downloads");
      } catch (err) {
        error.textContent = err.message;
        if (!detail.open) error.scrollIntoView({block:"center"});
        btn.disabled = false;
      }
    },"install","download");
    btn.dataset.file = v.file;
    btn.dataset.fit = v.fit;
    updateButton(btn);
    return btn;
  }
  function updateButton(btn) {
    const name = btn.dataset.file;
    const job = jobs.find(j=>j.file===name && !["cancelled","complete"].includes(j.state));
    const text = inventory?.models.includes(name) ? "Installed" : job ? stateText(job.state) : "Install";
    btn.disabled = text !== "Install" || inventory?.backend !== "managed" || btn.dataset.fit==="Incompatible";
    btn.replaceChildren(text);
    if (text==="Install") btn.prepend(icon("download"));
    btn.setAttribute("aria-label",text + " " + name);
  }
  function updateButtons() { panel.querySelectorAll("[data-file]").forEach(updateButton); }
  function openDetail(title) {
    const close = button("",()=>detail.close(),"exit","close");
    close.setAttribute("aria-label","Close details");
    const heading = el("h3","",title);
    heading.id = "detail-heading";
    detail.replaceChildren(close,heading);
    detail.showModal();
    detail.scrollTop = 0;
  }
  function inspect(m,initial) {
    openDetail(m.id);
    const select = el("select");
    select.setAttribute("aria-label","GGUF variant");
    for (const v of m.variants) {
      select.add(new Option(v.quant + " · " + bytes(v.size) + (m.recommended===v.file ? " · Recommended" : "") + " · " + v.file,v.file));
    }
    select.value = initial.file;
    const info = el("div");
    function variant() {
      const v = m.variants.find(v=>v.file===select.value);
      const actions = el("div","actions");
      actions.append(installButton(m,v),link(m.id));
      const error = el("p","warning");
      error.id = "variant-error";
      info.replaceChildren(fit(v),el("p","",v.explanation),el("p","caption","Estimated " + ram(v.memory) +
        " RAM for short context (file × 1.15 + 1 GiB). Longer contexts use more memory. The recommendation prioritizes headroom, then Q5_K_M or Q4_K_M."),actions,error);
    }
    select.onchange = variant;
    variant();
    const readme = el("details"), content = el("pre","","Loading…");
    readme.append(el("summary","","Model card · README"),content);
    readme.ontoggle = async () => {
      if (!readme.open || content.dataset.ready) return;
      try {
        const data = await api("card?repo=" + encodeURIComponent(m.id));
        content.textContent = data.text;
        content.dataset.ready = "true";
      } catch (err) { content.textContent = err.message; }
    };
    detail.append(el("p","",m.description),el("p","caption",m.params.toLocaleString() + " parameters · " +
      (m.context ? m.context.toLocaleString() + " token context" : "Unknown context") + " · " + m.license +
      " · Updated " + (m.updated?.slice(0,10) || "unknown")),el("p","","Choose a GGUF variant"),select,info,readme);
  }
  async function localAction(model,action) {
    if (busy) return;
    busy = true;
    report(action==="switch" ? "Checking and loading " + model + "…" : "");
    installed();
    try {
      inventory = await api("models",{model,action});
      report("");
      drawMachine();
      updateButtons();
    } catch (err) { report(err.message); }
    finally {
      busy = false;
      installed();
      if (action==="switch") refreshInventory();
    }
  }
  function installed() {
    const section = $("#installed");
    const head = el("div","catalog-tools");
    const models = inventory?.entries || [];
    const size = models.reduce((sum,m)=>sum + (m.size_gb || 0),0);
    head.append(el("h3","",inventory ? models.length + " models" + (inventory.backend==="managed" ? " · " + bytes(size*1e9) : "") : "Reading inventory…"),
      button("Refresh",()=>{report(""); refreshInventory();}));
    section.replaceChildren(head);
    if (!inventory) return;
    if (inventory.model_locked) section.append(el("p","caption","HYBRID_LLMS_LOCAL_MODEL locks the default. Clear it to switch."));
    if (!models.length) {
      section.append(el("p","",inventory.reachable ? "No local models found." : "Local backend unavailable or model directory missing."),
        button("Discover models",()=>navigate("discover")));
    }
    for (const m of models) {
      const row = el("article","library-row"), title = el("div","row-title"), actions = el("div","actions");
      const selected = m.name===inventory.selected_model;
      const choose = button(selected ? "Selected" : "Switch",()=>localAction(m.name,"switch"),"install");
      choose.disabled = busy || selected || inventory.model_locked;
      const meta = [m.kind?.toUpperCase() || inventory.backend,m.size_gb != null ? bytes(m.size_gb*1e9) : "Size unavailable"];
      if (m.running) meta.push("Running");
      if (m.source) meta.push(m.source.repo,count(m.source.params),m.source.quant);
      actions.append(choose,button("Info",()=>{
        openDetail(m.name);
        detail.append(el("p","",meta.join(" · ")));
        if (m.source) {
          detail.append(el("p","caption","Revision " + m.source.revision),el("p","caption",
            m.source.sha256 ? "SHA-256 verified on install · " + m.source.sha256 : "No checksum supplied"),link(m.source.repo));
          if (!m.removable) detail.append(el("p","","Switch away from this model and wait for the engine to be idle to delete it."));
        }
      }));
      if (m.reveal) actions.append(button("Finder",()=>localAction(m.name,"reveal")));
      if (m.removable) actions.append(button("Delete",()=>{
        openDetail("Delete model?");
        detail.append(el("p","","Permanently remove " + m.name + " from disk?"),
          button("Delete file",()=>{detail.close(); localAction(m.name,"delete");},"danger"));
      },"danger"));
      title.append(el("h4","",m.name),actions);
      row.append(title,el("p","row-meta",meta.join("  ·  ")));
      section.append(row);
    }
  }
  function transfers() {
    const section = $("#downloads");
    for (const row of section.querySelectorAll(".library-row")) {
      if (!jobs.some(job=>"job-" + job.id === row.id)) row.remove();
    }
    if (!jobs.length) {
      section.replaceChildren(el("h3","","No downloads yet"),el("p","","Install a GGUF variant from Discover to start a download."),
        button("Discover models",()=>navigate("discover")));
      return;
    }
    if (!section.querySelector(".library-row")) section.replaceChildren();
    const controls = {queued:["pause","cancel"],downloading:["pause","cancel"],paused:["resume","cancel"],
      failed:["retry","cancel"],verifying:["cancel"]};
    for (const job of jobs) {
      let row = document.getElementById("job-" + job.id);
      if (!row) {
        row = el("article","library-row");
        row.id = "job-" + job.id;
        const top = el("div","row-title");
        top.append(el("h4","",job.file),el("div","actions"));
        const progress = el("progress");
        progress.setAttribute("aria-label",job.file);
        row.append(top,progress,el("div","row-meta"));
        section.append(row);
      }
      const bar = row.querySelector("progress");
      bar.max = job.size;
      bar.value = job.done;
      const label = [stateText(job.state),bytes(job.done) + " / " + bytes(job.size),Math.floor(job.done/job.size*100) + "%"];
      if (job.speed) {
        const seconds = Math.ceil((job.size-job.done)/job.speed);
        label.push(bytes(job.speed) + "/s",seconds>=60 ? Math.ceil(seconds/60) + " min left" : seconds + " s left");
      }
      if (job.error) label.push(job.error);
      row.querySelector(".row-meta").textContent = label.join("  ·  ");
      if (row.dataset.state===job.state) continue;
      row.dataset.state = job.state;
      const actions = row.querySelector(".actions");
      actions.replaceChildren();
      for (const action of controls[job.state] || []) {
        actions.append(button(stateText(action),async ()=>{
          try { await api("downloads",{id:job.id,action}); report(""); }
          catch (err) { report(err.message); }
        }));
      }
      if (job.state==="complete") actions.append(button("Installed models",()=>navigate("installed")));
    }
  }
  panel.addEventListener("browse",()=>{
    refreshInventory();
    navigate(tab);
    stream = new EventSource("/api/downloads/events");
    stream.onmessage = event => {
      const previous = jobs;
      jobs = JSON.parse(event.data).jobs;
      if (jobs.some(j=>j.state==="complete" && !previous.some(p=>p.id===j.id && p.state==="complete"))) refreshInventory();
      const running = jobs.filter(j=>!["complete","cancelled"].includes(j.state)).length;
      $("#job-count").textContent = running || "";
      if (tab==="downloads") transfers();
      updateButtons();
    };
    stream.onerror = ()=>report("Download updates interrupted. Reconnecting…");
    stream.onopen = ()=>{ if ($("#models-status").textContent.startsWith("Download updates")) report(""); };
  });
  panel.addEventListener("close",()=>{
    stream?.close();
    if (location.hash === "#models") history.replaceState(null,"",location.pathname+location.search);
  });
  function openLibrary() {
    if (location.hash === "#models" && !panel.open) document.querySelector('[aria-controls="models-panel"]').click();
  }
  window.addEventListener("hashchange",openLibrary);
  window.addEventListener("DOMContentLoaded",openLibrary);
})();
