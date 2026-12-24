// Opt-in Chrome smoke test. Uses real CLI accounts when CLOUD_LIVE=1.
import {spawn} from "node:child_process";
import {mkdtempSync,writeFileSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {once} from "node:events";
import {setTimeout as sleep} from "node:timers/promises";

const root = mkdtempSync(join(tmpdir(),"hybrid-browser-"));
writeFileSync(join(root,"config"),"");
// Leave the installed dashboard's single telemetry socket alone.
const ui = spawn("python3", ["-B","-c",`
import contextlib, os, sys
sys.path.insert(0, "UI")
import serve
if os.getenv("CLOUD_LIVE") != "1":
    sys.path.insert(0, "tests")
    from test_cloud import Providers
    providers = Providers()
    serve.cloud_team.cloud_agents.generate = providers.generate
    if os.getenv("CLOUD_SWITCH") != "1":
        serve.cloud_team.cloud_agents.status = providers.status
serve.listen_for_events = lambda telemetry: contextlib.nullcontext()
serve.serve(0, serve.Telemetry())
`], {
  env:{...process.env, HYBRID_LLMS_CONFIG:join(root,"config")}, stdio:["ignore","pipe","inherit"]});
const browser = spawn(process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ["--headless","--no-first-run","--disable-background-networking","--user-data-dir="+root+"/chrome",
   "--remote-debugging-port=0","about:blank"]);
try {
  const url = once(ui.stdout,"data").then(([line])=>String(line).match(/http:\S+/)[0]);
  const startup = Promise.race([url, once(ui,"exit").then(() => null)]);
  let port;
  for await (const line of browser.stderr) {
    port = String(line).match(/ws:\/\/127.0.0.1:(\d+)/)?.[1];
    if (port) break;
  }
  const [tab] = await (await fetch("http://127.0.0.1:"+port+"/json")).json();
  const ws = new WebSocket(tab.webSocketDebuggerUrl);
  await once(ws,"open");
  let id=0;
  const call = (method,params={}) => new Promise(resolve => {
    const seq=++id;
    function receive(e) {
      const data=JSON.parse(e.data);
      if (data.id===seq) {
        ws.removeEventListener("message",receive);
        resolve(data.result);
      }
    }
    ws.addEventListener("message",receive);
    ws.send(JSON.stringify({id:seq,method,params}));
  });
  const dashboard = await startup;
  if (!dashboard) throw Error("Test dashboard exited before startup");
  await call("Page.navigate",{url:dashboard});
  async function evaluate(expr) {
    const expression = "window.q=s=>document.querySelector(s);"+expr;
    const response=await call("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
    if (response.exceptionDetails) throw Error(response.exceptionDetails.exception.description);
    return response.result.value;
  }
  async function until(expr,seconds=15) {
    for (let i=0;i<seconds*5;i++) {
      if (await evaluate(expr)) return;
      await sleep(200);
    }
    throw Error(expr+" "+await evaluate('document.querySelector("#settings-feedback")?.textContent+" "+document.querySelector("#chat-feedback")?.textContent+" "+document.querySelector("#team-warnings")?.textContent'));
  }
  await until('document.readyState==="complete" && !!document.querySelector("#settings-panel")');
  await call("Emulation.setDeviceMetricsOverride",{width:1440,height:1100,deviceScaleFactor:1,mobile:false});
  await evaluate('q("[aria-controls=settings-panel]").click()');
  await until('!!q("[name=team_work_mode_cloud]")');
  await until(`
    !q("[name=team_work_mode_cloud]").closest("article").querySelector("button,code") &&
    !!q("[name=team_work_mode]").closest("article").querySelector("button.copy") &&
    !q("[data-section=team]") && !q("#team-settings") &&
    q("[name=team_work_mode_cloud]").closest("article").querySelectorAll("input,select").length===1 &&
    q("[name=team_work_mode]").closest("article").offsetTop===q("[name=team_work_mode_cloud]").closest("article").offsetTop
  `);
  await evaluate('q("[name=team_work_mode_cloud]").click();q("#cancel-features").click();q("[aria-controls=settings-panel]").click()');
  await until('q("[name=team_work_mode_cloud]")?.checked===false && !q("#cancel-features").disabled');
  await evaluate('q("[name=team_work_mode_cloud]").click();q("#save-features").click()');
  await until('!q("#team-chat").hidden && q("#save-features").disabled && !q("[name=team_work_mode]").checked');
  await until('!q("#team-chat :is(form,textarea,input,select)") && q("#team-status").textContent==="Ready"');
  await evaluate('q("#settings-panel").close();q("[aria-controls=settings-panel]").click()');
  await until('q("[name=team_work_mode_cloud]")?.checked===true');
  await evaluate('q("#settings-panel").close()');
  await evaluate(`
    import("./panel.js").then(({api}) => api("team", {
      action:"start", references:"add.py\\ndef add(a,b): return a-b",
      prompt:"Fix the attached Python add function to add two numbers. Return the corrected file as a replacement and include the corrected function in the final answer."
    }))
  `);
  await until('q("#team-status").textContent==="running" && q("[data-action=approve]").hidden && !q("[data-action=stop]").hidden');
  if (process.env.CLOUD_LIVE==="1") {
    await until('["complete","failed"].includes(q("#team-status").textContent)',240);
    console.log(await evaluate('q("#team-warnings").textContent+" "+q("#progress-info").textContent'));
    await until('q("#activity div").children.length>=3 && q("#activity").textContent.includes("Syntax check passed") && q("#activity").textContent.includes("def add")');
    await call("Page.reload");
    await sleep(1000);
    await until('document.querySelector("#activity")?.textContent.includes("def add")');
  } else {
    await until('q("#team-status").textContent==="complete" && !q("#team-answer") && q("#activity div").childElementCount>0');
  }
  await evaluate('q("[aria-controls=settings-panel]").click()');
  await until('q("[name=team_work_mode_cloud]")?.checked===true && !q("#cancel-features").disabled');
  await evaluate('q("[name=team_work_mode_cloud]").click();q("#save-features").click()');
  await until('q("#team-chat").hidden && !q("#cancel-features").disabled');
  console.log("Cloud feature card and run controls passed");
  ws.close();
} finally {
  const exits = [ui, browser].map(child => {
    if (child.exitCode !== null || child.signalCode !== null) return;
    const done = once(child, "exit");
    child.kill();
    return done;
  });
  await Promise.all(exits);
  rmSync(root, {recursive:true, force:true, maxRetries:3});
}
