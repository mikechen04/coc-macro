"use strict";
const $ = (s, r = document) => r.querySelector(s);
const token = document.body.dataset.token;
const fmt = n => Math.round(n || 0).toLocaleString("en-US");
const short = n => n >= 1e6 ? +(n / 1e6).toFixed(2) + "M" : n >= 1e3 ? +(n / 1e3).toFixed(1) + "K" : String(n);
let state = {workers: [], taught: [], teachable: {}}, book = null, prof = null, cur = null, page = "dash";
let level = {home: null, builder: null}, editing = null, shot = null, box = null, app = null;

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
const toggle = (path, label, help) => field(label, help, el("input", {type: "checkbox", class: "switch",
  checked: read(path), "aria-label": label, on: {change: e => save(nest(path, e.target.checked))}}));
const number = (path, label, help, step = 1) => field(label, help, el("input", {type: "number", min: 0, step,
  value: read(path), "aria-label": label, on: {change: async e => { await save(nest(path, +e.target.value)); e.target.value = read(path); }}}));
function slider(path, label, help, min, max, step, show) {
  const out = el("b", {}, show(read(path)));
  return field(label, help, el("div", {class: "row"}, el("input", {type: "range", min, max, step, value: read(path),
    "aria-label": label, on: {input: e => out.textContent = show(+e.target.value), change: e => save(nest(path, +e.target.value))}}), out));
}
function choice(path, label, help, options, after) {
  const seg = el("div", {class: "seg", role: "group", "aria-label": label});
  for (const [v, name] of options) seg.append(el("button", {"aria-pressed": String(read(path) === v), on: {click: async e => {
    await save(nest(path, v));
    for (const b of seg.children) b.setAttribute("aria-pressed", String(b === e.target));
    if (after) after();
  }}}, name));
  return field(label, help, seg);
}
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

/* ---------- dashboard ---------- */
function clock(s) {
  s = Math.max(0, Math.floor(s || 0));
  return `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, "0")}m`;
}
function dash() {
  const mode = el("div", {class: "card"}, choice("mode", "Village", "One village per session. The macro never switches between them.",
    [["home", "Home Village"], ["builder", "Builder Base"]], () => { if (me().state !== "stopped") toast("Applies the next time you press Start"); }));
  return [mode, card("", el("p", {class: "dim", id: "sub"}), el("p", {class: "now", id: "now"})),
    card("This session", el("dl", {class: "stats", id: "stats"})),
    card("Log", el("ul", {id: "log"}))];
}
let lastLog = "";
function live() {
  const w = me();
  $("#start").disabled = !w || w.state === "running" || w.state === "stopping";
  $("#start").textContent = w && w.state === "paused" ? "Resume" : "Start";
  $("#pause").disabled = !w || w.state !== "running";
  $("#stop").disabled = !w || !["running", "paused"].includes(w.state);
  $("#error").hidden = !w || !w.error;
  $("#error").textContent = w ? w.error : "";
  const sig = JSON.stringify(state.workers.map(x => [x.id, x.name, x.state, x.id === cur]));
  if ($("#picker").dataset.sig !== sig) {
    $("#picker").dataset.sig = sig;
    $("#picker").replaceChildren(...state.workers.map(x => el("button", {role: "tab", "aria-selected": String(x.id === cur),
      on: {click: () => pickWorker(x.id)}}, el("span", {class: "dot " + x.state}), x.name)));
  }
  if (page !== "dash" || !w || !$("#now")) return;
  $("#sub").textContent = {running: "Running", paused: "Paused", stopping: "Stopping", stopped: "Not running"}[w.state];
  $("#now").textContent = w.action || (w.online ? "Ready. Press Start." : w.kind === "LDPlayer" ? "LDPlayer is closed or not connected yet. Press Start and the macro opens it." : "This emulator is not connected yet. Open it, then press Refresh on the Emulators page.");
  const s = w.stats, t = w.total, hours = Math.max(w.seconds / 3600, 1 / 60);
  const row = (name, v, sub, hot) => el("div", {class: hot ? "hot" : ""}, el("dt", {}, name), el("dd", {}, v, el("small", {}, sub)));
  $("#stats").replaceChildren(
    row("Running for", clock(w.seconds), clock(t.seconds) + " in total"),
    row("Gold", short(s.gold || 0), `${short(Math.round((s.gold || 0) / hours))} an hour, ${short(t.gold || 0)} in total`, true),
    row("Elixir", short(s.elixir || 0), `${short(Math.round((s.elixir || 0) / hours))} an hour, ${short(t.elixir || 0)} in total`, true),
    row("Dark elixir", short(s.dark || 0), short(t.dark || 0) + " in total", true),
    row("Attacks", fmt(s.attacks), fmt(t.attacks) + " in total" + (s.heroes != null ? `, ${s.heroes} hero${s.heroes === 1 ? "" : "es"} last time` : "")),
    row("Walls upgraded", fmt(s.walls), fmt(t.walls) + " in total"));
  const key = cur + w.log.length + (w.log.at(-1)?.t || "");
  if (key !== lastLog || !$("#log").children.length) {
    lastLog = key;
    $("#log").replaceChildren(...w.log.slice().reverse().map(l => el("li", {class: l.level},
      el("time", {}, new Date(l.t * 1000).toLocaleTimeString([], {hour: "numeric", minute: "2-digit"})), l.text)));
    if (!w.log.length) $("#log").append(el("li", {class: "dim"}, "", "Nothing yet."));
  }
}

/* ---------- attacks ---------- */
const HOW = [["line", "along the side"], ["ends", "at both ends"], ["middle", "in the middle"]];
function attacks() {
  const v = prof.mode, mine = book.presets.filter(p => p.village === v && (!p.built || prof.built || prof.preset[v] === p.id));
  const chosen = mine.find(p => p.id === prof.preset[v]) || mine.find(p => p.level === parseInt(prof.preset[v].slice(2))) || mine[0];
  level[v] ??= chosen.level;
  const levels = [...new Set(mine.map(p => p.level))];
  return [
    el("div", {class: "levels", role: "group", "aria-label": "Level"}, levels.map(l => el("button", {"aria-pressed": String(l === level[v]),
      on: {click: () => { level[v] = l; editing = null; draw(); }}}, (v === "home" ? "TH" : "BH") + l))),
    v === "home" ? spaces(level.home) : null,
    v === "home" ? unlocks(mine.filter(p => p.level === level[v])) : null,
    v === "home" ? second() : null,
    ...[false, true].map(built => {
      const cards = mine.filter(p => p.level === level[v] && p.built === built).map(p => editing?.id === p.id ? editCard(editing) : showCard(p, v));
      return cards.length ? el("div", {class: built ? "built" : ""}, prof.built && v === "home" ? el("h2", {style: "margin:8px 0 12px"}, built ? "Calculated from what you have" : "From guides") : null,
        el("div", {class: "cols", style: "margin-bottom:16px"}, cards)) : null;
    })].filter(Boolean);
}
/* How much room this account has. The far right means everything its Town Hall allows. */
const SPACES = [["troops", "Army camps", "Your troops", 100], ["spells", "Spells", "Your own spells", 1], ["cc_troops", "Clan Castle troops", "Troops your clan gives you", 10],
  ["cc_spells", "Clan Castle spells", "Spells your clan gives you", 0], ["cc_sieges", "Clan Castle siege machines", "Only one can be used per attack", 0]];
function spaces(th) {
  const top = book.limits[th];
  return card("Your army space", el("p", {class: "dim"}, `Set these to what your account has. They start at the most TH${th} allows, and every army below resizes to fit.`),
    el("div", {class: "spaces"}, SPACES.map(([k, label, help, low]) => {
      const have = prof.space[k] < 0 ? top[k] : Math.min(top[k], prof.space[k]);
      const range = el("input", {type: "range", id: "sp-" + k, min: low, max: top[k], step: k === "cc_troops" ? 5 : 1, value: have, "aria-label": label});
      const out = el("input", {type: "number", id: "sn-" + k, min: low, max: top[k], value: have, "aria-label": label + " number"});
      const set = act(async (raw, id) => {
        const n = Math.max(low, Math.min(top[k], Math.round(raw) || low));
        await save({space: {[k]: n === top[k] ? -1 : n}});
        await loadBook(); draw();
        document.getElementById(id)?.focus();
      });
      range.oninput = () => out.value = range.value;
      range.onchange = () => set(+range.value, range.id);
      out.onchange = () => set(+out.value, out.id);
      return field(label, help, el("div", {class: "row"}, range, out, el("span", {class: "dim"}, "of " + top[k])));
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
    await save({armies: {[k]: e.target.value.trim() || {main: "Main", backup: "Backup"}[k]}}); e.target.value = prof.armies[k]; }}}));
  return card("Backup army", el("p", {class: "dim"}, `The macro switches to this army when your main one takes too little loot more than ${prof.safety.max_bad} times in a row. If this one does badly too, it stops and tells you.`),
    field("Army", auto ? "" : "Nothing fits. Tick more troops, or pick one yourself.", el("div", {class: "row"}, pick,
      auto ? el("button", {on: {click: act(async () => { await api("army", {id: cur, preset: auto.id}); toast(`Sent to the game. Save it there as ${prof.armies.backup}.`); })}}, "Send to game") : null)),
    el("p", {class: "dim"}, "Save both armies in the game under these names, so the macro can find them:"),
    name("main", "Main army's name"), name("backup", "Backup army's name"));
}
/* The list of units to tick. What is not ticked gets swapped for something else in every army. */
function unlocks(shown) {
  const locked = new Set(prof.locked.home), all = {...book.units.troops, ...book.units.sieges, ...book.units.spells};
  const inUse = new Set([...book.swaps, ...locked, ...shown.flatMap(p => [...Object.keys(p.army), ...p.swapped.map(s => s[0])])]);
  const set = act(async (u, on) => {
    on ? locked.delete(u) : locked.add(u);
    await save({locked: {home: [...locked]}});
    await loadBook(); draw();
    document.getElementById("u-" + u)?.focus();
  });
  const list = el("div", {class: "ticks"}, Object.keys(all).filter(u => inUse.has(u)).map(u => el("label", {},
    el("input", {type: "checkbox", id: "u-" + u, checked: !locked.has(u), on: {change: e => set(u, e.target.checked)}}),
    book.pictures?.[u] ? el("img", {src: "pictures/" + encodeURIComponent(book.pictures[u]), alt: "", loading: "lazy"}) : null, el("span", {}, u))));
  const own = el("div", {class: "row", style: "margin-top:12px"},
    el("button", {on: {click: act(async () => { const r = await api("pictures", {}); toast("Put pictures named like dragon.png or rage.png in " + r.folder); })}}, "Open pictures folder"),
    el("button", {on: {click: act(async () => { await loadBook(); draw(); })}}, "Refresh pictures"));
  const recalc = el("button", {class: prof.setup_done ? "main" : "", on: {click: act(async () => {
    await save({built: true, setup_done: true});
    await loadBook(); draw();
    document.querySelector(".built")?.scrollIntoView({block: "start"});
    const n = book.presets.filter(p => p.built && p.level === level.home).length;
    toast(n ? `Made ${n === 1 ? "one army" : "one air and one ground army"} from what you have. They update when you change a tick or your space.` : "Tick at least one main troop first, like Dragon or Witch");
  })}}, "Recalculate armies");
  if (prof.setup_done) return card("", el("div", {class: "row", style: "justify-content:space-between"},
    el("details", {open: unlocks.open, style: "flex:1 1 300px", on: {toggle: e => unlocks.open = e.target.open}},
      el("summary", {}, `What you have unlocked${locked.size ? ` (${locked.size} missing)` : ""}`), list, own), recalc));
  return card("What have you unlocked?", el("p", {class: "dim"}, "Untick anything you do not have yet. The armies swap those for something you do have."),
    list, own, el("div", {class: "row", style: "margin-top:14px"}, el("button", {class: "main", on: {click: async () => {
      const now = book.presets.find(p => p.id === prof.preset.home);     // start with the best army of the level on screen
      await save({setup_done: true, ...(now?.level === level.home ? {} : {preset: {home: shown[0].id}})}); draw();
    }}}, "Done"), recalc));
}
function showCard(p, v) {
  const on = prof.preset[v] === p.id;
  return card("", el("div", {class: "row", style: "justify-content:space-between"}, el("h2", {}, p.name),
      on ? el("span", {class: "tag"}, "In use") : null),
    p.village === "home"
      ? [el("ul", {class: "army"}, Object.entries(p.army).map(([u, n]) => el("li", {}, el("b", {}, n), " " + u))),
        el("p", {class: "dim"}, `Heroes: ${p.heroes}. Uses ${p.housing.troops} of ${p.room.troops} troop space and ${p.housing.spells} of ${p.room.spells} spell space.`),
        el("p", {class: "dim"}, "Ask your clan for: " + ([...Object.entries(p.castle).map(([u, n]) => `${n} ${u}`), p.room.cc_sieges && "a siege machine"].filter(Boolean).join(", ") || "nothing") + ".")]
      : el("p", {style: "margin-top:10px"}, p.fill + "."),
    p.resized ? el("p", {class: "tag", style: "margin-top:8px"}, "Made smaller to fit your space") : null,
    p.swapped.length ? el("p", {class: "tag", style: "margin-top:8px"}, "Swapped: " + p.swapped.map(([a, b]) => b.length ? `${a} for ${b.join(" and ")}` : `no ${a}`).join(", ")) : null,
    p.note ? el("p", {style: "margin-top:8px"}, p.note) : null,
    el("p", {class: "dim", style: "overflow-wrap:anywhere;margin:8px 0 14px"}, "Source: " + p.source + (p.edited ? ". Edited by you." : "")),
    el("div", {class: "row"},
      el("button", {class: on ? "" : "main", disabled: on, on: {click: async () => { await save(nest("preset." + v, p.id)); draw(); }}}, on ? "Selected" : "Use this"),
      el("button", {on: {click: () => { editing = structuredClone(p); draw(); }}}, "Edit"),
      p.link ? el("button", {title: "Opens the army in the game. You choose the army slot there.",
        on: {click: act(async () => { await api("army", {id: cur, preset: p.id}); toast(`Opened in the game. Save it there as ${p.id === book.backup ? prof.armies.backup : prof.armies.main}.`); })}}, "Send army to game") : null,
      p.edited ? el("button", {on: {click: act(async () => { await api("preset", {id: p.id}); await loadBook(); draw(); })}}, "Undo my edits") : null));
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
    kids.push(el("ul", {class: "army"}, Object.keys(p.army).map(u => el("li", {}, u, num(p.army, u, 0, 400)))),
      el("select", {"aria-label": "Add a unit", on: {change: e => { p.army[e.target.value] = 1; draw(); }}},
        el("option", {value: ""}, "Add a unit"), Object.keys(all).filter(u => !(u in p.army)).map(u => el("option", {value: u}, u))),
      el("p", {class: "dim", style: "margin-top:8px"}, `${used("troops")} of ${p.room.troops} troop space, ${used("spells")} of ${p.room.spells} spell space`),
      field("Attack from", "How many sides the troops come from", el("div", {}, pick({get s() { return String(p.sides); }, set s(x) { p.sides = +x; }}, "s", [["1", "1 side"], ["2", "2 sides"], ["3", "3 sides"], ["4", "All sides"]]))),
      field("Hero ability backup", "Seconds after the army is down. Only used when the health bar cannot be seen.", num(p, "ability_after", 0, 120)),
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
    kids.push(field("First abilities", "Seconds after the troops are down", num(p, "ability_after", 0, 120)),
      field("Repeat abilities", "Seconds between uses", num(p, "ability_every", 3, 60)));
  }
  kids.push(el("div", {class: "row", style: "margin-top:12px"}, el("button", {class: "main", on: {click: act(async () => {
    const {army, sides, ability_after, ability_every, steps} = p;
    await api("preset", {id: p.id, edit: p.village === "home" ? {army, sides, ability_after, steps} : {ability_after, ability_every}});
    editing = null; await loadBook(); draw(); toast("Saved");
  })}}, "Save"), el("button", {on: {click: () => { editing = null; draw(); }}}, "Cancel")));
  return card("", ...kids);
}

/* ---------- settings ---------- */
function settings() {
  const v = prof.mode, home = v === "home";
  return [el("p", {class: "dim", style: "margin-bottom:14px"}, `Settings for ${home ? "Home Village" : "Builder Base"} mode on ${me().name}. Changes save by themselves.`),
    el("div", {class: "cols"},
      home ? card("Which bases to attack", minmax("loot.gold", "Gold", 5e6, 5e4), minmax("loot.elixir", "Elixir", 5e6, 5e4), minmax("loot.dark", "Dark elixir", 5e4, 500),
        choice("loot.match", "How many must be met", "Few means two of the three", [["all", "All"], ["few", "Few"], ["one", "One"]]),
        slider("loot.relax_after", "Lower the minimums by 10%", "After this many skipped bases", 0, 100, 5, n => n ? n + " skips" : "never")) : null,
      card("Attacks", toggle("attack." + v, "Attack", "Off means only collecting and walls"),
        home ? [toggle("loot.leave_early", "Leave when the loot is gone", "Off means every battle is played to the end"),
          slider("loot.end_percent", "End the battle when loot is below", "Share of what the base started with", 1, 30, 1, n => n + "%"),
          slider("hero_low", "Use a hero's ability at", "Health left on the hero", 10, 80, 5, n => n + "%"),
          slider("loot.stall_seconds", "End if no new loot for", "", 0, 120, 5, n => n ? n + " s" : "never"),
          toggle("loot.need_star", "Get one star before leaving", "Slower, but counts toward the Star Bonus"),
          toggle("request_troops", "Ask the clan for troops", "Only while it is free. If a gem price or any number is on the button, it is not pressed."),
          toggle("safety.break_shield", "Attack with a shield on", "Attacking ends your shield")]
        : el("p", {class: "dim"}, "Baby Dragons and your hero, dropped evenly around the base. Every battle is played to the end, and missing Baby Dragons are swapped in for free.")),
      card("Walls", toggle("walls." + v, "Upgrade walls", "Lowest level first. The macro keeps going when storages are full, until its stop time."),
        choice("walls.pay", "Pay with", "", [["gold", "Gold"], ["elixir", "Elixir"], ["both", "Both"]]),
        slider("walls.keep_gold", "Always keep this much gold", "", 0, 2e7, 25e4, short),
        slider("walls.keep_elixir", "Always keep this much elixir", "", 0, 2e7, 25e4, short),
        slider("walls.start_at", "Start when a storage is this full", "", 5, 100, 5, n => n + "%"),
        number("walls.min_spend_" + v, "Or, if the bar cannot be read, at", "Gold or elixir you can spend", 50000)),
      card("Collecting and stopping", slider("stop_after", "Stop by itself after", "8 hours is the most", 30, 480, 30, n => n / 60 + " h"),
        slider("collect_hours", "Collect every", "Remembered between runs", 1, 12, 1, n => `${n} to ${n + 2} h`),
        number(`full.${v}.gold`, "Gold counts as full at", "0 = the macro notices by itself", 100000),
        number(`full.${v}.elixir`, "Elixir counts as full at", "0 = the macro notices by itself", 100000),
        home ? number("full.home.dark", "Dark elixir counts as full at", "0 = the macro notices by itself", 10000) : null,
        el("p", {class: "dim"}, "With walls off, the macro stops when " + (home ? "gold, elixir and dark elixir are all" : "gold and elixir are both") + " full.")),
      windowCard(),
      card("If something goes wrong", slider("safety.other_device_wait", "Wait when I play on my phone", "", 1, 60, 1, n => n + " min"),
        slider("safety.max_failures", "Stop after failed restarts", "You get a Windows notification", 1, 10, 1, String),
        home ? slider("safety.bad_share", "An attack is bad when it takes less than", "Share of the base's total loot", 5, 60, 5, n => n + "%") : null,
        home ? slider("safety.max_bad", "Switch army when bad attacks in a row go over", "Then stop if the backup army does badly too", 0, 20, 1, n => n || "never") : null,
        el("p", {class: "dim", style: "padding-top:12px;border-top:1px solid var(--line)"}, "Gems are never spent and obstacles are never cleared. There is no setting for either.")))];
}

/* Hotkeys and the tray belong to the whole program, not to one emulator. */
function windowCard() {
  const names = {start: "Start or resume", pause: "Pause or resume", stop: "Stop right away"};
  const busy = state.hotkeys_busy || [];
  return card("Hotkeys", el("p", {class: "dim", style: "margin-bottom:8px"}, "They work while you are in another window, and control the emulator tab that is open here. Click one, then press the new key."),
    Object.entries(names).map(([k, label]) => field(label, busy.includes(app.hotkeys[k]) ? "Another program uses this key. Pick a different one." : "",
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
    field("Keep running when closed", "The window hides next to the clock. Right-click the icon to quit.", el("input", {type: "checkbox", class: "switch", checked: app.tray,
      "aria-label": "Keep running when closed", on: {change: act(async e => { app = await api("app", {set: {tray: e.target.checked}}); })}})));
}

/* ---------- emulators ---------- */
function emus() {
  const refresh = probe => act(async () => { toast("Looking for emulators"); state = await api("scan", {probe}); if (!me()) await pickWorker(state.workers[0]?.id); draw(); });
  const kids = [card("Your emulators",
    state.workers.length ? el("div", {class: "scroll"}, el("table", {}, el("tr", {}, ["Name", "Type", "Address", "Size", "ADB"].map(h => el("th", {}, h))),
      state.workers.map(w => el("tr", {}, el("td", {}, w.name), el("td", {}, w.kind), el("td", {}, w.serial), el("td", {}, w.size ? `${w.size[0]}x${w.size[1]}` : "its own"),
        el("td", {}, w.online ? "Connected" : "Not connected"))))) : el("p", {}, "None found yet. Open your emulator, turn on ADB debugging in its settings, then press Refresh."),
    el("div", {class: "row", style: "margin-top:14px"}, el("button", {class: "main", on: {click: refresh(false)}}, "Refresh"),
      el("button", {on: {click: refresh(true)}}, "Also look for BlueStacks, MuMu, Nox and MEmu"))),
  card("More than one account", el("p", {}, "In LDPlayer, open LDMultiPlayer and add another copy. Each copy is like its own phone: install the game and sign in once. It then shows up here with its own Start button, settings and army. Each copy needs about 2 to 4 GB of memory."))];
  const paths = card("LDPlayer folder");
  api("app").then(a => paths.append(
    el("p", {class: "dim"}, a.found_adb ? "Found: " + a.found_adb : "Not found. Paste the folder that has ldconsole.exe in it."),
    el("div", {class: "row", style: "margin-top:10px;flex-wrap:nowrap"}, el("input", {type: "text", id: "ld", value: a.ld_dir, placeholder: "C:\\LDPlayer\\LDPlayer14", "aria-label": "LDPlayer folder"}),
      el("button", {on: {click: act(async () => { await api("app", {set: {ld_dir: $("#ld").value}}); draw(); toast("Saved"); })}}, "Save")))).catch(e => toast(e.message));
  kids.push(paths);
  if (me()) {
    const w = me(), [a, b, c] = w.size || [1600, 900, 240];
    const inp = (id, v, l) => el("input", {type: "number", id, value: v, "aria-label": l});
    kids.push(card("Screen size of " + w.name, el("p", {class: "dim"}, "The macro works at whatever size the emulator already uses. Change it only if you want to. LDPlayer restarts when you do."),
      el("div", {class: "row", style: "margin-top:12px"}, inp("rw", a, "Width"), "x", inp("rh", b, "Height"), "DPI", inp("rd", c, "DPI"),
        el("button", {on: {click: act(async () => { const r = await api("resolution", {id: cur, w: $("#rw").value, h: $("#rh").value, dpi: $("#rd").value}); toast(r.message); })}}, "Apply"))));
  }
  return kids;
}

/* ---------- teach ---------- */
function teach() {
  const view = el("div", {class: "view"}, shot ? el("img", {src: shot.image, alt: "Emulator screen", draggable: false}) : el("p", {class: "dim"}, "Take a screenshot to begin."));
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
  return [card("Teach pictures", el("p", {}, "Buttons are found by their words, so nothing needs teaching for those. A few things have no words. Take a screenshot, drag a tight box around one, then press its button."),
    el("div", {class: "row", style: "margin:14px 0"}, el("button", {class: "main", on: {click: grab("shot")}}, "Take screenshot"),
      el("button", {on: {click: grab("inspect")}}, "Show what the macro sees"),
      el("button", {on: {click: act(async () => { const r = await api("zoom", {id: cur}); toast(r.ok ? "Zoom gesture sent" : "This emulator blocks the zoom gesture. Zoom out by hand once."); })}}, "Test zoom out")),
    shot?.state ? el("p", {style: "margin-bottom:10px"}, "Screen: ", el("b", {class: "tag"}, shot.state.replace("_", " ") + (shot.village ? ` (${shot.village})` : ""))) : null,
    view,
    el("div", {style: "margin-top:12px"}, Object.entries(state.teachable).map(([k, d]) => field(d, state.taught.includes(k) ? "Saved" : "Not taught yet",
      el("button", {on: {click: act(async () => { if (!box) throw new Error("Drag a box on the screenshot first"); await api("teach", {id: cur, name: k, box}); state = await api("state"); draw(); toast("Saved"); })}}, "Save box")))))];
}

/* ---------- shell ---------- */
const PAGES = {dash, attacks, settings, emus, teach};
function draw() {
  for (const b of document.querySelectorAll("nav button")) b.toggleAttribute("aria-current", b.dataset.page === page);
  const need = page !== "emus" && (!me() || !prof);
  $("#page").replaceChildren(...(need ? [card("No emulator yet", el("p", {style: "margin-bottom:14px"}, "LDPlayer needs no setup: find it on the Emulators page and press Start. For another emulator, open it and turn on ADB debugging in its settings. Then find it on the Emulators page."),
    el("button", {class: "main", on: {click: () => go("emus")}}, "Go to Emulators"))] : PAGES[page]()));
  live();
}
function go(p) { page = p; editing = null; draw(); $("main").scrollTop = 0; }
async function loadBook() { book = await api("presets", {id: cur}); }
async function pickWorker(id) {
  cur = id || null; prof = null; editing = null; shot = box = null; level = {home: null, builder: null};
  if (cur) prof = await api("profile", {id: cur});
  await loadBook();
  draw();
}
for (const b of document.querySelectorAll("nav button")) b.onclick = () => go(b.dataset.page);
for (const k of ["start", "pause", "stop"]) $("#" + k).onclick = act(async () => { await api(k, {id: cur}); await poll(); });
async function poll() {
  state = await api("state");
  if (!me() && state.workers.length) await pickWorker(state.workers[0].id);
  else live();
}
(async () => {
  await loadBook();
  app = await api("app");
  await act(poll)();
  draw();
  setInterval(() => poll().catch(() => { $("#error").hidden = false; $("#error").textContent = "The macro was closed. Start it again."; }), 1200);
})();
