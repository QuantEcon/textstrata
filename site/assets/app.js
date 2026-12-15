// textstrata project page: draws the demo from data/demo.json (built by site/make_demo_data.py).
const $ = id => document.getElementById(id);
const el = (tag, attrs = {}, html = "") => { const e = document.createElement(tag); for (const k in attrs) e.setAttribute(k, attrs[k]); e.innerHTML = html; return e; };
const fmt = n => n.toLocaleString("en-AU");
const esc = s => s.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
const col = i => `var(--t${i})`;
const TIER_NOTE = { "ai-initial": "the machine's first draft", "ai-sync": "a machine re-sync", "ai-assisted": "disclosed AI help, or nobody on the roster",
  "human-editor": "an editor on the roster", "human-translator": "a translator on the roster", "seed": "there before translation" };
const STEP = { "ai-initial": "The machine's first draft lands.", "ai-sync": "The engine re-syncs with the English source and rewrites what changed, whoever wrote it.",
  "ai-assisted": "A commit with disclosed AI assistance.", "human-editor": "An editor works through the text.", "human-translator": "A translator revises the draft." };
const CAT_NOTE = { terminology: "a term swapped", fluency: "a sentence reworded", retranslation: "a line replaced outright", addition: "prose that arrived",
  deletion: "prose that left", "punctuation-width": "spacing and full-width marks", "localise-code-label": "a label inside code translated", "code-or-markup": "not prose" };

fetch("data/demo.json").then(r => r.json()).then(D => {
  const T = D.tiers, ti = t => T.indexOf(t);
  const legend = names => names.map(t => `<span><i style="background:${col(ti(t))}"></i>${t}</span>`).join("");

  // hero: one document's prose lines at each commit, run-length encoded by tier
  const frames = D.timelapse.frames, core = $("core"), range = $("rig-range"), play = $("rig-play");
  $("rig-doc").textContent = D.timelapse.document;
  range.max = frames.length - 1;
  let timer = null;
  function show(k) {
    const f = frames[k], tot = {};
    core.innerHTML = "";
    for (const [t, n] of f.runs) { core.append(el("i", { style: `flex:${n} 0 0;background:${col(t)}` })); tot[t] = (tot[t] || 0) + n; }
    core.classList.remove("swap"); void core.offsetWidth; core.classList.add("swap");
    const lines = f.runs.reduce((s, r) => s + r[1], 0);
    core.setAttribute("aria-label", `${lines} prose lines: ` + Object.keys(tot).map(t => `${T[t]} ${tot[t]}`).join(", "));
    $("rig-when").textContent = new Date(f.date + "T00:00:00Z").toLocaleDateString("en-AU", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
    $("rig-what").textContent = STEP[f.tier] || "";
    $("rig-tally").innerHTML = T.map((t, i) => tot[i] ? `<i style="background:${col(i)}"></i><span>${t}</span><span class="n">${fmt(tot[i])} lines</span>` : "").join("");
    $("rig-step").textContent = `commit ${k + 1} of ${frames.length}`;
    range.value = k;
  }
  function stop() { clearInterval(timer); timer = null; play.textContent = "▶"; play.setAttribute("aria-label", "Play"); }
  function start() {
    if (+range.value >= frames.length - 1) show(0);
    play.textContent = "❚❚"; play.setAttribute("aria-label", "Pause");
    timer = setInterval(() => { const k = +range.value + 1; if (k >= frames.length) return stop(); show(k); }, 1700);
  }
  play.onclick = () => timer ? stop() : start();
  range.oninput = () => { stop(); show(+range.value); };
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  show(still ? frames.length - 1 : 0);
  if (!still) setTimeout(start, 900);

  // the two axes
  $("tier-chips").innerHTML = T.map((t, i) => `<span class="chip" title="${TIER_NOTE[t]}"><i style="background:${col(i)}"></i>${t}</span>`).join("");
  $("cat-chips").innerHTML = Object.keys(D.categories).map(c => `<span class="chip" title="${CAT_NOTE[c] || ""}">${c}</span>`).join("");

  // shelf of cores
  const shelf = $("shelf-row"), readout = $("readout"), maxp = Math.max(...D.docs.map(d => d.p));
  const human = d => 100 * ((d.c["human-editor"] || 0) + (d.c["human-translator"] || 0)) / d.p;
  const idle = `Each column is one lecture. <div class="legend">${legend(T.slice(0, 5))}</div>`;
  function describe(d) {
    readout.innerHTML = `<b>${esc(d.d)}.md</b> · ${fmt(d.p)} prose lines · ${d.s.toFixed(0)}% first draft surviving · ${human(d).toFixed(0)}% human · ${d.state}` +
      `<div class="legend">${T.filter(t => d.c[t]).map(t => `<span><i style="background:${col(ti(t))}"></i>${t} ${d.c[t]}</span>`).join("")}</div>`;
  }
  function drawShelf(key) {
    shelf.innerHTML = "";
    const order = { s: (a, b) => a.s - b.s, h: (a, b) => human(b) - human(a), p: (a, b) => b.p - a.p, d: (a, b) => a.d.localeCompare(b.d) }[key];
    for (const d of [...D.docs].sort(order)) {
      const b = el("button", { style: `height:${Math.max(6, 100 * Math.sqrt(d.p / maxp))}%`, "aria-label": `${d.d}: ${d.p} prose lines, ${d.s}% first draft surviving` });
      [...T].reverse().forEach(t => { if (d.c[t]) b.append(el("i", { style: `flex:${d.c[t]} 0 0;background:${col(ti(t))}` })); });
      b.onmouseenter = b.onfocus = () => describe(d);
      shelf.append(b);
    }
  }
  shelf.onmouseleave = () => { readout.innerHTML = idle; };
  document.querySelectorAll("[data-sort]").forEach(b => b.onclick = () => {
    document.querySelectorAll("[data-sort]").forEach(x => x.setAttribute("aria-pressed", x === b));
    drawShelf(b.dataset.sort);
  });
  drawShelf("s"); readout.innerHTML = idle;

  // headline numbers
  const comp = D.composition, pct = n => 100 * n / D.prose_lines;
  const humanLines = (comp["human-editor"] || 0) + (comp["human-translator"] || 0);
  const ow = D.overwrote, owTotal = Object.values(ow).reduce((a, b) => a + b, 0), owHuman = (ow["human-editor"] || 0) + (ow["human-translator"] || 0);
  const bar = parts => `<div class="bar">${parts.map(([t, n]) => `<i style="flex:${n} 0 0;background:${col(ti(t))}" title="${t}: ${fmt(n)}"></i>`).join("")}</div>`;
  const stats = [
    [pct(comp["ai-initial"]).toFixed(0) + "%", "How much is still the machine's first draft?", `${fmt(comp["ai-initial"])} of ${fmt(D.prose_lines)} prose lines read exactly as the first draft landed. People last wrote ${pct(humanLines).toFixed(0)}%.`, bar(T.filter(t => comp[t]).map(t => [t, comp[t]]))],
    [D.coverage_pct.toFixed(0) + "%", "Has a person looked at every document?", `All ${D.translated} translated lectures have been touched by someone on the roster. The median wait was ${D.median_days_to_first_human_touch.toFixed(0)} days.`, ""],
    [(100 * owHuman / owTotal).toFixed(0) + "%", "What do re-syncs overwrite?", `Of ${fmt(owTotal)} prose lines the engine's re-syncs replaced, ${fmt(owHuman)} had last been written by a person.`, bar(T.filter(t => ow[t]).map(t => [t, ow[t]]))],
    [fmt(D.recurring_substitutions), "Which corrections recur?", `Short replacements that reviewers made more than once, out of ${fmt(D.pairs)} categorised edits.`, ""],
  ];
  $("stats").innerHTML = stats.map(([v, q, a, b]) => `<div class="card stat"><div class="v">${v}</div><p class="q">${q}</p><p class="a">${a}</p>${b}</div>`).join("");

  // categories by tier, with real examples
  const CT = ["ai-assisted", "human-editor", "human-translator"], cats = Object.entries(D.categories);
  const sum = o => Object.values(o).reduce((a, b) => a + b, 0), top = Math.max(...cats.map(([, o]) => sum(o)));
  function diff(a, b) {
    const A = [...a], B = [...b], n = A.length, m = B.length, L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    let i = 0, j = 0, x = "", y = "";
    while (i < n && j < m) {
      if (A[i] === B[j]) { x += esc(A[i++]); y += esc(B[j++]); }
      else if (L[i + 1][j] >= L[i][j + 1]) x += `<del>${esc(A[i++])}</del>`; else y += `<ins>${esc(B[j++])}</ins>`;
    }
    while (i < n) x += `<del>${esc(A[i++])}</del>`; while (j < m) y += `<ins>${esc(B[j++])}</ins>`;
    return [x.replace(/<\/del><del>/g, ""), y.replace(/<\/ins><ins>/g, "")];
  }
  function showPairs(cat) {
    const box = $("pairs"); box.innerHTML = "";
    for (const p of D.examples.filter(p => p.cat === cat)) {
      const [x, y] = p.b && p.a && p.sim >= 0.35 ? diff(p.b, p.a) : [esc(p.b), esc(p.a)], none = '<span class="none">no line</span>';
      box.append(el("div", { class: "pair" }, `<div class="hd"><span><i style="background:${col(ti(p.tier))}"></i>${p.tier}</span><span>${esc(p.doc)}</span><span>${p.sha}</span><span>${p.date}</span><span>${p.ch} chars changed</span></div>
        <div class="ln"><span>−</span><span lang="zh-Hans">${p.b ? x : none}</span></div><div class="ln"><span>+</span><span lang="zh-Hans">${p.a ? y : none}</span></div>`));
    }
    document.querySelectorAll("#cats button").forEach(b => b.setAttribute("aria-pressed", b.dataset.cat === cat));
  }
  for (const [c, o] of cats) {
    const b = el("button", { "data-cat": c, "aria-pressed": "false" }, c); b.onclick = () => showPairs(c);
    const lab = el("div"); lab.append(b);
    const tr = el("div", { class: "t", role: "img", "aria-label": `${c}: ` + CT.map(t => `${t} ${o[t] || 0}`).join(", ") });
    CT.forEach(t => { if (o[t]) tr.append(el("i", { style: `width:${100 * o[t] / top}%;background:${col(ti(t))}`, title: `${c}, ${t}: ${fmt(o[t])}` })); });
    $("cats").append(lab, tr, el("div", { class: "v" }, fmt(sum(o))));
  }
  $("cat-legend").innerHTML = legend(CT);
  showPairs(cats[0][0]);

  // recurring substitutions: multi-character replacements whose result is in the target script
  const han = /\p{Script=Han}/u, shown = D.substitutions.filter(s => [...s.b].length >= 2 && han.test(s.a)).slice(0, 14);
  $("subs").innerHTML = shown.map(s => `<span class="sub-chip"><s>${esc(s.b)}</s><b>${esc(s.a)}</b><small>×${s.n}</small></span>`).join("");
  $("subs-note").textContent = `The ${shown.length} most frequent replacements of two or more characters, as the tool counted them. Single-character rows are left out here: most are grammar, not vocabulary.`;

  $("foot-data").textContent = `Demo data: ${D.corpus} at ${D.head}, by tier and category only.`;
  document.querySelectorAll("[data-copy]").forEach(b => b.onclick = () => {
    const text = [...$(b.dataset.copy).innerText.split("\n")].filter(l => l.startsWith("$")).map(l => l.slice(2)).join("\n");
    navigator.clipboard.writeText(text).then(() => { b.textContent = "Copied"; setTimeout(() => b.textContent = "Copy", 1500); });
  });
});
