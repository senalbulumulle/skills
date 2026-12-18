const paths = {
  settings: "M10 2h4l.8 3 2 .9 2.8-1.1 2 3.5-2.2 2.1v3.2l2.2 2.1-2 3.5-2.8-1.1-2 .9-.8 3h-4l-.8-3-2-.9-2.8 1.1-2-3.5 2.2-2.1v-3.2L2.4 8.3l2-3.5 2.8 1.1 2-.9ZM16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  folder: "M2 20V4h8l2 3h10v13ZM2 10h20",
  monitor: "M2 3h20v14H2ZM12 17v4m-5 0h10",
  cloud: "M6 19a5 5 0 0 1-1-10 7 7 0 0 1 13.6 1A4.5 4.5 0 0 1 18 19Z",
  route: "M15 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0M8 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0M22 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0M12 8v3m-7 4v-4h14v4",
  server: "M2 3h20v7H2ZM2 14h20v7H2ZM6 6.5h1M6 17.5h1",
  puzzle: "M3 4h6a3 3 0 1 1 6 0h5v6a3 3 0 1 1 0 6v5h-6a3 3 0 1 0-6 0H3v-6a3 3 0 1 0 0-6Z",
  reset: "M3 4v6h6M3 10a9 9 0 1 1 1 7",
  copy: "M9 9h12v12H9ZM15 5V3H3v12h2",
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
function addIcons(panel) {
  panel.querySelectorAll("[data-icon]").forEach(el => el.prepend(icon(el.dataset.icon)));
}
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
const bytes = n => n >= 1e9 ? +(n/1e9).toFixed(2) + " GB" : +(n/1e6).toFixed(1) + " MB";
const ram = n => n ? +(n/2**30).toFixed(1) + " GiB" : "Unknown";
async function api(path, body, signal) {
  const response = await fetch("/api/" + path, body ? {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body), signal
  } : {signal});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed. Try again.");
  return data;
}
function drawHardware(node, hw) {
  const title = el("div","machine-title",hw.chip);
  title.prepend(icon("chip"));
  const specs = el("div","specs");
  for (const [name,value] of [[hw.mac ? "Unified memory" : "Memory",ram(hw.total)],["Available",ram(hw.available)],["Disk free",bytes(hw.free)]]) {
    const item = el("div","",name);
    item.append(el("strong","",value));
    specs.append(item);
  }
  node.replaceChildren(title,specs);
}

export { icon, addIcons, emblem, el, button, bytes, ram, api, drawHardware };
