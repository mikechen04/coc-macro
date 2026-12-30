import {spawn, execSync} from "node:child_process"; import fs from "node:fs";
const dir = process.argv[2], data = process.cwd() + "/data-" + dir, port = dir === "old" ? 9331 : 9332, wait = ms => new Promise(r => setTimeout(r, ms));
fs.mkdirSync(data, {recursive: true});
fs.writeFileSync(data + "/settings.json", JSON.stringify({app: {adb: "", ld_dir: ""}, profiles: {}, last: [{id: "a", name: "Main", kind: "LDPlayer", serial: "emulator-5554"}]}));
const app = spawn("python", ["-c", `import webview,runpy,sys; print("pywebview port setting:", "REMOTE_DEBUGGING_PORT" in webview.settings, flush=True); webview.settings["REMOTE_DEBUGGING_PORT"]=${port}; sys.path.insert(0,"."); runpy.run_path("run.py", run_name="__main__")`], {cwd: dir, env: {...process.env, COCMACRO_DATA: data, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: "--remote-debugging-port=" + port}, stdio: "inherit"});
let page;
for (let i = 0; i < 40 && !page; i++) { await wait(1000); try { page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === "page" && t.url.includes("127.0.0.1")); } catch {} }
if (!page) { console.log(dir, "no window found"); try { execSync(`taskkill /F /T /PID ${app.pid}`); } catch {} process.exit(1); }
const ws = new WebSocket(page.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let n = 0; const open = {}; ws.onmessage = m => { m = JSON.parse(m.data); if (m.id) open[m.id](m.result); };
const send = (method, params = {}) => new Promise(r => { open[++n] = r; ws.send(JSON.stringify({id: n, method, params})); });
const run = async e => { const r = await send("Runtime.evaluate", {expression: e, awaitPromise: true, returnByValue: true}); return r.exceptionDetails ? JSON.stringify(r.exceptionDetails).slice(0, 300) : r.result.value; };
await wait(4000);
const frames = (ms, each = "") => run(`new Promise(r=>{let a=performance.now(),l=a,n=0,w=0,s=0;const m=document.querySelector("main"),sc=m.scrollHeight>m.clientHeight+5?m:document.body.scrollHeight>document.body.clientHeight?document.body:document.scrollingElement;const f=t=>{n++;w=Math.max(w,t-l);if(t-l>34)s++;l=t;${each};t-a<${ms}?requestAnimationFrame(f):r(Math.round(n/${ms}*1000)+" fps, worst "+Math.round(w)+" ms, "+s+" slow frames")};requestAnimationFrame(f)})`);
const cpu = async () => (await send("Performance.getMetrics")).metrics?.find(m => m.name === "TaskDuration")?.value;
await send("Performance.enable");
console.log(dir, "visible", await run("document.visibilityState + ' ' + innerWidth + 'x' + innerHeight + ' ' + document.title"));
await run(`document.body.className="dash running"; window.live0=live; 1`);
await run(`(()=>{const o=live; window.setInterval(()=>{if(page==="dash")document.body.classList.add("running")},50)})()`);
console.log(dir, "dashboard, running:", await frames(6000));
await run(`go("attacks")`); await wait(1000);
console.log(dir, "attacks, still:", await frames(3000));
console.log(dir, "attacks, scrolling:", await frames(5000, "sc.scrollTop=(Math.sin((t-a)/300)+1)*300"));
console.log(dir, "redraw ms", await run(`(()=>{const q=performance.now();draw();document.body.offsetHeight;return Math.round(performance.now()-q)})()`));
const shot = await send("Page.captureScreenshot"); console.log(dir, "screenshot bytes", shot?.data?.length);
execSync(`taskkill /F /T /PID ${app.pid}`); process.exit(0);
