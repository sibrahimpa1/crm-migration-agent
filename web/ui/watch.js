/* Watch: while both systems are in use. What changed on either side and who decides, and History, where part
   of HubSpot can be put back to any moment. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, E = U.E, esc = U.esc, n = U.n;
  var H = S.hist = { objects: E.ORDER.slice(), owner: "", records: "", people: "keep", linked: false, to: null, n: 60 };

  /* ---- one row per thing that happened, on the side it happened */
  function rows() {
    var out = [], mv = S.mv, W = { "needs a decision": "Decide", "kept source": "Zoho kept", "kept hubspot": "HubSpot kept" };
    (mv.delta || []).forEach((i) => {
      var o = { at: i.at || i.source_at, key: i.key, obj: i.obj, id: i.id };
      if (i.kind === "conflict") out.push(Object.assign(o, { open: i.status === "needs a decision", kind: "conflict", prop: i.prop, left: [i.source, i.source_by, i.source_at], right: [i.hubspot, i.hub_by, i.hub_at], result: W[i.status] }));
      else if (i.kind === "update") out.push(Object.assign(o, { prop: i.prop, left: [i.value, i.by, i.at], result: i.status === "applied" ? "Carried over" : "Not in HubSpot" }));
      else if (i.kind === "create") out.push(Object.assign(o, { left: ["New " + E.ONE[i.obj] + ", " + U.nameOf(i.obj, i.props), i.by, i.at], result: "Carried over" }));
      else if (i.kind === "kept") out.push(Object.assign(o, { prop: i.prop, right: [i.value, i.by, i.at], result: "HubSpot kept" }));
      else out.push(Object.assign(o, { right: ["New " + E.ONE[i.obj] + ", " + (U.nameOf(i.obj, i.props) || i.id), i.via, i.at], result: i.status === "refused" ? "Zoho refused it" : "Written to Zoho", bad: i.status === "refused" && i.problems.find((p) => p.includes("can't be written back")), plain: true }));
    });
    mv.edits.filter((e) => e.via === "webhook" && e.status !== "conflict").forEach((e) => { var f = Object.keys(e.changes)[0]; out.push({ at: e.at, key: e.key, obj: e.obj, id: e.id, prop: f, left: [e.changes[f], e.by, e.at], result: e.status === "synced" ? "Carried over" : e.status === "refused" ? "HubSpot would refuse it" : e.status === "received" ? "Waiting" : "Superseded", bad: e.refused && Object.values(e.refused).join(" ") }); });
    mv.drifts.forEach((d) => { var gone = d.kind === "deleted in source";
      out.push({ at: "2026-12-04T09:00", key: d.key, obj: d.obj, id: d.id, prop: d.prop, kind: "drift", open: d.status === "open", actions: d.actions, left: [gone ? "Deleted" : d.kind === "missing" ? "Exists" : d.source], right: [gone ? d.hubspot : d.kind === "missing" ? "Missing" : d.hubspot], result: { sync: "Carried over", archive: "Archived", accept: "Left as it is" }[d.decided] }); });
    return out.sort((a, b) => !!b.open - !!a.open || (a.at < b.at ? 1 : -1));
  }
  var side = (x, p, hub) => !x ? "" : `<b>${hub || p === "amount" || !D.pipeline.stages[x[0]] ? U.val(p, x[0]) : esc(D.pipeline.stages[x[0]].label)}</b>${x[1] ? `<small>${esc(/@/.test(x[1]) || /\./.test(x[1]) ? U.person(x[1]) : x[1])}, ${U.when(x[2])}</small>` : ""}`;
  function decide(r) {
    var b = (label, a, cls) => U.btn(label, r.kind, { perm: r.kind === "drift" ? "drift.decide" : "conflicts.decide", data: { key: r.key, as: a }, cls: "sm " + (cls || ""), key: a + r.key });
    if (r.kind === "conflict") return b("Keep Zoho", "source") + b("Keep HubSpot", "hubspot");
    return r.actions.map((a) => b({ sync: "Carry over", archive: "Archive in HubSpot", accept: "Leave as it is" }[a], a, a === "accept" ? "ghost" : "")).join("");
  }
  function changes() {
    var mv = S.mv, list = rows(), waiting = !mv.delta, open = list.filter((r) => r.open).length, count = (t) => list.filter((r) => r.result === t).length;
    var zc = D.move.changes.length + D.move.created.length, hc = D.move.hub_edits.length + D.move.hub_created.length;
    if (waiting && !list.length) return `<section class="card">${`<div class="empty">${U.tile("refresh-cw", "to")}<h2>${n(zc, "change")} in Zoho, ${hc} in HubSpot</h2><p>Made since the export, not carried over yet</p><div class="row">${U.btn("Carry over changes", "delta", { perm: "cutover.run", cls: "primary", key: "go", icon: "refresh-cw" })}</div></div>`}</section>`;
    var tone = (r) => r.bad || r.result === "Not in HubSpot" ? "bad" : /Superseded|Left as/.test(r.result) ? "" : /kept/.test(r.result) ? "accent" : "good";
    var kpi = (l, v, c) => `<div class="card kpi"><div class="label"><i class="dot" style="--c:${c}"></i>${l}</div><div class="value">${v}</div></div>`;
    return `<div class="grid g4">${kpi("To decide", open, "var(--a2)")}${kpi("Carried over", count("Carried over"), "var(--good)")}${kpi("Written to Zoho", count("Written to Zoho"), "var(--a1)")}${kpi("People’s edits kept", count("HubSpot kept"), "#8f9bea")}</div>
      <section class="card flush moves"><div class="card-head">${U.chip("git-compare-arrows", "Changes on both sides")}<div class="end">${mv.baseline ? open ? U.badge(open + " to decide", "warn") : U.badge("In step", "good", "check") : U.badge("Not compared yet")}</div></div>
      ${list.map((r) => { var one = r.left && !r.right || r.right && !r.left, back = r.right && !r.left && /Zoho/.test(r.result || "");
        return `<div class="mv${r.open ? " open" : ""}"><div class="what"><b>${r.plain ? esc(r.id) : U.rec(r.obj, r.id)}</b><span class="sub">${esc(r.prop || E.ONE[r.obj])}</span></div><div class="val l${r.left ? "" : " nil"}">${side(r.left, r.prop)}</div>${U.icon(one ? back ? "arrow-left" : r.left ? "arrow-right" : "minus" : "git-compare-arrows")}<div class="val r${r.right ? "" : " nil"}">${side(r.right, r.prop, true)}</div>
          <div class="act">${r.open ? decide(r) : `<span>${U.badge(r.result, tone(r))}${r.bad ? `<span class="sub">${esc(r.bad)}</span>` : ""}</span>`}</div></div>`; }).join("")}</section>`;
  }

  /* ---- history */
  function moments() {
    var out = [], last = null, NAME = { match: () => "Matched to records HubSpot had", load: (e) => "Batch " + e.ref.split(":")[1] + ", " + e.obj, delta: () => "Changes carried over", conflict: () => "Conflict decided", notification: () => "Change from Zoho", drift: () => "Difference settled",
      rollback: (e) => "Batch " + e.ref.split(":")[1] + " rolled back", restore: () => "Put back", hubspot: (e) => U.person(e.actor) + " edited HubSpot" };
    S.mv.events.forEach((e) => { var k = e.cause + (["load", "rollback", "restore"].includes(e.cause) ? e.ref : e.cause === "hubspot" ? e.actor : ""); if (!last || last.k !== k) out.push(last = { k: k, from: e.seq, name: NAME[e.cause](e), at: e.cause === "hubspot" ? e.ref.slice(0, e.ref.lastIndexOf(":")) : e.at, by: e.actor, e: [], cause: e.cause }); last.to = e.seq; last.e.push(e); });
    return out.reverse();
  }
  var scope = () => { var r = H.records.split(/[\s,]+/).filter(Boolean).map((x) => x.toUpperCase()); return { objects: H.objects.length < 3 ? H.objects : null, owner: H.owner || null, records: r.length ? r : null }; };
  function history() {
    var ms = moments(), max = S.mv.events.length; if (H.to == null || H.to > max) H.to = (ms[ms.findIndex((m) => m.cause === "load" || m.cause === "restore")] || { to: max }).to;
    var p = H.objects.length ? S.mv.restorePlan(H.to, scope(), H.people, H.linked) : { actions: [], kept: [], broken: [] }; H.plan = p;
    var c = (d) => p.actions.filter((a) => a.do === d).length, VERB = { archive: "Archive", restore: "Restore", create: "Create again" };
    var bits = [["archive", "archived"], ["restore", "restored"], ["create", "created again"]].filter((x) => c(x[0])).map((x) => U.badge(c(x[0]) + " " + x[1], x[0] === "archive" ? "warn" : "accent")).join("");
    return `<div class="hist"><section class="card flush tl"><div class="card-head">${U.chip("history", "Go back to just after")}</div><ol data-scroll="tl">${ms.map((m) => `<li class="${m.to > H.to ? "after" : ""}"><label><input type="radio" name="to" id="to-${m.to}" data-in="to" value="${m.to}"${m.to === H.to ? " checked" : ""}><span><b>${esc(m.name)}</b><small>${U.when(m.at)}, ${n(m.e.length, "record")}</small></span></label></li>`).join("")}<li><label><input type="radio" name="to" id="to-0" data-in="to" value="0"${H.to === 0 ? " checked" : ""}><span><b>Before the move</b></span></label></li></ol></section>
      <section class="card flush pane"><div class="card-head">${U.chip("undo-2", "What to put back")}</div><div class="body scope"><fieldset><legend>Objects</legend>${E.ORDER.map((o) => `<label class="ck"><input type="checkbox" id="ho-${o}" data-in="hobj" value="${o}"${H.objects.includes(o) ? " checked" : ""}> ${U.OBJ[o]}</label>`).join("")}</fieldset>
        <label class="f"><span>Owner</span><select id="howner" data-in="howner">${U.options(Object.keys(D.hubOwners).map((k) => [k, U.hubUser(k)]), H.owner, "Everyone")}</select></label>
        <label class="f"><span>Records</span><input id="hrec" data-in="hrec" type="text" value="${esc(H.records)}" placeholder="All, or C010, D007" autocomplete="off"></label>
        <label class="f"><span>Later edits by people</span><select id="hpeople" data-in="hpeople">${U.options([["keep", "Keep them"], ["undo", "Undo them too"]], H.people)}</select></label></div>
      <div class="sumup"><div class="bits">${p.actions.length ? bits : U.badge("Nothing to put back in this selection")}${p.kept.length ? U.badge(p.kept.length + " kept as people left " + (p.kept.length === 1 ? "it" : "them"), "good") : ""}</div>
        ${p.broken.length || H.linked ? `<label class="ck ${p.broken.length ? "bad" : ""}"><input type="checkbox" id="hlinked" data-in="hlinked"${H.linked ? " checked" : ""}> ${p.broken.length ? n(p.broken.length, "record") + " would link to an archived company. Put those back too" : "Also put back records linked to archived companies"}</label>` : ""}
        <div class="row">${U.btn(p.actions.length ? "Put back " + n(p.actions.length, "record") : "Put back", "restore", { perm: "batch.rollback", cls: "primary", key: "go", icon: "undo-2", off: !p.actions.length ? "Nothing to put back" : p.broken.length ? "Include the linked records first" : "" })}</div></div>
      ${p.actions.length || p.kept.length ? `<div class="scrollx"><table class="data"><thead><tr><th>Record</th><th>What</th><th>Property</th><th>Now</th><th>After</th></tr></thead><tbody>
        ${p.kept.map((k) => `<tr><td>${U.rec(k.obj, k.id)}</td><td>${U.badge("Keep", "good")}<span class="sub">${esc(U.person(k.by))}</span></td><td>${esc(k.prop)}</td><td>${U.val(k.prop, k.value)}</td><td>${U.val(k.prop, k.value)}</td></tr>`).join("")}
        ${p.actions.slice(0, H.n).map((a) => { var ps = Object.keys(a.changes), show = a.do === "restore" ? ps.slice(0, 4) : ps.filter((q) => ["name", "email", "dealname"].includes(q)).slice(0, 1); if (!show.length) show = ps.slice(0, 1);
          return show.map((q, i) => `<tr>${i ? "<td></td><td></td>" : `<td>${U.rec(a.obj, a.id)}</td><td>${U.badge(VERB[a.do], a.do === "archive" ? "warn" : "accent")}</td>`}<td>${esc(q)}${i === 3 && ps.length > 4 ? ` and ${ps.length - 4} more` : ""}</td><td>${U.val(q, a.changes[q][0])}</td><td>${U.val(q, a.changes[q][1])}</td></tr>`).join(""); }).join("")}</tbody></table></div>${p.actions.length > H.n ? `<div class="card-foot">${U.btn("Show all " + p.actions.length, "hall", { cls: "ghost sm" })}</div>` : ""}` : ""}</section></div>`;
  }
  U.views.watch = function () {
    var t = S.path[0] === "history" ? "history" : "changes", st = S.mv.state();
    var blank = !S.mv.events.length || (st !== "done" && t === "changes");
    var top = U.head("Watch", t === "history" ? "Put any part of HubSpot back to an earlier moment" : "While both systems are in use", `<nav class="seg" aria-label="Watch"><a href="#watch"${t === "changes" ? ' aria-current="page"' : ""}>Changes</a><a href="#watch/history"${t === "history" ? ' aria-current="page"' : ""}>History</a></nav>${!blank && t === "changes" && S.mv.delta ? U.btn("Compare both systems", "compare", { perm: "watch.run", cls: "primary", key: "go", icon: "git-compare-arrows" }) : ""}`);
    if (blank) return top + `<section class="card"><div class="empty">${U.tile("radar", "to")}<h2>${st ? "The load is still running" : "Nothing loaded yet"}</h2><p>${st ? "" : "Changes on both sides show up here after the load"}</p><div class="row"><a class="btn primary" href="#move">Go to Move${U.icon("arrow-right")}</a>${st ? "" : U.btn("Load the demo now", "prep", { data: { to: "loaded", go: "watch" } })}</div></div></section>`;
    return top + (t === "history" ? history() : changes());
  };

  /* The demo's parallel run: what people do in both systems while Ferry watches. */
  function delta() { U.tick(Math.max(U.now(), Date.UTC(2026, 11, 3, 18, 0) / 1000)); S.mv.hubspotChanged(D.move.hub_edits); S.mv.runDelta(); S.mv.watch(); }
  function meanwhile() { if (S.mv.edits.length) return; U.tick(Date.UTC(2026, 11, 4, 9, 0) / 1000); D.move.events.forEach((e) => S.mv.notify(Object.assign({}, e, { at: e.at.replace("12-02", "12-04") }))); D.move.silent.forEach((i) => S.mv.silent(Object.assign({}, i, { at: i.at.replace("12-02", "12-04") }))); }
  U.delta = delta; U.meanwhile = meanwhile;
  Object.assign(U.acts, {
    delta: () => U.act("cutover.run", "Changes carried over", delta),
    compare: () => { var r; if (U.act("watch.run", "Compared both systems", () => { meanwhile(); if (!S.mv.baseline) S.mv.watch(); r = S.mv.watch(); })) U.toast(r.fresh ? n(r.fresh, "new difference") : "No new differences"); },
    conflict: (d) => U.act("conflicts.decide", d.as === "source" ? "Zoho kept" : "HubSpot kept", () => S.mv.decideConflict(d.key, d.as)),
    drift: (d) => U.act("drift.decide", { sync: "Carried over", archive: "Archived in HubSpot", accept: "Left as it is" }[d.as], () => S.mv.decideDrift(S.user, d.key, d.as)),
    hall: () => { H.n = 1e4; U.render(); },
    restore: () => { var p = H.plan, last = S.mv.events.length; if (!p.actions.length || p.broken.length) return; if (U.act("batch.rollback", n(p.actions.length, "record") + " put back", () => S.mv.restore(S.user, p))) { H.linked = false;
      U.toast(n(p.actions.length, "record") + " put back", "", "unrestore", () => { var ids = p.actions.map((a) => a.id), q = S.mv.restorePlan(last, { records: ids }, "undo", false); U.act("batch.rollback", "Undone", () => S.mv.restore(S.user, q)); }); } },
    unrestore: () => { U.$("#toast").className = ""; U.toast.run && U.toast.run(); },
  });
  var set = (k, f) => (el) => { H[k] = f(el); H.n = 60; U.render(); };
  Object.assign(U.inputs, { to: set("to", (el) => +el.value), howner: set("owner", (el) => el.value), hrec: set("records", (el) => el.value), hpeople: set("people", (el) => el.value), hlinked: set("linked", (el) => el.checked),
    hobj: set("objects", (el) => E.ORDER.filter((o) => (o === el.value ? el.checked : H.objects.includes(o)))) });
})();
