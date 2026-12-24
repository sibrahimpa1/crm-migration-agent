/* Move: what must be true before the load, the load itself as batches crossing from one shore to the other,
   and what arrived. */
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
    var c = checks(), open = c.slice(0, 4).find((x) => !x.ok);
    return `<section class="ready"><h2>Before the load</h2><ul class="checks">${c.map((x) => `<li class="${x.ok ? (x.soft ? "soft" : "ok") : "no"}"><b>${x.name}</b><span>${esc(x.say)}</span>${x.accept ? `<label class="ck"><input type="checkbox" id="accept" data-in="accept"${S.accept ? " checked" : ""}${U.may("migration.run") ? "" : " disabled"}> Leave behind</label>` : x.href && (!x.ok || x.soft) ? `<a href="${x.href}">Open</a>` : ""}</li>`).join("")}</ul>
      <div class="row">${!S.approval ? U.btn("Sign off version " + S.version, "sign", { perm: "mapping.signoff", cls: "main", key: "go", off: S.blocks.length ? "Fix the mapping first" : S.clash.length ? S.clash[0] : "" }) + (U.may("mapping.signoff") ? "" : U.btn("Continue as Omar", "as", { data: { user: "omar" }, cls: "quiet" }))
        : U.btn("Start the load", "load", { perm: "migration.run", cls: "main", key: "go", off: open ? open.name + ": " + open.say : "" }) + (U.may("migration.run") ? "" : U.btn("Continue as Nina", "as", { data: { user: "nina" }, cls: "quiet" }))}</div></section>`;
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
    return `<section class="cross" aria-label="Load"><div class="lanehead"><b>Zoho CRM</b><span>${st === "running" ? (next && next.retried ? "HubSpot asked to slow down, same batch again" : "Batch " + (next ? next.n - mv.run.first + 1 : "") + " of " + chunks.length) : st === "paused" ? "Paused" : ""}</span><b>HubSpot</b></div>
      ${E.ORDER.map((o) => { var cs = chunks.filter((c) => c.obj === o), at = (f) => cs.filter(f).map(box).join(""), sent = cs.reduce((a, c) => a + (done[c.n] && !done[c.n].rolled_back ? done[c.n].ok : 0), 0), all = cs.reduce((a, c) => a + c.ids.length, 0);
        return `<div class="lane"><div class="pier l">${at((c) => (!done[c.n] || done[c.n].rolled_back) && !(next && next.n === c.n))}</div><div class="sea"><span>${U.OBJ[o]}</span>${at((c) => next && next.n === c.n)}</div><div class="pier r">${at((c) => done[c.n] && !done[c.n].rolled_back)}<i>${sent} of ${all}</i></div></div>`; }).join("")}
      ${st === "running" ? `<div class="row">${U.btn("Pause", "pause", { perm: "migration.run", key: "go" })}</div>` : st === "paused" ? `<div class="row">${U.btn("Resume", "resume", { perm: "migration.run", cls: "main", key: "go" })}</div>` : ""}</section>`;
  }
  function batchPane() {
    var b = S.mv.batches.find((x) => x.n === S.batch); if (!b) return "";
    var why = S.mv.canRollback(b.n);
    return `<section class="bpane"><h2>Batch ${b.n} <span class="q">${n(b.ids.length, E.ONE[b.obj], b.obj)}</span></h2>${b.failed.map((f) => `<p class="err">${U.rec(b.obj, f.id)} refused by HubSpot: ${esc(f.error)}</p>`).join("")}
      ${b.retried ? "<p>Sent twice after a rate limit, written once.</p>" : ""}<p class="ids">${b.ids.map((i) => U.rec(b.obj, i)).join(" ")}</p>
      <div class="row">${U.btn("Roll back this batch", "rollback", { perm: "batch.rollback", data: { n: b.n }, off: why || "", key: "rb" })}${why && !b.rolled_back ? `<span class="why">${esc(why)} <a href="#watch/history">Use History</a> for a part of the data.</span>` : ""}</div></section>`;
  }
  function arrived() {
    if (S.mv.state() !== "done") return "";
    var r = S.mv.reconcile(), left = []; 
    E.ORDER.forEach((o) => S.mv.rows()[o].forEach((x) => { if (x.status === "error") left.push([o, x.id, x.problems.find((p) => p.level === "error").text]); })); 
    S.mv.batches.forEach((b) => { if (!b.rolled_back) b.failed.forEach((f) => left.push([b.obj, f.id, "Refused by HubSpot: " + f.error])); }); S.left = left;
    var later = S.mv.events.some((e) => e.cause !== "load" && e.cause !== "match");
    return `<section class="arr"><h2>Compared with the rehearsal</h2><table class="data"><thead><tr><th></th><th class="num">Expected</th><th class="num">In HubSpot</th><th class="num">Updated, not doubled</th><th>Missing</th><th>${later ? "Changed since" : "Different"}</th></tr></thead><tbody>${E.ORDER.map((o) => { var x = r[o]; return `<tr><th scope="row">${U.OBJ[o]}</th><td class="num">${x.expected}</td><td class="num">${x.in_hubspot}</td><td class="num">${x.updated_existing}</td><td>${x.missing.length > 6 ? x.missing.length + " records" : x.missing.map((i) => U.rec(o, i)).join(" ") || "None"}</td><td>${x.differ.length > 6 ? x.differ.length + " records" : x.differ.map((i) => U.rec(o, i)).join(" ") || "None"}</td></tr>`; }).join("")}</tbody></table>
      ${left.length ? `<h3>Left behind</h3><table class="data"><tbody>${left.map((x) => `<tr><td>${U.rec(x[0], x[1])}</td><td>${esc(x[2])}</td></tr>`).join("")}</tbody></table>` : ""}
      <div class="row"><a class="btn main" href="#watch">Go to Watch</a>${left.length ? U.btn("Download left behind", "leftcsv", { perm: "export" }) : ""}</div></section>`;
  }
  U.views.move = () => (S.mv.state() ? "" : ready()) + lanes() + batchPane() + arrived();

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
  U.start = () => { S.mv.start(S.user, S.m, S.ex, S.decisions, SIZE); S.batch = null; };
  Object.assign(U.acts, {
    sign: () => { if (S.blocks.length || S.clash.length) return; U.change("mapping.signoff", "Version " + S.version + " signed off", () => { S.approval = { by: S.user, version: S.version }; }); },
    load: () => { if (checks().some((c) => !c.ok)) return; if (U.act("migration.run", "Load started", U.start)) sail(); },
    pause: () => U.act("migration.run", "Load paused", () => (S.mv.run.state = "paused")),
    resume: () => { if (U.act("migration.run", "Load resumed", () => (S.mv.run.state = "running"))) sail(); },
    batch: (d) => { S.batch = S.batch === +d.n ? null : +d.n; U.render(); },
    rollback: (d) => { glide(() => U.act("batch.rollback", "Batch " + d.n + " rolled back", () => S.mv.rollback(S.user, +d.n))); },
    leftcsv: () => U.download("ferry-left-behind.csv", ["object", "record", "why"], S.left),
  });
  U.inputs.accept = (el) => U.change("migration.run", el.checked ? "Failing records will be left behind" : "Failing records stop the load", () => { S.accept = el.checked; }, true);
  U.checks = checks;
})();
