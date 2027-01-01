"use strict";
const $ = (s, r = document) => r.querySelector(s);
const token = document.body.dataset.token;
const fmt = n => Math.round(n || 0).toLocaleString("en-US");
const short = n => n >= 1e6 ? +(n / 1e6).toFixed(2) + "M" : n >= 1e3 ? +(n / 1e3).toFixed(1) + "K" : String(n);
let state = {workers: [], taught: [], teachable: {}}, book = null, prof = null, cur = null, page = "dash";
let level = {home: null, builder: null}, editing = null, shot = null, box = null, app = null;
let tab = "loot", total = false;
const unfolded = new Set();                               // folded sections that are open, kept while the page redraws

/* Small helper to build elements. Text is always set as text, never as HTML. */
function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "on") for (const [n, f] of Object.entries(v)) e.addEventListener(n, f);
    else if (k === "class") e.className = v;
    else if (k.includes("-") || k === "role") e.setAttribute(k, v);
    else e[k] = v;
  }
  e.append(...kids.flat().filter(k => k !== null && k !== undefined && k !== false));
  return e;
}
async function api(path, body = {}) {
  const r = await fetch("/api/" + path, {method: "POST", headers: {"X-Token": token}, body: JSON.stringify(body)});
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || "Something went wrong");
  return d;
}
let toastTimer;
function toast(text) {
  $("#toast").textContent = text;
  $("#toast").classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("#toast").classList.remove("on"), 3800);
}
/* Changes the page only where something is new, so a running macro does not make it flicker. */
const put = (e, text) => { if (e.textContent !== text) e.textContent = text; };
const press = (seg, b) => { for (const x of seg.children) x.setAttribute("aria-pressed", String(x === b)); };
const act = f => async (...a) => { try { await f(...a); } catch (e) { toast(e.message); } };
const me = () => state.workers.find(w => w.id === cur);

/* ---------- controls ---------- */
const save = act(async patch => { prof = await api("profile", {id: cur, set: patch}); });
const nest = (path, v) => path.split(".").reverse().reduce((o, k) => ({[k]: o}), v);
const read = path => path.split(".").reduce((o, k) => o[k], prof);
function field(label, help, ctl, wide) {
  return el("div", {class: "field" + (wide ? " wide" : "")}, el("span", {}, label),
    el("div", {class: "ctl"}, ctl), help ? el("span", {class: "dim"}, help) : null);
}
const toggle = (path, label, help, after) => field(label, help, el("input", {type: "checkbox", class: "switch", id: "t-" + path,
  checked: read(path), "aria-label": label, on: {change: async e => {
    await save(nest(path, e.target.checked));
    if (after) { draw(); document.getElementById("t-" + path)?.focus({preventScroll: true}); }
  }}}));
const number = (path, label, step = 1, auto = false) => {     // auto: 0 means the macro notices by itself, shown as an empty box
  const shown = () => auto && !read(path) ? "" : read(path);
  return field(label, "", el("input", {type: "number", min: 0, step, value: shown(), placeholder: auto ? "Automatic" : "", "aria-label": label,
    on: {change: async e => { await save(nest(path, +e.target.value)); e.target.value = shown(); }}}));
};
function slider(path, label, min, max, step, show) {
  const out = el("b", {}, show(read(path)));
  return field(label, "", el("div", {class: "row"}, el("input", {type: "range", min, max, step, value: read(path),
    "aria-label": label, on: {input: e => out.textContent = show(+e.target.value), change: e => save(nest(path, +e.target.value))}}), out));
}
function choice(path, label, options, after) {
  const seg = el("div", {class: "seg", role: "group", "aria-label": label});
  for (const [v, name] of options) seg.append(el("button", {"aria-pressed": String(read(path) === v), on: {click: async e => {
    press(seg, e.target);
    await save(nest(path, v));
    if (after) after();
  }}}, name));
  return seg;
}
const village = after => choice("mode", "Village", [["home", "Home Village"], ["builder", "Builder Base"]], () => {
  if (me().state !== "stopped") toast("Applies the next time you press Start");
  after?.();
});
const head = (title, ...kids) => el("div", {class: "head"}, el("h2", {}, title, /^(Attacks|Settings)$/.test(title) ? whose() : null), ...kids);
function minmax(path, label, top, step) {
  const [lo0, hi0] = read(path);
  const lo = el("input", {type: "range", min: 0, max: top, step, value: lo0, "aria-label": label + " minimum"});
  const hi = el("input", {type: "range", min: 0, max: top, step, value: hi0 || top, "aria-label": label + " maximum"});
  const fill = el("div", {class: "fill"}), text = el("div", {class: "range"});
  const draw = () => {
    const a = +lo.value, b = +hi.value;
    fill.style.left = a / top * 100 + "%";
    fill.style.right = 100 - b / top * 100 + "%";
    lo.style.zIndex = a > top / 2 ? 2 : 1;
    text.replaceChildren(el("span", {}, label), el("span", {}, `${short(a)} to ${b >= top ? "no limit" : short(b)}`));
  };
  lo.oninput = () => { if (+lo.value > +hi.value) lo.value = hi.value; draw(); };
  hi.oninput = () => { if (+hi.value < +lo.value) hi.value = lo.value; draw(); };
  lo.onchange = hi.onchange = () => save(nest(path, [+lo.value, +hi.value >= top ? 0 : +hi.value]));
  draw();
  return el("div", {class: "field wide"}, el("div", {class: "ctl"}, text, el("div", {class: "two"}, el("div", {class: "bar"}), fill, lo, hi)));
}
const card = (title, ...kids) => el("div", {class: "card"}, title ? el("h2", {}, title) : null, ...kids);
const fold = (key, title, sum, ...kids) => el("details", {class: "fold", open: unfolded.has(key), on: {toggle: e => {
  if (e.target.isConnected) unfolded[e.target.open ? "add" : "delete"](key); }}},
  el("summary", {}, title, sum ? el("span", {class: "dim"}, sum) : null), el("div", {}, ...kids));

/* ---------- dashboard ---------- */
function clock(s) {
  s = Math.max(0, Math.floor(s || 0));
  return `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, "0")}m`;
}
function dash() {
  const seg = el("div", {class: "seg", role: "group", "aria-label": "Which numbers"}, [[false, "This session"], [true, "All time"]].map(([v, name]) =>
    el("button", {"aria-pressed": String(total === v), on: {click: e => {
      total = v;
      press(seg, e.target);
      live();
    }}}, name)));
  return [el("div", {class: "head"}, village(), seg), el("dl", {class: "loot", id: "loot"}), el("dl", {class: "facts", id: "facts"}),
    card("Log", el("ul", {id: "log"}))];
}
/* A question from the macro. It waits for the answer, so this shows on every page. */
async function ask(q) {
  const box = $("#ask"), sig = q ? cur + "/" + q.id : "";
  if ((box.dataset.sig || "") === sig) return;
  box.dataset.sig = sig;
  box.hidden = !q;
  prof = await api("profile", {id: cur});            // the setup can change the settings
  level.home = level.builder = null;
  await loadBook(); draw();
  if (!q) return;
  const say = answer => ({on: {click: act(async () => { await api("answer", {id: cur, question: q.id, answer}); })}});
  const open = el("button", {class: "main", on: {click: () => $('[data-page="attacks"]').click()}}, "Open Attacks");
  const pick = el("select", {"aria-label": q.text}, q.guess ? null : el("option", {value: ""}, "Pick one"), q.levels.map(n => el("option", {value: n, selected: n === q.guess}, n)),
    el("option", {value: 0}, "Another level"));
  box.replaceChildren(el("div", {class: "row", style: "justify-content:start"}, q.image ? el("img", {src: q.image, alt: "What the macro sees", width: 96}) : null, el("p", {}, q.text)),
    el("div", {class: "row gap", style: "justify-content:start"}, ...{
      yesno: () => [el("button", {class: "main", ...say(true)}, "Yes"), el("button", say(false), "No")],
      level: () => [pick, el("button", {class: "main", on: {click: act(async () => {
        if (pick.value === "") throw new Error("Pick your level first");
        await api("answer", {id: cur, question: q.id, answer: +pick.value}); })}}, "Next")],
      army: () => [el("button", {class: "main", ...say(true)}, "Attack with it"), el("button", say(false), "Pick another")],
      attacks: () => [open],
    }[q.kind]()));
}
const lookedAt = u => u.looking || !u.looked ? "Looking for a new version" : u.problem ? `Could not look for a new version. ${u.problem}`
  : u.new ? `Version ${u.new} is ready` : "This is the newest version";
/* A new version: one press installs it. */
function news(u) {
  if (u && $("#looked")) put($("#looked"), lookedAt(u));
  const box = $("#update"), sig = JSON.stringify(u || "");
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.hidden = !u?.new;
  if (box.hidden) return;
  if (u.state) return box.replaceChildren(u.state === "loading" ? `Updating to version ${u.new}${u.done ? `: ${u.done}%` : ""}` : "Starting the new version");
  box.replaceChildren(u.error || `Version ${u.new} is ready.`,
    el("button", {class: "link", on: {click: act(async () => { state = await api("update"); live(); })}}, u.error ? "Try again" : "Update"));
}
let lastLog = "", touched = 0;
for (const e of ["wheel", "pointerdown", "touchmove", "keydown"])
  addEventListener(e, ev => { if (ev.target.closest?.("#log")) touched = Date.now(); }, {passive: true});
function live() {
  const w = me();
  $("#start").disabled = !w || w.state === "running" || w.state === "stopping";
  put($("#start"), w && w.state === "paused" ? "Resume" : "Start");
  $("#pause").disabled = !w || w.state !== "running";
  $("#stop").disabled = !w || !["running", "paused"].includes(w.state);
  const why = w ? w.error || w.done : "";
  $("#error").hidden = !why;
  $("#error").className = w && w.error ? "error" : "done";
  if (w && $("#error").dataset.text !== why) {
    $("#error").dataset.text = why;
    $("#error").replaceChildren(why, /on ADB|USB debugging/.test(w.error) && w.kind === "LDPlayer"
      ? el("button", {class: "link", on: {click: () => { unfolded.add("usb"); go("emus"); $("#usb")?.scrollIntoView({block: "center"}); }}}, "Show me how") : "");
  }
  news(state.update);
  ask(w && w.question);
  const sig = JSON.stringify(state.workers.map(x => [x.id, x.name, x.state, x.online, x.running, x.id === cur]));
  if ($("#picker").dataset.sig !== sig) {
    $("#picker").dataset.sig = sig;
    $("#picker").replaceChildren(...state.workers.map(x => el("button", {role: "tab", "aria-selected": String(x.id === cur),
      on: {click: () => pickWorker(x.id)}}, el("span", {class: "dot " + x.state}), x.name)));
    if ((page === "profiles" && !naming || page === "emus") && $("#page").children.length && !$("#page").contains(document.activeElement)) draw();
  }
  put($("#now"), !w ? "No emulator yet" : w.state === "paused" ? "Paused" : w.state === "stopping" ? "Stopping" : w.action || (w.state === "running" ? "Working" : w.online ? "Ready to start"
    : w.kind === "LDPlayer" ? (w.running ? "LDPlayer is open. Press Start." : "LDPlayer is closed. Start opens it.") : "Not connected. Open the emulator first."));
  if ($("#now").title !== $("#now").textContent) $("#now").title = $("#now").textContent;
  $("#picker").hidden = state.workers.length < 2;
  if (page !== "dash" || !w || !$("#loot")) return;
  const s = total ? w.total : w.stats, seconds = total ? w.total.seconds : w.seconds, hours = Math.max(seconds / 3600, 1 / 60);
  const row = (name, v, sub, color) => el("div", color ? {style: "--c:" + color} : {}, el("dt", {}, name), el("dd", {}, v, sub ? el("small", {}, sub) : null));
  const loot = (name, k, color) => row(name, short(s[k] || 0), short(Math.round((s[k] || 0) / hours)) + " an hour", color);
  const shown = JSON.stringify([total, s, Math.floor(seconds / 60)]);
  if ($("#loot").dataset.shown === shown) return logs(w);
  $("#loot").dataset.shown = shown;
  $("#loot").replaceChildren(loot("Gold", "gold", "#e8b02e"), loot("Elixir", "elixir", "#d65fd0"), loot("Dark elixir", "dark", "#8f78c4"));
  $("#facts").replaceChildren(row("Time", clock(seconds)), row("Attacks", fmt(s.attacks)), row("Walls", fmt(s.walls)),
    ...(!total && s.heroes != null ? [row("Heroes last attack", s.heroes)] : []));
  logs(w);
}
const line = l => el("li", {class: l.level},
  el("time", {}, new Date(l.t * 1000).toLocaleTimeString([], {hour: "numeric", minute: "2-digit", second: "2-digit"})), l.text);
function logs(w) {
  const list = $("#log"), key = l => cur + l.t + l.text, last = w.log.at(-1), now = last ? key(last) : cur;
  if (now === lastLog && list.children.length) return;
  const seen = list.children.length ? w.log.findLastIndex(l => key(l) === lastLog) : -1;
  lastLog = now;
  if (seen < 0) return list.replaceChildren(...(last ? w.log.map(line).reverse() : [el("li", {class: "none dim"}, "Nothing yet.")]));
  list.prepend(...w.log.slice(seen + 1).map(line).reverse());      // only the new lines, so reading older ones is not interrupted
  while (list.children.length > w.log.length) list.lastChild.remove();
  if (Date.now() - touched > 20000) list.scrollTop = 0;    // it stays where you scrolled to for a while, then shows the newest again
}

/* ---------- attacks ---------- */
const HOW = [["line", "along the side"], ["ends", "at both ends"], ["middle", "in the middle"]];
function attacks() {
  const v = prof.mode, mine = book.presets.filter(p => p.village === v && (!p.built || prof.built || prof.preset[v] === p.id));
  const chosen = mine.find(p => p.id === prof.preset[v]) || mine.find(p => p.level === parseInt(prof.preset[v].slice(2))) || mine[0];
  level[v] ??= chosen.level;
  const levels = [...new Set(mine.map(p => p.level))], here = mine.filter(p => p.level === level[v]);
  const picker = el("div", {class: "seg", role: "group", "aria-label": "Level"}, levels.map(l => el("button", {"aria-pressed": String(l === level[v]),
    on: {click: () => { level[v] = l; editing = null; draw(); }}}, (v === "home" ? "TH" : "BH") + l)));
  const cards = built => {
    const some = here.filter(p => p.built === built).map(p => editing?.id === p.id ? editCard(editing) : showCard(p, v));
    return some.length ? el("div", {class: "armies" + (built ? " built" : "")}, prof.built && v === "home" ? el("h2", {style: "margin-bottom:12px"}, built ? "Made from your troops" : "From guides") : null, some) : null;
  };
  const setup = v === "home" ? [unlocks(here), spaces(level.home), second()] : [];
  const first = v === "home" && !prof.setup_done ? setup.shift() : null;       // asked once, before anything else
  return [head("Attacks", village(draw)), el("div", {style: "margin-bottom:18px"}, picker), first, cards(true), cards(false), ...setup].filter(Boolean);
}
/* How much room this account has. The far right means everything its Town Hall allows. */
const SPACES = [["troops", "Army camps", 20], ["spells", "Spells", 1], ["cc_troops", "Clan Castle troops", 10],
  ["cc_spells", "Clan Castle spells", 0], ["cc_sieges", "Clan Castle siege machines", 0]];
function spaces(th) {
  const top = book.limits[th], has = k => prof.space[k] < 0 ? top[k] : Math.min(top[k], prof.space[k]);
  return fold("space", "Army space", `${has("troops")} troops` + (top.spells ? `, ${has("spells")} spells` : ""),
    el("div", {class: "spaces"}, SPACES.filter(([k]) => top[k]).map(([k, label, low]) => {
      const have = has(k);
      const range = el("input", {type: "range", id: "sp-" + k, min: low, max: top[k], step: k === "cc_troops" ? 5 : 1, value: have, "aria-label": label});
      const out = el("input", {type: "number", id: "sn-" + k, min: low, max: top[k], value: have, "aria-label": label + " number"});
      const set = act(async (raw, id) => {
        const n = Math.max(low, Math.min(top[k], Math.round(raw) || low));
        await save({space: {[k]: n === top[k] ? -1 : n}});
        await loadBook(); draw();
        document.getElementById(id)?.focus({preventScroll: true});
      });
      range.oninput = () => out.value = range.value;
      range.onchange = () => set(+range.value, range.id);
      out.onchange = () => set(+out.value, out.id);
      return field(label, "", el("div", {class: "row"}, range, out, el("span", {class: "dim"}, "of " + top[k])));
    })));
}
/* What to try when the chosen army keeps doing badly. */
function second() {
  const main = book.presets.find(p => p.id === prof.preset.home), auto = book.presets.find(p => p.id === book.backup);
  if (!main) return null;
  const others = book.presets.filter(p => p.village === "home" && p.level === main.level && p.id !== main.id);
  const pick = el("select", {"aria-label": "Backup army", on: {change: act(async e => { await save({armies: {backup_preset: e.target.value}}); await loadBook(); draw(); })}},
    el("option", {value: "", selected: !prof.armies.backup_preset}, "Automatic" + (auto && !prof.armies.backup_preset ? ` (${auto.name})` : "")),
    others.map(p => el("option", {value: p.id, selected: p.id === prof.armies.backup_preset}, p.name)));
  const name = (k, label) => field(label, "", el("input", {type: "text", value: prof.armies[k], maxLength: 30, "aria-label": label, on: {change: async e => {
    await save({armies: {[k]: e.target.value.trim() || {main: "Sakura 1", backup: "Sakura 2"}[k]}}); e.target.value = prof.armies[k]; }}}));
  return fold("backup", "Backup army", auto ? auto.name : "None",
    field("Used when the main army does badly", auto ? "" : "Nothing fits. Tick more troops, or pick one yourself.", el("div", {class: "row"}, pick,
      auto ? el("button", {on: {click: act(async () => { await api("army", {id: cur, preset: auto.id}); toast(`Sent to the game. Save it there to keep it.`); })}}, "Send to game") : null)),
    name("main", "Main army's name in the game"), name("backup", "Backup army's name in the game"));
}
/* Your own picture of a unit if there is one, or else our drawing of it. */
function picture(u) {
  if (book.pictures?.[u]) return el("img", {src: "pictures/" + encodeURIComponent(book.pictures[u]), alt: "", class: "pic"});
  const e = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  e.setAttribute("viewBox", "0 0 48 48");
  e.setAttribute("class", "pic");
  e.setAttribute("aria-hidden", "true");
  e.innerHTML = Object.hasOwn(ICONS, u) ? ICONS[u] : "";
  return e;
}
/* The list of units to tick. What is not ticked gets swapped for something else in every army. */
function unlocks(here) {
  const locked = new Set(prof.locked.home), all = {...book.units.troops, ...book.units.sieges, ...book.units.spells, ...book.units.heroes};
  const inUse = new Set([...Object.keys(book.units.heroes), ...book.swaps, ...locked, ...here.flatMap(p => [...Object.keys(p.army), ...p.swapped.map(s => s[0])])]);
  const set = act(async (u, on) => {
    on ? locked.delete(u) : locked.add(u);
    await save({locked: {home: [...locked]}});
    await loadBook(); draw();
    document.getElementById("u-" + u)?.focus({preventScroll: true});
  });
  const list = el("div", {class: "ticks"}, Object.keys(all).filter(u => inUse.has(u) && (book.first[u] ?? 0) <= level.home).map(u => el("label", {},
    el("input", {type: "checkbox", id: "u-" + u, checked: !locked.has(u), on: {change: e => set(u, e.target.checked)}}),
    picture(u), el("span", {}, u))));
  const own = [el("button", {on: {click: act(async () => { const r = await api("pictures", {}); toast("Put pictures named like dragon.png or rage.png in " + r.folder); })}}, "Open pictures folder"),
    el("button", {on: {click: act(async () => { await loadBook(); draw(); })}}, "Refresh pictures")];
  const recalc = el("button", {on: {click: act(async () => {
    await save({built: true, setup_done: true});
    await loadBook(); draw();
    document.querySelector(".built")?.scrollIntoView({block: "start"});
    const n = book.presets.filter(p => p.built && p.level === level.home).length;
    toast(n ? `Made ${n === 1 ? "one army" : "one air and one ground army"} from what you have. They update when you change a tick or your space.` : "Tick at least one main troop first, like Dragon or Witch");
  })}}, "Recalculate armies");
  if (prof.setup_done) return fold("unlocks", "Unlocked troops", locked.size ? locked.size + " missing" : "All", list,
    el("div", {class: "row", style: "margin-top:14px"}, recalc, own));
  return card("Untick what you haven't unlocked", el("div", {style: "margin-top:14px"}, list),
    el("div", {class: "row", style: "margin-top:16px"}, el("button", {class: "main", on: {click: async () => {
      const now = book.presets.find(p => p.id === prof.preset.home);     // start with the best army of the level on screen
      await save({setup_done: true, ...(now?.level === level.home ? {} : {preset: {home: here[0].id}})}); draw(); $("main").scrollTop = 0;
    }}}, "Done"), recalc, own));
}
function showCard(p, v) {
  const on = prof.preset[v] === p.id, home = v === "home";
  const list = o => Object.entries(o).map(([u, n]) => `${n} ${u}`);
  const facts = home ? [`Space: ${p.housing.troops} of ${p.room.troops} troops, ${p.housing.spells} of ${p.room.spells} spells`,
    "Clan Castle: " + ([...list(p.castle), p.room.cc_sieges && "a siege machine"].filter(Boolean).join(", ") || "nothing")] : [];
  const changed = [p.swapped.length && "Swapped " + p.swapped.map(([a, b]) => b.length ? `${a} for ${b.join(" and ")}` : `out ${a}`).join(", "),
    p.resized && "Resized to fit your space", p.edited && "Edited by you"].filter(Boolean);
  const send = p.link ? el("button", {on: {click: act(async () => { await api("army", {id: cur, preset: p.id}); toast("Opened in the game"); })}}, "Send army to game") : null;
  return el("div", {class: "card army" + (on ? " on" : "")},
    el("div", {class: "row"}, el("h2", {}, p.name), on ? el("span", {class: "tag"}, "In use")
      : el("button", {on: {click: async () => { await save(nest("preset." + v, p.id)); draw(); }}, "aria-label": "Use " + p.name}, "Use")),
    home ? el("ul", {class: "units"}, Object.entries(p.army).map(([u, n]) => el("li", {}, picture(u), el("span", {}, el("b", {}, n), " " + u))),
      p.team.map(u => el("li", {}, picture(u), el("span", {}, u)))) : el("p", {class: "gap"}, p.fill),
    changed.length ? el("p", {class: "tag gap"}, changed.join(". ")) : null,
    on && send ? el("div", {class: "row gap", style: "justify-content:start"}, send) : null,
    fold(p.id, "Details", "", el("div", {class: "gap"}, facts.map(f => el("p", {}, f)), p.note ? el("p", {}, p.note) : null,
        el("p", {class: "dim", style: "overflow-wrap:anywhere"}, "Source: " + p.source)),
      el("div", {class: "row gap", style: "justify-content:start"},
        on ? null : send, el("button", {on: {click: () => { editing = structuredClone(p); draw(); }}}, "Edit"),
        p.edited ? el("button", {on: {click: act(async () => { await api("preset", {id: p.id}); await loadBook(); draw(); })}}, "Undo my edits") : null)));
}
function editCard(p) {
  const num = (o, k, lo, hi, step = 1) => el("input", {type: "number", min: lo, max: hi, step, value: o[k] ?? "", "aria-label": k,
    on: {change: e => { o[k] = e.target.value === "" ? undefined : +e.target.value; if (o === p.army) draw(); }}});
  const pick = (o, k, opts) => el("select", {"aria-label": k, on: {change: e => o[k] = e.target.value}},
    opts.map(([val, name]) => el("option", {value: val, selected: o[k] === val}, name)));
  const all = {...book.units.troops, ...book.units.sieges, ...book.units.spells};
  const used = g => Object.entries(p.army).reduce((s, [u, n]) => s + (book.units[g][u] || 0) * n, 0);
  const own = g => Object.keys(p.army).filter(u => u in book.units[g]).map(u => [u, u]);
  const kids = [el("h2", {}, "Editing " + p.name)];
  if (p.village === "home") {
    kids.push(el("ul", {class: "units"}, Object.keys(p.army).map(u => el("li", {}, u, num(p.army, u, 0, 400)))),
      el("select", {"aria-label": "Add a unit", on: {change: e => { p.army[e.target.value] = 1; draw(); }}},
        el("option", {value: ""}, "Add a unit"), Object.keys(all).filter(u => !(u in p.army)).map(u => el("option", {value: u}, u))),
      el("p", {class: "dim", style: "margin-top:8px"}, `${used("troops")} of ${p.room.troops} troop space, ${used("spells")} of ${p.room.spells} spell space`),
      field("Attack from", "", el("div", {}, pick({get s() { return String(p.sides); }, set s(x) { p.sides = +x; }}, "s", [["1", "1 side"], ["2", "2 sides"], ["3", "3 sides"], ["4", "All sides"]]))),
      field("Hero ability timer, in seconds", "Only when the health bar can't be read", num(p, "ability_after", 0, 120)),
      el("h2", {style: "margin-top:12px"}, "Attack order"));
    kids.push(el("ul", {class: "steps"}, p.steps.map((s, i) => el("li", {},
      s.do === "wait" ? ["Wait", num(s, "s", 0, 60, .5), "seconds"]
      : s.do === "heroes" ? "Heroes and siege machine"
      : s.do === "rest" ? "All troops still left"
      : s.do === "deploy" ? ["Drop", num(s, "count", 1, 400), pick(s, "unit", [...own("troops"), ...own("sieges")].some(([u]) => u === s.unit) ? [...own("troops"), ...own("sieges")] : [[s.unit, s.unit + " (not in army)"], ...own("troops"), ...own("sieges")]), pick(s, "how", HOW)]
      : ["Cast", num(s, "count", 1, 11), pick(s, "unit", own("spells").some(([u]) => u === s.unit) ? own("spells") : [[s.unit, s.unit + " (not in army)"], ...own("spells")]), "at", num(s, "depth", 0, 1.4, .05), "(0 edge, 1 middle)"],
      el("span", {class: "x"}, i ? el("button", {class: "link", "aria-label": "Move up", on: {click: () => { p.steps.splice(i - 1, 0, ...p.steps.splice(i, 1)); draw(); }}}, "Up") : null, " ",
        el("button", {class: "link", "aria-label": "Remove step", on: {click: () => { p.steps.splice(i, 1); draw(); }}}, "Remove"))))),
      el("p", {class: "dim"}, "An empty number drops all of that troop."),
      el("div", {class: "row", style: "margin:10px 0"}, [["Troop", {do: "deploy", unit: own("troops")[0]?.[0], how: "line"}],
        ["Spell", {do: "spell", unit: own("spells")[0]?.[0], count: 1, depth: .5, spread: .5}], ["Wait", {do: "wait", s: 3}],
        ["Heroes", {do: "heroes"}]].map(([n, s]) => el("button", {on: {click: () => { p.steps.push({...s}); draw(); }}}, "Add " + n.toLowerCase()))));
  } else {
    kids.push(field("First ability after, in seconds", "", num(p, "ability_after", 0, 120)),
      field("Repeat every, in seconds", "", num(p, "ability_every", 3, 60)));
  }
  kids.push(el("div", {class: "row", style: "margin-top:12px"}, el("button", {class: "main", on: {click: act(async () => {
    const {army, sides, ability_after, ability_every, steps} = p;
    await api("preset", {id: p.id, edit: p.village === "home" ? {army, sides, ability_after, steps} : {ability_after, ability_every}});
    editing = null; await loadBook(); draw(); toast("Saved");
  })}}, "Save"), el("button", {on: {click: () => { editing = null; draw(); }}}, "Cancel")));
  return card("", ...kids);
}

/* ---------- settings ---------- */
const TABS = {loot: "Loot", attack: "Attacks", walls: "Walls", stop: "Session", app: "App"};
function settings() {
  const v = prof.mode, home = v === "home", names = Object.keys(TABS).filter(k => home || k !== "loot");
  if (!names.includes(tab)) tab = "attack";
  const pages = {
    loot: () => [minmax("loot.gold", "Gold", 5e6, 5e4), minmax("loot.elixir", "Elixir", 5e6, 5e4), minmax("loot.dark", "Dark elixir", 5e4, 500),
      field("How many must match", "", choice("loot.match", "How many must match", [["all", "All 3"], ["few", "Any 2"], ["one", "Any 1"]])),
      slider("loot.relax_after", "Lower by 10% after", 0, 100, 5, n => n ? n + " skips" : "never")],
    attack: () => [toggle("attack." + v, "Attack bases", "", true),
      ...(home && prof.attack.home ? [
        toggle("simple", "Weaker attacks", "One plain line, leaves about 30% of the loot"),
        toggle("drop_siege", "Drop siege machine and clan castle", "Turn off to save clan castle troops"),
        slider("hero_low", "Use hero ability at", 10, 80, 5, n => n + "% health"),
        toggle("safety.break_shield", "Attack with a shield on"),
        toggle("request_troops", "Ask the clan for troops", "Only when it's free"),
        toggle("loot.leave_early", "Leave when the loot is gone", "", true),
        ...(prof.loot.leave_early ? [slider("loot.end_percent", "Leave when loot is below", 1, 30, 1, n => n + "%"),
          slider("loot.stall_seconds", "Leave if no new loot for", 0, 120, 5, n => n ? n + " s" : "never"),
          toggle("loot.need_star", "Get one star first")] : []),
        slider("safety.bad_share", "A bad attack takes less than", 5, 60, 5, n => n + "%"),
        slider("safety.max_bad", "Switch army after more than", 0, 20, 1, n => n ? n + " bad" : "never")] : []),
      ...(prof.attack[v] ? [toggle("attack_full", "Attack with full storages", "For testing"), slider("drop_ms", "Wait after each tap in an attack", 500, 2000, 100, n => n / 1000 + " s")] : [])],
    walls: () => [toggle("walls." + v, "Upgrade walls", "", true),
      ...(prof.walls[v] ? [home && field("Pay with", "", choice("walls.pay", "Pay with", [["gold", "Gold"], ["elixir", "Elixir"], ["both", "Both"]])),
        slider("walls.start_at", "Start when storage is", 5, 100, 5, n => n + "% full"),
        slider("walls.keep_gold", "Always keep gold", 0, 2e7, 25e4, short),
        slider("walls.keep_elixir", "Always keep elixir", 0, 2e7, 25e4, short),
        number("walls.min_spend_" + v, "Start at this amount if the bar can't be read", 50000)] : [])],
    stop: () => [slider("stop_after", "Stop after", 30, 480, 30, n => n / 60 + " h"),
      slider("collect_hours", "Collect every", 1, 12, 1, n => `${n} to ${n + 2} h`),
      slider("safety.other_device_wait", "Wait when I play on my phone", 1, 60, 1, n => n + " min"),
      slider("safety.max_failures", "Stop after failed restarts", 1, 10, 1, String),
      number(`full.${v}.gold`, "Gold is full at", 100000, true), number(`full.${v}.elixir`, "Elixir is full at", 100000, true),
      home ? number("full.home.dark", "Dark elixir is full at", 10000, true) : null],
    app: hotkeys};
  const tabs = el("div", {class: "seg", role: "group", "aria-label": "Settings"}, names.map(k => el("button", {"aria-pressed": String(k === tab),
    on: {click: () => { tab = k; draw(); }}}, TABS[k])));
  return [head("Settings", tab === "app" ? null : village(draw)), el("div", {style: "margin-bottom:18px"}, tabs), card("", ...pages[tab]())];
}

/* Hotkeys and the tray belong to the whole program, not to one emulator. */
function hotkeys() {
  const names = {start: "Start or resume", pause: "Pause or resume", stop: "Stop right away"};
  const busy = state.hotkeys_busy || [];
  return [...Object.entries(names).map(([k, label]) => field(label, busy.includes(app.hotkeys[k]) ? "Another program uses this key" : "",
      el("input", {type: "text", class: "hotkey", readOnly: true, value: app.hotkeys[k] || "none", "aria-label": label + " hotkey", on: {
        focus: e => e.target.value = "Press a key", blur: e => e.target.value = app.hotkeys[k] || "none",
        keydown: async e => {
          if (["Control", "Alt", "Shift", "Tab", "Meta"].includes(e.key)) return;
          e.preventDefault();
          const key = e.code.replace(/^(Key|Digit)/, "");
          const combo = ["Escape", "Backspace", "Delete"].includes(e.key) ? "" : [e.ctrlKey && "Ctrl", e.altKey && "Alt", e.shiftKey && "Shift", key].filter(Boolean).join("+");
          if (e.key !== "Escape") await act(async () => { app = await api("app", {set: {hotkeys: {[k]: combo}}}); state = await api("state"); })();
          draw();
        }}}))),
    field("Keep running when closed", "Right-click the icon next to the clock to quit", el("input", {type: "checkbox", class: "switch", checked: app.tray,
      "aria-label": "Keep running when closed", on: {change: act(async e => { app = await api("app", {set: {tray: e.target.checked}}); })}})),
    ...(state.update?.build ? [field("Version", el("span", {id: "looked"}, lookedAt(state.update)), el("div", {class: "row"}, el("b", {}, state.update.build),
      el("button", {on: {click: act(async () => { state = await api("look"); live(); })}}, "Look for updates")))] : [])];
}

/* ---------- profiles: one per game account, with its own settings and armies ---------- */
let using;                                                 // the profile whose settings are on the screen
let naming = null;                                        // the row with a text box: {do, id}, or a delete to confirm
const profileOf = w => state.profiles?.find(p => p.id === w?.profile);
const whose = () => profileOf(me()) ? el("span", {class: "dim"}, profileOf(me()).name) : null;
function profiles() {
  const mine = me().profile, stopped = me().state === "stopped";
  const change = act(async (what, profile, name, levels) => {
    state = await api("profiles", {id: cur, do: what, profile, name, levels});
    naming = null;
    await pickWorker(cur);                                // another profile means other settings and armies
  });
  const ask = (what, id) => { naming = {do: what, id}; draw(); $("#pname")?.focus(); $("#pname")?.select(); };
  const cancel = () => el("button", {on: {click: () => { naming = null; draw(); }}}, "Cancel");
  const box = (what, id, value) => {
    const go = () => {
      const name = input.value.trim();
      if (state.profiles.some(p => p.name === name && !(what === "rename" && p.id === id))) toast("Another profile has that name");
      else if (name) change(what, id, name, what === "new" ? {home: +th.value, builder: +bh.value} : undefined);
    };
    const levels = v => [...new Set(book.presets.filter(p => p.village === v).map(p => p.level))].sort((a, b) => b - a);
    const pick = (v, label, short) => el("select", {"aria-label": label}, levels(v).map(l => el("option", {value: l}, short + l)));
    const th = pick("home", "Town Hall", "TH"), bh = pick("builder", "Builder Hall", "BH");
    const input = el("input", {type: "text", id: "pname", value, maxLength: 30, placeholder: "Name", "aria-label": "Profile name",
      on: {keydown: e => { if (e.key === "Enter") go(); if (e.key === "Escape") { naming = null; draw(); } }}});
    return el("div", {class: "row naming"}, input, what === "new" ? [th, bh] : null, el("button", {class: "main", on: {click: go}}, "Save"), cancel());
  };
  const row = p => {
    if (naming?.id === p.id && naming.do !== "delete") return el("div", {class: "field wide"}, el("div", {class: "ctl"}, box(naming.do, p.id, naming.do === "copy" ? (p.name + " copy").slice(0, 30) : p.name)));
    const others = state.workers.filter(w => w.profile === p.id && w.id !== cur).map(w => w.name);
    const about = [p.th && "TH" + p.th, p.bh && "BH" + p.bh, p.tag, others.length && (p.id === mine ? "Also used by " : "Used by ") + others.join(", ")].filter(Boolean).join(", ");
    const used = p.id === mine || others.length;
    return field(p.name, about, naming?.id === p.id
      ? el("div", {class: "row"}, el("button", {class: "main", on: {click: () => change("delete", p.id)}}, "Delete for good"), cancel())
      : el("div", {class: "row"}, p.id === mine ? el("span", {class: "tag"}, "In use") : el("button", {disabled: !stopped, title: stopped ? "" : "Press Stop first", "aria-label": "Use " + p.name, on: {click: () => change("pick", p.id)}}, "Use"),
        el("button", {class: "link", "aria-label": "Rename " + p.name, on: {click: () => ask("rename", p.id)}}, "Rename"),
        el("button", {class: "link", "aria-label": "Copy " + p.name, on: {click: () => ask("copy", p.id)}}, "Copy"),
        used ? null : el("button", {class: "link", "aria-label": "Delete " + p.name, on: {click: () => ask("delete", p.id)}}, "Delete")));
  };
  return [head("Profiles", el("button", {class: "main", disabled: !stopped, title: stopped ? "" : "Press Stop first", on: {click: () => ask("new", "")}}, "New account")),
    naming?.do === "new" ? card("", box("new", "", "New account")) : null, card("", (state.profiles || []).map(row))].filter(Boolean);
}

/* ---------- emulators ---------- */
async function rescan(probe) {
  state = await api("scan", {probe});
  if (!me()) await pickWorker(state.workers[0]?.id);
  draw();
}
const USB = ["In LDPlayer, open the Settings app. It can be inside System Apps.", "Open About phone or About tablet, and click Build number 7 times.",
  "Go back, then open System, then Developer options.", "Turn on USB debugging and press OK.", "Press Start here. If LDPlayer asks to allow USB debugging, tick Always allow."];
function emus() {
  const refresh = probe => act(async () => {
    toast("Looking for emulators");
    await rescan(probe);
    toast(state.workers.length ? `Found ${state.workers.length}` : "None found");
  });
  const kids = [head("Emulators", el("div", {class: "row"}, el("button", {class: "main", on: {click: refresh(false)}}, "Refresh"),
      el("button", {on: {click: refresh(true)}}, "Look for other brands"))),
    card("", state.workers.length ? state.workers.map(w => field(w.name, `${w.kind}, ${w.serial}${w.size ? `, ${w.size[0]} x ${w.size[1]}` : ""}`,
      el("span", {class: w.online || w.state !== "stopped" ? "tag" : "dim"}, w.state !== "stopped" ? "In use" : w.online ? "Connected" : w.kind === "LDPlayer" && !w.running ? "Closed" : "Not connected")))
      : app?.found_ld ? el("p", {}, "LDPlayer is installed but has no copies yet. Open it once, and it shows up here.")
      : [el("p", {}, "Install LDPlayer and open it once. It shows up here by itself."),
        el("p", {class: "dim gap"}, "Already installed? Paste its folder below. Another emulator? Open it, turn on ADB in its settings, then look for other brands.")])];
  if (!state.workers.length && !app?.found_ld) unfolded.add("ld");
  if (me()) {
    const w = me(), [a, b, c] = w.size || [1600, 900, 240];
    const inp = (id, v, l) => el("input", {type: "number", id, value: v, "aria-label": l, style: "width:100px"});
    kids.push(fold("size", "Screen size", w.size ? `${a} x ${b}` : "Its own", el("div", {class: "row"}, inp("rw", a, "Width"), "x", inp("rh", b, "Height"), "DPI", inp("rd", c, "DPI"),
      el("button", {on: {click: act(async () => { const r = await api("resolution", {id: cur, w: $("#rw").value, h: $("#rh").value, dpi: $("#rd").value}); toast(r.message); })}}, "Apply and restart"))));
  }
  const found = el("span", {class: "dim"}), where = el("p", {class: "dim", style: "overflow-wrap:anywhere;margin-bottom:10px"});
  const ld = el("input", {type: "text", id: "ld", placeholder: "C:\\LDPlayer\\LDPlayer14", "aria-label": "LDPlayer folder"});
  const paths = fold("ld", "LDPlayer folder", "", where, el("div", {class: "row", style: "flex-wrap:nowrap"}, ld,
    el("button", {on: {click: act(async () => { 
      app = await api("app", {set: {ld_dir: ld.value}});
      await rescan();
      toast(!ld.value.trim() || app.found_ld ? "Saved" : "ldconsole.exe is not in that folder");
    })}}, "Save")));
  paths.firstChild.append(found);
  api("app").then(a => {
    ld.value = a.ld_dir;
    found.textContent = a.found_adb ? "Found" : "Not found";
    where.textContent = a.found_adb || "Paste the folder that has ldconsole.exe in it.";
  }).catch(e => toast(e.message));
  const usb = fold("usb", "LDPlayer won't connect", "", el("ol", {}, USB.map(t => el("li", {}, t))),
    el("p", {class: "dim gap"}, "LDPlayer 14 can forget this when it restarts."));
  usb.id = "usb";
  if (state.workers.some(w => w.kind === "LDPlayer")) kids.push(usb);
  kids.push(paths, fold("accounts", "Add another account", "", el("p", {}, "Add a copy in LDMultiPlayer, install the game there and sign in. Then press Refresh.")));
  return kids;
}

/* ---------- teach ---------- */
function teach() {
  const view = el("div", {class: "view"}, shot ? el("img", {src: shot.image, alt: "Emulator screen", draggable: false}) : el("p", {class: "dim"}, "No screenshot yet"));
  const pc = v => v + "%";
  if (shot) {
    for (const t of shot.texts || []) view.append(el("i", {title: t.t, style: `left:${pc(t.x / shot.w * 100)};top:${pc(t.y / shot.h * 100)};width:${pc(t.w / shot.w * 100)};height:${pc(t.h / shot.h * 100)}`}));
    for (const m of shot.marks || []) view.append(el("i", {class: "mark", style: `left:${pc(m.x / shot.w * 100)};top:${pc(m.y / shot.h * 100)}`}));
    const sel = el("i", {class: "sel", hidden: true});
    view.append(sel);
    let from = null;
    const at = e => { const r = view.getBoundingClientRect(); return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))]; };
    view.onpointerdown = e => { from = at(e); view.setPointerCapture(e.pointerId); };
    view.onpointermove = e => {
      if (!from) return;
      const [x, y] = at(e), a = [Math.min(x, from[0]), Math.min(y, from[1]), Math.max(x, from[0]), Math.max(y, from[1])];
      sel.hidden = false;
      Object.assign(sel.style, {left: pc(a[0] * 100), top: pc(a[1] * 100), width: pc((a[2] - a[0]) * 100), height: pc((a[3] - a[1]) * 100)});
      box = [a[0] * shot.w, a[1] * shot.h, a[2] * shot.w, a[3] * shot.h];
    };
    view.onpointerup = () => from = null;
  }
  const grab = path => act(async () => { toast("Reading the screen"); box = null; shot = await api(path, {id: cur}); draw(); });
  return [head("Teach"), card("", el("p", {}, "The macro knows these already. If it misses one, take a screenshot, drag a box around it, then save it."),
    el("div", {class: "row", style: "margin:14px 0"}, el("button", {class: "main", on: {click: grab("shot")}}, "Take screenshot"),
      el("button", {on: {click: grab("inspect")}}, "Show what the macro sees"),
      el("button", {on: {click: act(async () => { const r = await api("zoom", {id: cur}); toast(r.ok ? "Zoom gesture sent" : "This emulator blocks the zoom gesture. Zoom out by hand once."); })}}, "Test zoom out")),
    shot?.state ? el("p", {style: "margin-bottom:10px"}, "Screen: ", el("b", {class: "tag"}, shot.state.replace("_", " ") + (shot.village ? ` (${shot.village})` : ""))) : null,
    view), card("", Object.entries(state.teachable).map(([k, d]) => field(d, "",
      el("div", {class: "row"}, state.taught.includes(k) ? el("span", {class: "tag"}, "Yours") : el("span", {class: "tag"}, "Built in"), el("button", {"aria-label": "Save box as: " + d, on: {click: act(async () => { if (!box) throw new Error("Drag a box on the screenshot first"); await api("teach", {id: cur, name: k, box}); state = await api("state"); draw(); toast("Saved"); })}}, "Save box")))))];
}

/* ---------- shell ---------- */
const PAGES = {dash, attacks, settings, profiles, emus, teach};
function draw() {
  for (const b of document.querySelectorAll("nav button")) b.toggleAttribute("aria-current", b.dataset.page === page);
  const need = page !== "emus" && (!me() || !prof);
  const same = e => e.tagName + (e.id || e.getAttribute("aria-label") || e.textContent), at = $("#page").contains(document.activeElement) && same(document.activeElement);
  $("#page").replaceChildren(...(need ? [card("Connect your emulator first", el("button", {class: "main gap", on: {click: () => go("emus")}}, "Go to Emulators"))] : PAGES[page]()));
  if (at) [...$("#page").querySelectorAll("button,input,select,summary")].find(e => same(e) === at)?.focus({preventScroll: true});   // for the keyboard
  live();
}
function go(p) { page = p; editing = naming = null; draw(); $("main").scrollTop = 0; }
async function loadBook() { book = await api("presets", {id: cur}); }
async function pickWorker(id) {
  cur = id || null; prof = null; editing = null; shot = box = null; level = {home: null, builder: null}; using = me()?.profile;
  if (cur) prof = await api("profile", {id: cur});
  await loadBook();
  draw();
}
for (const b of document.querySelectorAll("nav button")) b.onclick = () => go(b.dataset.page);
/* Dark unless you pick light. Kept with the program's own settings. */
function paint() {
  const dark = document.documentElement.dataset.theme !== "light";
  $("#theme").textContent = dark ? "Light mode" : "Dark mode";
}
$("#theme").onclick = act(async () => {
  const theme = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = theme;
  paint();
  app = await api("app", {set: {theme}});
});
paint();
for (const k of ["start", "pause", "stop"]) $("#" + k).onclick = act(async () => { await api(k, {id: cur}); await poll(); });
let polls = 0, lost = 0;
async function poll() {
  state = await api("state");
  const w = me(), waiting = !w || w.kind === "LDPlayer" && w.state === "stopped" && !w.online;
  if (waiting && ++polls % 7 === 0 && !document.hidden) state = await api("scan", {keep: true});      // LDPlayer was just installed or opened
  if (!me() && state.workers.length) await pickWorker(state.workers[0].id);
  else if (me() && me().profile !== using) await pickWorker(cur);                 // the macro recognized another account
  else live();
}
(async () => {
  await loadBook();
  app = await api("app");
  await act(poll)();
  draw();
  const again = () => setTimeout(async () => {
    try { await poll(); lost = 0; } catch (e) {
      if (++lost > 1) { $("#error").hidden = false; $("#error").className = "error"; $("#error").dataset.text = ""; $("#error").textContent = state?.update?.state ? "Starting the new version" : "Sakura Macro was closed. Open it again."; }
    }
    again();
  }, 1200);
  again();
})();
