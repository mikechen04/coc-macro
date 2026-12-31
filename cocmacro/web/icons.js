"use strict";
/* Our own small drawings, one for each troop, siege machine and spell, on a 48 by 48 grid.
   A picture of your own in the pictures folder is shown instead of these. */
const ICONS = (() => {
  const p = (d, fill, more = "") => `<path d="${d}" fill="${fill}" ${more}/>`;
  const line = (d, color, w = 2.5) => `<path d="${d}" fill="none" stroke="${color}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
  const dot = (x, y, r, fill) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${fill}"/>`;
  const box = (x, y, w, h, fill, r = 2) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}"/>`;
  const S = "#f2bf97", D = "#33262e", STEEL = "#c3ccd8", WOOD = "#96623a";

  /* parts */
  const body = c => p("M7 47c0-10 7-14 17-14s17 4 17 14z", c);
  const eyes = (c = D, y = 23) => dot(20, y, 1.7, c) + dot(28, y, 1.7, c);
  const head = (skin = S) => dot(24, 22, 11, skin);
  const short = c => p("M12 23c-2-10 4-16 12-16s14 6 12 16c-2-5-5-7-12-7s-10 2-12 7z", c);
  const long = c => p("M10 38V20C10 11 16 6 24 6s14 5 14 14v18z", c);
  const hood = c => p("M9 37C7 20 11 4 24 4s17 16 15 33l-6-4c3-11 0-19-9-19s-12 8-9 19z", c);
  const stache = c => p("M24 26c3-2 7-1 8 3-3 1-6 1-8-1-2 2-5 2-8 1 1-4 5-5 8-3z", c);
  const beard = c => p("M13 24c2 3 5 3 11 3s9 0 11-3c1 9-4 14-11 14s-12-5-11-14z", c);
  const sword = p("M40 8l3 3-1 22h-4l-1-22z", STEEL) + box(35, 32, 10, 3, "#d9a63a", 1) + box(38.5, 35, 3, 8, WOOD, 1);
  const bow = line("M37 10c9 7 9 23 0 30", WOOD, 3) + line("M37 10v30", "#eee", 1);
  const bolt = (x, y, s = 1, c = "#ffe14d") => p("M6 0L0 10h4l-2 8 8-11H6l3-7z", c, `transform="translate(${x} ${y}) scale(${s})"`);
  const flame = (x, y, s = 1) => p("M7 0c1 5 6 7 6 13 0 4-3 7-6.500 7S0 17 0 13c0-3 2-4 3-7 1 1 2 2 2 3 2-2 3-5 2-9z", "#ff8a2b", `transform="translate(${x} ${y}) scale(${s})"`)
    + p("M6.500 9c1 3 3 4 3 6.500S8 19 6.500 19 3.500 18 3.500 15.500 6 12 6.500 9z", "#ffd84d", `transform="translate(${x} ${y}) scale(${s})"`);
  const star = p("M39 1l2.200 4.600 5 .7-3.600 3.500.9 5L39 12.400l-4.500 2.400.9-5-3.600-3.500 5-.7z", "#ffc93c", 'stroke="#7a4a00" stroke-width=".8"');
  const starLeft = `<g transform="translate(-30 0)">${star}</g>`;       // for those who hold something on the right
  const skull = (x, y, s) => `<g transform="translate(${x} ${y}) scale(${s})">` + p("M0-10c6 0 10 4 10 9 0 3-1 5-4 6v5H-6V5c-3-1-4-3-4-6 0-5 4-9 10-9z", "#f4efe6") + dot(-4, 0, 2.6, D) + dot(4, 0, 2.6, D) + line("M-2 7v3M2 7v3", D, 1) + "</g>";
  const wings = c => p("M15 28C8 14 3 14 1 16c0 10 4 17 14 18zM33 28c7-14 12-14 14-12 0 10-4 17-14 18z", c);
  const person = (cloth, skin, over, back = "") => back + body(cloth) + head(skin) + eyes() + over;

  /* a dragon looking left: main colour, belly, horn, eye */
  const dragon = (c, belly, horn, eye = "#ffe14d") => p("M26 47c-2-9 0-14 5-18l11 2c3 5 4 10 4 16z", c) + p("M30 47c-1-6 0-10 3-13l4 13z", belly)
    + p("M31 12L45 3l-4 15z", horn) + p("M24 11l6-10 4 11z", horn)
    + p("M3 27c0-5 6-7 12-10 5-7 13-9 20-5 7 4 8 13 4 20-5 4-12 4-17 2L8 35c-4-1-5-4-5-8z", c)
    + p("M6 31c6 1 11 0 16-2l1 5-15 1c-2-1-2-2-2-4z", belly) + p("M10 31l2 4 2-4zM16 30l2 4 2-4z", "#fff") + dot(7, 24, 1.3, D) + dot(24, 20, 3.4, eye) + dot(23.300, 20, 1.6, D);
  const rock = (c, dark, eye) => p("M9 46l-3-13 7-6h22l7 6-3 13z", dark) + p("M12 8l9-4 13 2 6 11-3 13-13 5-13-5-3-12z", c) + p("M12 8l9-4 3 8-6 7-10-1z", "#ffffff33") + p("M14 19l8 2v4l-7-1zM34 19l-8 2v4l7-1z", eye) + line("M19 30h10", dark, 2);
  const hound = (c, dark, eye) => p("M8 22L4 6l12 7zM40 22l4-16-12 7z", dark) + p("M8 18c4-8 28-8 32 0 2 9-2 14-6 17l-3 9H17l-3-9c-4-3-8-8-6-17z", c) + p("M17 32h14l-2 10H19z", dark) + p("M12 20l8 3-2 4-6-2zM36 20l-8 3 2 4 6-2z", eye) + p("M19 34l2 4 2-4zM25 34l2 4 2-4z", "#fff") + dot(24, 31, 2.2, D);
  const minion = c => wings(c) + p("M15 12L12 2l8 6zM33 12l3-10-8 6z", "#e9e3d5") + p("M12 21c0-9 5-14 12-14s12 5 12 14c0 6-2 10-5 13l-7 12-7-12c-3-3-5-7-5-13z", c) + p("M16 18l7 3-1 4-5-1zM32 18l-7 3 1 4 5-1z", "#fff3a8") + p("M19 30h10l-2 4h-6z", "#fff");
  const balloon = (c, light) => p("M24 2c11 0 17 7 17 15 0 7-7 13-11 16H18C14 30 7 24 7 17 7 9 13 2 24 2z", c) + p("M24 2c5 5 6 23 3 31h-6c-3-8-2-26 3-31z", light) + line("M18 33l1 5M30 33l-1 5", WOOD, 1.5) + box(16, 37, 16, 9, WOOD) + skull(24, 18, .55);
  const wheels = dot(13, 40, 6, "#5b3d28") + dot(35, 40, 6, "#5b3d28") + dot(13, 40, 2, STEEL) + dot(35, 40, 2, STEEL);
  const blimp = c => p("M3 17C3 9 12 4 24 4s21 5 21 13-9 13-21 13S3 25 3 17z", c) + line("M14 6c-3 7-3 15 0 22M34 6c3 7 3 15 0 22", "#00000040", 2) + line("M16 29l2 6M32 29l-2 6", WOOD, 1.5) + box(14, 34, 20, 10, WOOD);

  const archer = hair => person("#5f9a4c", S, short(hair) + bow, long(hair));
  const goblin = p("M13 22L1 14l5 14 8 2zM35 22l12-8-5 14-8 2z", "#7fb648");
  const barbarian = hair => person("#a5683c", S, p("M11 21L9 9l7 3 2-7 6 5 6-5 2 7 7-3-2 12c-3-4-7-5-13-5s-10 1-13 5z", hair) + stache(hair) + sword);
  const wizard = (robe, more = "") => person(robe, S, hood(robe) + stache("#5a3a28") + flame(36, 22, .85) + more);
  const giant = c => body(c) + dot(24, 22, 14, S) + p("M10 22c-2-6 0-12 4-14-1 5 0 8-1 14zM38 22c2-6 0-12-4-14 1 5 0 8 1 14z", "#8a4a26") + line("M16 18l5 1M32 18l-5 1", "#8a4a26", 2) + eyes(D, 22) + line("M19 30h10", D, 2);
  const bomber = p("M10 20c0-8 6-14 14-14s14 6 14 14z", "#7a5236") + skull(24, 22, 1.150) + dot(38, 37, 8, "#3a3a46") + line("M42 30l3-5", "#d9a63a", 2) + dot(45, 24, 2.200, "#ff8a2b");
  const witch = (c, hair) => person(c, "#e9c9b8", short(hair) + line("M41 18v28", WOOD, 3) + skull(41, 12, .7), long(hair) + p("M10 13L4 3l12 5zM38 13", c));
  const bowler = c => p("M4 47c0-14 6-19 20-19s20 5 20 19z", c) + dot(24, 19, 12, c) + p("M13 11l-5-6 9 2z", "#eee3c8") + p("M35 11l5-6-9 2z", "#eee3c8") + eyes("#fff", 18) + line("M18 25h12", D, 2) + dot(36, 37, 9, "#8b8f9a") + dot(33, 34, 2, "#6c707c") + dot(39, 39, 2.500, "#6c707c");

  const crown = c => p("M12 13L10 1l7 5 7-6 7 6 7-5-2 12z", c) + dot(24, 9, 2, "#e0483e");
  const heroes = {
    "Barbarian King": person("#5b6472", S, crown("#ffc93c") + p("M12 24c0-6 2-10 4-11h16c2 1 4 5 4 11l-3-6H15z", "#f2c230") + stache("#f2c230") + sword),
    "Archer Queen": person("#6b3fa0", S, short("#7a3fb8") + crown("#ffc93c") + bow, long("#7a3fb8")),
    "Minion Prince": minion("#3a56b8") + p("M15 10l-2-9 6 4 5-5 5 5 6-4-2 9z", "#ffc93c"),
    "Grand Warden": person("#8a3fa8", S, hood("#a04fc4") + beard("#f1ece0") + line("M41 14v32", WOOD, 3) + dot(41, 11, 5, "#ffd84d")),
    "Royal Champion": person("#c9973a", "#8a5a3a", short("#3a2a2a") + p("M13 15l11-9 11 9-11-3z", "#ffc93c") + line("M41 4v42", "#d9a63a", 3) + p("M41 0l4 9h-8z", STEEL) + dot(9, 38, 7, "#c9d2de") + dot(9, 38, 2.5, "#ffc93c"), long("#3a2a2a")),
    "Dragon Duke": dragon("#c43a3a", "#f3c25a", "#ecdcb4") + p("M15 13l-2-9 5 3 4-6 4 6 5-3-2 9z", "#ffc93c"),
  };

  const troops = {
    "Barbarian": barbarian("#f2c230"),
    "Archer": archer("#d8437f"),
    "Goblin": goblin + body("#8a5a34") + head("#7fb648") + eyes() + line("M18 29c3 2 9 2 12 0", D, 2),
    "Giant": giant("#b3743c"),
    "Wall Breaker": bomber,
    "Balloon": balloon("#d2403c", "#ee7a5c"),
    "Wizard": wizard("#3c74c8"),
    "Healer": person("#f3efe4", S, short("#f0cd62") + line("M17 5h14", "#ffd84d", 2.5), wings("#fff8ea") + long("#f0cd62")),
    "Dragon": dragon("#7b4fc0", "#c9a7ee", "#ecdcb4"),
    "P.E.K.K.A": p("M13 14L5 2l14 6zM35 14L43 2l-14 6z", "#9aa4c0") + p("M5 47c0-11 6-15 19-15s19 4 19 15z", "#3b4470") + p("M12 12l12-6 12 6v16l-6 8H18l-6-8z", "#525d92") + p("M15 19l8 3v4l-8-2zM33 19l-8 3v4l8-2z", "#ff7be5") + line("M24 26v9", "#3b4470", 2),
    "Minion": minion("#4c7fd6"),
    "Hog Rider": person("#a35c30", "#b57a50", p("M20 13c-1-7 1-11 4-11s5 4 4 11z", "#6b4a56") + beard("#6b4a56") + eyes() + line("M41 18v27", WOOD, 3) + box(35, 9, 12, 10, STEEL)),
    "Valkyrie": person("#7d5234", S, short("#ef7f2c") + line("M41 12v34", WOOD, 3) + p("M41 8c-7-1-8 14 0 13 8 1 7-14 0-13z", STEEL), long("#ef7f2c")),
    "Golem": rock("#8d8794", "#5f5a68", "#d07bff"),
    "Witch": witch("#6b3fa0", "#a56be0"),
    "Lava Hound": hound("#7a4338", "#4c2a28", "#ff9a2b") + line("M15 14l4 4M33 14l-4 4M24 12v6", "#ff7a1f", 2),
    "Bowler": bowler("#6673cf"),
    "Baby Dragon": p("M12 13L8 3l9 6zM36 13l4-10-9 6z", "#ecdcb4") + p("M13 47c-1-9 3-13 11-13s12 4 11 13z", "#4fa84a") + dot(24, 21, 14, "#5fbf57") + p("M12 26c3-3 21-3 24 0 1 7-5 10-12 10s-13-3-12-10z", "#a8e29b") + dot(18, 18, 4, "#fff") + dot(30, 18, 4, "#fff") + dot(18.500, 18.500, 2, D) + dot(29.500, 18.500, 2, D) + dot(21, 27, 1.200, D) + dot(27, 27, 1.200, D),
    "Miner": person("#4f6b8c", S, p("M11 18c0-8 5-13 13-13s13 5 13 13z", "#e8b02e") + dot(24, 11, 3.5, "#fff6c9") + stache("#6b4426") + line("M41 16v30", WOOD, 3) + line("M34 18c4-5 10-5 14-1", STEEL, 3)),
    "Yeti": p("M4 47c0-14 4-20 8-22-3-10 3-21 12-21s15 11 12 21c4 2 8 8 8 22z", "#f1f4fa") + p("M15 15c4-4 14-4 18 0 2 8-2 14-9 14s-11-6-9-14z", "#79a8dc") + eyes(D, 18) + p("M19 23h10l-2 3h-6z", "#fff"),
    "Ice Golem": rock("#8fd0ee", "#4f92bd", "#fff"),
    "Electro Dragon": dragon("#2f8fc9", "#a7e6f7", "#ffe14d", "#fff") + bolt(33, 27, .95),
    "Inferno Dragon": dragon("#b23434", "#f3a05a", "#5a3030") + flame(1, 34, .65),
    "Dragon Rider": dragon("#5d7486", "#b7c7d2", "#e2553f") + box(26, 5, 12, 9, STEEL, 4) + line("M29 9.500h7", D, 2),
    "Headhunter": person("#3b3550", "#cfa88c", hood("#554a78") + box(13.5, 25.5, 21, 8, "#7466a3") + eyes(D, 21.5) + p("M41 14l3 4-2 14h-3l-1-14z", "#a9ef6a") + box(38, 32, 6, 9, D, 1)),
    "Electro Titan": person("#3a5fb0", "#c9b6f0", short("#6fd6ff") + bolt(1, 20, 1.100) + bolt(36, 20, 1.100), long("#6fd6ff")),
    "Root Rider": person("#6b4a2c", "#a8743f", short("#69b04a") + line("M4 46c2-8 8-4 8-12M44 46c-2-8-8-4-8-12", "#8a5a2e", 4), long("#69b04a")),
    "Druid": person("#4d7a4a", S, hood("#4d7a4a") + beard("#efe9dc") + line("M15 8L9 1M12 5L6 6M33 8l6-7M36 5l6 1", WOOD, 2)),
    "Thrower": person("#c0623f", "#b0774f", short("#59413f") + line("M39 4v42", WOOD, 2.5) + p("M39 0l4 9h-8z", STEEL)),
    "Ice Hound": hound("#7cc4ea", "#3f86b5", "#fff") + line("M15 14l4 4M33 14l-4 4M24 12v6", "#e4f7ff", 2) + star,
    "Super Barbarian": barbarian("#ff9a2b") + starLeft,
    "Super Archer": archer("#7c4be0") + starLeft,
    "Super Wall Breaker": bomber + star,
    "Super Giant": giant("#c2413c") + star,
    "Sneaky Goblin": goblin + body("#4a4058") + head("#7fb648") + p("M12 18c0-8 5-13 12-13s12 5 12 13z", "#4a4058") + box(12, 19, 24, 7, "#4a4058") + eyes("#fff", 22.500) + line("M18 30c3 2 9 2 12 0", D, 2) + star,
    "Rocket Balloon": balloon("#e07a2a", "#ffc04d") + flame(5, 32, .7) + flame(34, 32, .7) + star,
    "Super Witch": witch("#a02f6c", "#f07ab8") + starLeft,
    "Super Bowler": bowler("#a04fc0") + starLeft,
    "Super Dragon": dragon("#d8592f", "#ffc98a", "#4a3a5a") + star,
    "Super Wizard": wizard("#6a3cc8", bolt(1, 20)) + star,
    "Super Minion": minion("#8a4fd0") + star};

  const sieges = {
    "Wall Wrecker": box(6, 14, 32, 22, WOOD) + line("M6 21h32M6 28h32", "#6e4526", 1.5) + p("M36 14l11 11-11 11z", STEEL) + wheels,
    "Battle Blimp": blimp("#c9483c") + skull(24, 16, .7),
    "Stone Slammer": blimp("#5f8a4a") + dot(24, 38, 9, "#8b8f9a") + dot(21, 36, 2, "#6c707c") + dot(27, 40, 2, "#6c707c"),
    "Siege Barracks": p("M8 14L24 2l16 12z", "#4a78c0") + box(10, 14, 28, 30, WOOD) + box(18, 27, 12, 17, "#4a2f1c", 5) + box(14, 18, 5, 5, "#ffd84d", 1) + box(29, 18, 5, 5, "#ffd84d", 1),
    "Log Launcher": box(5, 27, 38, 9, "#6e4526") + [[14, 21], [27, 21], [20.500, 11]].map(([x, y]) => dot(x, y, 6.500, WOOD) + dot(x, y, 4.500, "#dcb07a") + dot(x, y, 2, WOOD)).join("") + wheels,
    "Flame Flinger": line("M12 36L36 12", WOOD, 4) + box(5, 30, 34, 7, "#6e4526") + flame(28, 0, 1.050) + wheels,
    "Battle Drill": box(5, 15, 20, 20, "#5d7486") + p("M25 13l21 12-21 12z", STEEL) + line("M29 16l-1 19M34 19l-1 13M39 22v7", "#7c8796", 2) + wheels};

  /* a bottle with the spell's colour and sign */
  const spell = (c, sign) => box(19, 2, 10, 6, WOOD) + p("M20 8h8v7c8 3 13 9 13 16 0 9-7 15-17 15S7 40 7 31c0-7 5-13 13-16z", "#ffffff", 'opacity=".85"') + p("M11 26h26c1 2 1.500 3 1.500 5 0 8-6 12.500-14.500 12.500S9.500 39 9.500 31c0-2 .5-3 1.500-5z", c)
    + p("M20 8h8v7l-8 .5z", "#dfe6ee") + sign;
  const W = "#fff";
  const spells = {
    "Lightning Spell": spell("#3f8fe8", bolt(18, 25, .95)),
    "Healing Spell": spell("#e8b02e", line("M24 28v12M18 34h12", W, 4)),
    "Rage Spell": spell("#a044d8", line("M17 36l7-7 7 7M17 42l7-7 7 7", W, 3)),
    "Jump Spell": spell("#57b848", line("M24 41V29M18 34l6-6 6 6", W, 3.5)),
    "Freeze Spell": spell("#62c4ee", line("M24 27v15M17.500 31l13 7.500M30.500 31l-13 7.500", W, 2.5)),
    "Poison Spell": spell("#e0642c", skull(24, 35, .7)),
    "Earthquake Spell": spell("#96623a", line("M15 32l5 4 3-6 4 9 3-6 4 2", W, 2.5)),
    "Haste Spell": spell("#e8569a", line("M17 29l6 6-6 6M25 29l6 6-6 6", W, 3)),
    "Clone Spell": spell("#2fb5a8", dot(20, 33, 5, "#ffffff99") + dot(28, 37, 5, W)),
    "Skeleton Spell": spell("#6b6f80", line("M17 40l14-10", W, 3.5) + dot(16, 38, 2.300, W) + dot(18.500, 41, 2.300, W) + dot(29.500, 29, 2.300, W) + dot(32, 32, 2.300, W)),
    "Bat Spell": spell("#4b3a73", p("M24 38c-2-3-5-2-10 1 0-6 2-9 6-9l1.500 2h5L28 30c4 0 6 3 6 9-5-3-8-4-10-1z", W)),
    "Invisibility Spell": spell("#8fb0c8", p("M14 35c6-8 14-8 20 0-6 8-14 8-20 0z", W) + dot(24, 35, 3, "#4d6a80") + line("M16 42l16-14", "#4d6a80", 2)),
    "Recall Spell": spell("#c84a8a", line("M30 31a7 7 0 1 0 1 6M31 26v6h-6", W, 2.8)),
    "Overgrowth Spell": spell("#3c8a3f", p("M24 42c-9-2-10-9-8-14 6 1 9 5 8 14zM25 42c0-7 2-10 8-11 1 6-2 10-8 11z", W)),
    "Revive Spell": spell("#e2553f", p("M24 42c-6-4-9-7-9-10.500 0-4.500 6-6 9-1.500 3-4.500 9-3 9 1.500 0 3.500-3 6.500-9 10.500z", W)),
    "Totem Spell": spell("#b3743c", box(19, 27, 10, 15, W) + dot(22, 31, 1.300, D) + dot(26, 31, 1.300, D) + line("M21 35h6M21 38.500h6", D, 1.5))};
  return {...heroes, ...troops, ...sieges, ...spells};
})();
