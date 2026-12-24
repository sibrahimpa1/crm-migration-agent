/* Move: what must be true before the load, the load itself as batches crossing from Zoho to HubSpot, and what arrived. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, E = U.E, esc = U.esc, n = U.n, timer = null;
  var SIZE = 20, still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

  function checks() {
    var dup = S.openDup.length;
    return [
      { ok: !S.blocks.length, name: "Mapping", say: S.blocks.length ? n(S.blocks.length, "problem") + " to fix" : "Version " + S.version, href: "#map/" + (S.blocks[0] || { where: "companies" }).where },
      { ok: !S.openMatches.length, name: "Already in HubSpot", say: S.openMatches.length ? S.openMatches.length + " to decide" : "Decided", href: "#rehearse/matches" },
      { ok: !S.clash.length, soft: dup, name: "Entered twice", say: S.clash.length ? S.clash[0] : dup ? dup + " undecided, will load as separate contacts" : "Decided", href: "#rehearse/duplicates" },
      { ok: !S.fails || S.accept, name: "Would fail", say: !S.fails ? "None" : n(S.fails, "record") + (S.accept ? " left behind" : ""), href: "#rehearse", accept: S.fails > 0 },
      { ok: !!S.approval, name: "Sign-off", say: S.approval ? U.person(S.approval.by) + ", version " + S.approval.version : "Omar Haddad signs this version" },
    ];
  }
  function ready() {
    var V = U.value("all"); V.steps = V.steps.concat(U.value("won").steps, U.value("lost").steps, U.value("open").steps);
    var c = checks(), open = c.slice(0, 4).find((x) => !x.ok);
    var left = c.filter((x) => !x.ok).length, sum = E.ORDER.reduce((a, o) => a + S.reh.objects[o].filter((r) => r.status !== "error" && !r.merged_into).length, 0);
    return `<div class="grid g-side"><section class="card flush"><div class="card-head">${U.chip("list-checks", "Before the load")}<div class="end">${left ? U.badge(left + " open", "warn") : U.badge("All clear", "good", "check")}</div></div><ul class="checks">${c.map((x) => `<li>${U.tile(x.ok ? x.soft ? "triangle-alert" : "check" : x.name === "Sign-off" ? "shield-check" : "x", x.ok ? x.soft ? "warn" : "good" : x.name === "Sign-off" ? "" : "bad")}<b>${x.name}</b><span class="say">${esc(x.say)}</span>${x.accept ? `<label class="ck"><input type="checkbox" id="accept" data-in="accept"${S.accept ? " checked" : ""}${U.may("migration.run") ? "" : " disabled"}> Leave behind</label>` : x.href && (!x.ok || x.soft) ? `<a class="btn sm" href="${x.href}" aria-label="Open ${x.name}">Open</a>` : ""}</li>`).join("")}<li>${U.tile("euro", V.steps.length ? "warn" : "good")}<b>Deal value</b><span class="say">${U.euro(V.hubspot)} of ${U.euro(V.source)} arrives${V.steps.length ? "" : ", each deal as it was"}</span><a class="btn sm" href="#value" aria-label="Open deal value">Open</a></li></ul></section>
      <section class="card hero"><span class="badge">${S.approval ? "Signed off" : "Version " + S.version}</span><h2>${S.approval ? "Load into HubSpot" : "Sign off this version"}</h2><p>${S.approval ? "Batches of " + SIZE + ", each can be rolled back" : "Any later edit withdraws it"}</p>${U.flow()}<p class="big">${sum}<small> records in ${planned().length} batches</small></p><div class="row" style="margin-top:20px">${!S.approval ? U.btn("Sign off version " + S.version, "sign", { perm: "mapping.signoff", key: "go", icon: "shield-check", off: S.blocks.length ? "Fix the mapping first" : S.clash.length ? S.clash[0] : "" }) + (U.may("mapping.signoff") ? "" : U.btn("Continue as Omar", "as", { data: { user: "omar" }, cls: "ghost" }))
        : U.btn("Start the load", "load", { perm: "migration.run", key: "go", icon: "play", off: open ? open.name + ": " + open.say : "" }) + (U.may("migration.run") ? "" : U.btn("Continue as Nina", "as", { data: { user: "nina" }, cls: "ghost" }))}</div></section></div>`;
  }
  /* Batches as they would be, before there is a run. */
  function planned() {
    var out = [], k = 0;
    E.ORDER.forEach((o) => { var ids = S.reh.objects[o].filter((r) => r.status !== "error" && !r.merged_into).map((r) => r.id); for (var i = 0; i < ids.length; i += SIZE) out.push({ n: ++k, obj: o, ids: ids.slice(i, i + SIZE) }); });
    return out;
  }
  function lanes() {
    var mv = S.mv, st = mv.state(), chunks = st ? mv.run.chunks : planned(), next = st === "running" ? mv.next() : null, done = {};
    mv.batches.forEach((b) => (done[b.n] = b));
    var box = (c) => { var b = done[c.n], state = b ? (b.rolled_back ? "back" : b.failed.length ? "part" : "in") : next && next.n === c.n ? "at" : "wait", on = S.batch === c.n && b;
      var t = b ? `${b.ok}${b.failed.length ? " of " + c.ids.length : ""}` : c.ids.length, say = `Batch ${c.n}, ${c.ids.length} ${c.obj}` + (b ? b.rolled_back ? ", rolled back" : b.failed.length ? ", " + b.failed.length + " refused" : ", written" : state === "at" ? c.retried ? ", trying again" : ", crossing" : ", waiting");
      return b ? `<button type="button" id="b-${c.n}" class="boat ${state}${on ? " on" : ""}" data-b="${c.n}" data-act="batch" data-n="${c.n}" aria-pressed="${!!on}" title="${say}" aria-label="${say}">${t}</button>` : `<span class="boat ${state}" data-b="${c.n}" title="${say}">${t}</span>`; };
    return `<section class="card cross" aria-label="Load"><div class="lanehead"><b>${U.tile("database", "from")}Zoho CRM</b><span class="muted small">${st === "running" ? (next && next.retried ? "HubSpot asked to slow down, same batch again" : "Batch " + (next ? next.n - mv.run.first + 1 : "") + " of " + chunks.length) : st === "paused" ? "Paused" : st === "done" ? "Loaded" : ""}</span><b>HubSpot${U.tile("database", "to")}</b></div>
      ${E.ORDER.map((o) => { var cs = chunks.filter((c) => c.obj === o), at = (f) => cs.filter(f).map(box).join(""), sent = cs.reduce((a, c) => a + (done[c.n] && !done[c.n].rolled_back ? done[c.n].ok : 0), 0), all = cs.reduce((a, c) => a + c.ids.length, 0);
        return `<div class="lane"><div class="pier l">${at((c) => (!done[c.n] || done[c.n].rolled_back) && !(next && next.n === c.n))}</div><div class="sea${st === "running" && cs.some((c) => next && next.n === c.n) ? " go" : ""}"><span class="lbl">${U.OBJ[o]}</span>${at((c) => next && next.n === c.n)}</div><div class="pier r">${at((c) => done[c.n] && !done[c.n].rolled_back)}<span class="tot">${sent} of ${all}</span></div></div>`; }).join("")}
      ${st === "running" ? `<div class="card-foot">${U.btn("Pause", "pause", { perm: "migration.run", key: "go", icon: "pause" })}</div>` : st === "paused" ? `<div class="card-foot">${U.btn("Resume", "resume", { perm: "migration.run", cls: "primary", key: "go", icon: "play", off: mv.stuck() || "" })}${mv.stuck() ? `<span class="muted small">${esc(mv.stuck())}</span>` : ""}</div>` : ""}</section>`;
  }
  function batchPane() {
    var b = S.mv.batches.find((x) => x.n === S.batch); if (!b) return "";
    var why = S.mv.canRollback(b.n);
    return `<section class="card"><div class="card-head">${U.chip("layers", "Batch " + b.n)}<span class="muted small">${n(b.ids.length, E.ONE[b.obj], b.obj)}</span>${b.rolled_back ? U.badge("Rolled back", "warn") : ""}</div>${b.failed.length ? `<ul class="probs">${b.failed.map((f) => `<li class="error">${U.icon("circle-alert")}<p>${U.rec(b.obj, f.id)} refused by HubSpot: ${esc(f.error)}</p></li>`).join("")}</ul>` : ""}
      ${b.retried ? U.badge("Sent twice after a rate limit, written once", "long", "rotate-ccw") : ""}<p class="ids">${b.ids.map((i) => U.rec(b.obj, i)).join(" ")}</p>
      <div class="row">${U.btn("Roll back this batch", "rollback", { perm: "batch.rollback", data: { n: b.n }, off: why || "", key: "rb", icon: "rotate-ccw" })}${why && !b.rolled_back ? `<span class="muted small">${esc(why)} <a href="#watch/history">Use History</a> for a part of the data.</span>` : ""}</div></section>`;
  }
  function arrived() {
    if (S.mv.state() !== "done") return "";
    var r = S.mv.reconcile(), left = []; 
    E.ORDER.forEach((o) => S.mv.rows()[o].forEach((x) => { if (x.status === "error") left.push([o, x.id, x.problems.find((p) => p.level === "error").text]); })); 
    S.mv.batches.forEach((b) => { if (!b.rolled_back) b.failed.forEach((f) => left.push([b.obj, f.id, "Refused by HubSpot: " + f.error])); }); S.left = left;
    var later = S.mv.events.some((e) => e.cause !== "load" && e.cause !== "match");
    var clean = E.ORDER.every((o) => !r[o].missing.length && !r[o].differ.length);
    return `<section class="card flush"><div class="card-head">${U.chip("scale", "Compared with the rehearsal")}<div class="end">${U.badge(clean ? "Everything arrived" : left.length ? n(left.length, "record") + " left behind" : "Arrived, changed since", clean ? "good" : "warn")}</div></div><div class="scrollx"><table class="data"><thead><tr><th>Object</th><th class="num">Expected</th><th class="num">In HubSpot</th><th class="num">Updated, not doubled</th><th>Missing</th><th>${later ? "Changed since" : "Different"}</th></tr></thead><tbody>${E.ORDER.map((o) => { var x = r[o]; return `<tr><th scope="row">${U.OBJ[o]}</th><td class="num">${x.expected}</td><td class="num">${x.in_hubspot}</td><td class="num">${x.updated_existing}</td><td>${x.missing.length > 6 ? x.missing.length + " records" : x.missing.map((i) => U.rec(o, i)).join(" ") || "None"}</td><td>${x.differ.length > 6 ? x.differ.length + " records" : x.differ.map((i) => U.rec(o, i)).join(" ") || "None"}</td></tr>`; }).join("")}</tbody></table></div></section>
      ${left.length ? `<section class="card flush"><div class="card-head">${U.chip("circle-alert", "Left behind")}<div class="end">${U.btn("Download", "leftcsv", { perm: "export", cls: "sm", icon: "download" })}</div></div><div class="list">${left.map((x) => `<div>${U.tile(U.ICON[x[0]], "bad")}<div class="grow">${U.rec(x[0], x[1])}<span class="sub">${esc(x[2])}</span></div></div>`).join("")}</div></section>` : ""}`;
  }
  U.views.move = () => U.head("Move", { running: "Loading in batches", paused: "Paused between batches", done: "Loaded and compared" }[S.mv.state()] || "Zoho to HubSpot, " + SIZE + " records at a time", S.mv.state() === "done" ? `<a class="btn" href="#watch/history">${U.icon("history")}History</a><a class="btn primary" href="#watch">Go to Watch${U.icon("arrow-right")}</a>` : "") + (S.mv.state() ? "" : ready()) + lanes() + batchPane() + arrived();

  /* Batches glide from pier to pier: measure, draw, play the difference. */
  function glide(draw) {
    var was = {}; document.querySelectorAll("[data-b]").forEach((b) => (was[b.dataset.b] = b.getBoundingClientRect())); draw();
    if (!still()) document.querySelectorAll("[data-b]").forEach((b) => { var a = was[b.dataset.b], r = b.getBoundingClientRect(); if (a && b.animate && (Math.abs(a.left - r.left) > 2 || Math.abs(a.top - r.top) > 2)) b.animate([{ transform: `translate(${a.left - r.left}px,${a.top - r.top}px)` }, { transform: "none" }], { duration: 420, easing: "cubic-bezier(.3,.7,.2,1)" }); });
  }
  function sail() {
    clearTimeout(timer); if (!S.mv.run || S.mv.run.state !== "running") return;
    timer = setTimeout(() => {
      if (S.mv.run.state !== "running") return;
      var b = S.mv.step(), done = S.mv.state() === "done";
      if (S.view === "move") glide(U.render); else U.shell();
      if (done) { U.log("load finished"); U.toast("Loaded"); } else if (b) sail();
    }, still() ? 120 : 620);
  }
  U.start = () => { S.mv.start(S.user, S.m, S.ex, S.decisions, SIZE); S.batch = null; S.undo = []; S.redo = []; };   // from here on, History undoes
  Object.assign(U.acts, {
    sign: () => { if (S.blocks.length || S.clash.length) return; U.change("mapping.signoff", "Version " + S.version + " signed off", () => { S.approval = { by: S.user, version: S.version }; }); },
    load: () => { if (checks().some((c) => !c.ok)) return; if (U.act("migration.run", "Load started", U.start)) sail(); },
    pause: () => U.act("migration.run", "Load paused", () => S.mv.pause()),
    resume: () => { if (U.act("migration.run", "Load resumed", () => S.mv.resume())) sail(); },
    batch: (d) => { S.batch = S.batch === +d.n ? null : +d.n; U.render(); },
    rollback: (d) => { glide(() => U.act("batch.rollback", "Batch " + d.n + " rolled back", () => S.mv.rollback(S.user, +d.n))); },
    leftcsv: () => U.download("ferry-left-behind.csv", ["object", "record", "why"], S.left),
  });
  U.inputs.accept = (el) => U.change("migration.run", el.checked ? "Failing records will be left behind" : "Failing records stop the load", () => { S.accept = el.checked; }, true);
  U.checks = checks;
})();
