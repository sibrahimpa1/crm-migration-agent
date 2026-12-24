/* Watch: while both systems are in use. What changed on either side and who decides, and History, where part
   of HubSpot can be put back to any moment. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, E = U.E, esc = U.esc, n = U.n;
  var H = S.hist = { objects: E.ORDER.slice(), owner: "", records: "", people: "keep", linked: false, to: null, n: 60 };

  /* ---- the two banks: one row per thing that happened, on the side it happened */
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
    mv.edits.filter((e) => e.via === "webhook" && e.status !== "conflict").forEach((e) => { var f = Object.keys(e.changes)[0]; out.push({ at: e.at, key: e.key, obj: e.obj, id: e.id, prop: f, left: [e.changes[f], e.by, e.at], result: e.status === "synced" ? "Carried over" : "Superseded" }); });
    mv.drifts.forEach((d) => { var gone = d.kind === "deleted in source";
      out.push({ at: "2026-12-04T09:00", key: d.key, obj: d.obj, id: d.id, prop: d.prop, kind: "drift", open: d.status === "open", actions: d.actions, left: [gone ? "Deleted" : d.kind === "missing" ? "Exists" : d.source], right: [gone ? d.hubspot : d.kind === "missing" ? "Missing" : d.hubspot], result: { sync: "Carried over", archive: "Archived", accept: "Left as it is" }[d.decided] }); });
    return out.sort((a, b) => !!b.open - !!a.open || (a.at < b.at ? 1 : -1));
  }
  var side = (x, p, hub) => !x ? "" : `<b>${hub || p === "amount" || !D.pipeline.stages[x[0]] ? U.val(p, x[0]) : esc(D.pipeline.stages[x[0]].label)}</b>${x[1] ? `<span>${esc(/@/.test(x[1]) || /\./.test(x[1]) ? U.person(x[1]) : x[1])}, ${U.when(x[2])}</span>` : ""}`;
  function decide(r) {
    var b = (label, a, cls) => U.btn(label, r.kind, { perm: r.kind === "drift" ? "drift.decide" : "conflicts.decide", data: { key: r.key, as: a }, cls: "small " + (cls || ""), key: a + r.key });
    if (r.kind === "conflict") return b("Keep Zoho", "source") + b("Keep HubSpot", "hubspot");
    return r.actions.map((a) => b({ sync: "Carry over", archive: "Archive in HubSpot", accept: "Leave as it is" }[a], a, a === "accept" ? "quiet" : "")).join("");
  }
  function changes() {
    var mv = S.mv, list = rows(), open = list.filter((r) => r.open).length, waiting = !mv.delta;
    return `<div class="row top">${waiting ? U.btn("Carry over changes since the export", "delta", { perm: "cutover.run", cls: "main", key: "go" }) : U.btn("Compare both systems", "compare", { perm: "watch.run", cls: open ? "" : "main", key: "go" })}
        ${waiting ? "" : `<span class="why">${mv.baseline ? open ? open + " to decide" : "No open differences" : "Not compared yet"}</span>`}</div>
      ${list.length ? `<div class="banks"><div class="bh"><b>Zoho CRM</b><b></b><b>HubSpot</b></div>${list.map((r) => `<div class="bk${r.open ? " open" : ""}"><div class="bl">${side(r.left, r.prop)}</div><div class="bm"><div>${r.plain ? esc(r.id) : U.rec(r.obj, r.id)} ${esc(r.prop || "")}</div>${r.open ? `<div class="row">${decide(r)}</div>` : `<div class="res${r.bad ? " bad" : ""}">${r.left && !r.right ? "→ " : r.right && !r.left && /Zoho/.test(r.result) ? "← " : ""}${esc(r.result)}</div>`}${r.bad ? `<small>${esc(r.bad)}</small>` : ""}</div><div class="br">${side(r.right, r.prop, true)}</div></div>`).join("")}</div>` : `<div class="empty"><p>${n(D.move.changes.length + D.move.created.length, "change")} in Zoho and ${D.move.hub_edits.length + D.move.hub_created.length} in HubSpot since the export</p></div>`}`;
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
    var bits = [["archive", "archived"], ["restore", "restored"], ["create", "created again"]].filter((x) => c(x[0])).map((x) => `<b>${c(x[0])}</b> ${x[1]}`).join(", ");
    return `<div class="hist"><section class="tl"><h2>Go back to just after</h2><ol data-scroll="tl">${ms.map((m) => `<li class="${m.to > H.to ? "after" : ""}"><label><input type="radio" name="to" id="to-${m.to}" data-in="to" value="${m.to}"${m.to === H.to ? " checked" : ""}><span><b>${esc(m.name)}</b><small>${U.when(m.at)}, ${n(m.e.length, "record")}</small></span></label></li>`).join("")}<li class="${H.to > 0 ? "" : ""}"><label><input type="radio" name="to" id="to-0" data-in="to" value="0"${H.to === 0 ? " checked" : ""}><span><b>Before the move</b></span></label></li></ol></section>
      <section class="plan"><h2>What to put back</h2><div class="scope"><fieldset><legend>Objects</legend>${E.ORDER.map((o) => `<label class="ck"><input type="checkbox" id="ho-${o}" data-in="hobj" value="${o}"${H.objects.includes(o) ? " checked" : ""}> ${U.OBJ[o]}</label>`).join("")}</fieldset>
        <label class="f"><span>Owner</span><select id="howner" data-in="howner">${U.options(Object.keys(D.hubOwners).map((k) => [k, U.hubUser(k)]), H.owner, "Everyone")}</select></label>
        <label class="f"><span>Records</span><input id="hrec" data-in="hrec" type="text" value="${esc(H.records)}" placeholder="All, or C010, D007" autocomplete="off"></label>
        <label class="f"><span>Later edits by people</span><select id="hpeople" data-in="hpeople">${U.options([["keep", "Keep them"], ["undo", "Undo them too"]], H.people)}</select></label></div>
      <div class="sumup"><p>${p.actions.length ? bits : "Nothing to put back in this selection"}${p.kept.length ? `, <b>${p.kept.length}</b> kept as people left ${p.kept.length === 1 ? "it" : "them"}` : ""}</p>
        ${p.broken.length || H.linked ? `<label class="ck ${p.broken.length ? "bad" : ""}"><input type="checkbox" id="hlinked" data-in="hlinked"${H.linked ? " checked" : ""}> ${p.broken.length ? n(p.broken.length, "record") + " would link to an archived company. Put those back too" : "Also put back records linked to archived companies"}</label>` : ""}
        <div class="row">${U.btn(p.actions.length ? "Put back " + n(p.actions.length, "record") : "Put back", "restore", { perm: "batch.rollback", cls: "main", key: "go", off: !p.actions.length ? "Nothing to put back" : p.broken.length ? "Include the linked records first" : "" })}</div></div>
      ${p.actions.length || p.kept.length ? `<div class="scrollx"><table class="data"><thead><tr><th>Record</th><th>What</th><th>Property</th><th>Now</th><th>After</th></tr></thead><tbody>
        ${p.kept.map((k) => `<tr><td>${U.rec(k.obj, k.id)}</td><td>Keep, ${esc(U.person(k.by))}</td><td>${esc(k.prop)}</td><td>${U.val(k.prop, k.value)}</td><td>${U.val(k.prop, k.value)}</td></tr>`).join("")}
        ${p.actions.slice(0, H.n).map((a) => { var ps = Object.keys(a.changes), show = a.do === "restore" ? ps.slice(0, 4) : ps.filter((q) => ["name", "email", "dealname"].includes(q)).slice(0, 1); if (!show.length) show = ps.slice(0, 1);
          return show.map((q, i) => `<tr>${i ? "<td></td><td></td>" : `<td>${U.rec(a.obj, a.id)}</td><td>${VERB[a.do]}</td>`}<td>${esc(q)}${i === 3 && ps.length > 4 ? ` and ${ps.length - 4} more` : ""}</td><td>${U.val(q, a.changes[q][0])}</td><td>${U.val(q, a.changes[q][1])}</td></tr>`).join(""); }).join("")}</tbody></table></div>${p.actions.length > H.n ? U.btn("Show all " + p.actions.length, "hall", { cls: "quiet" }) : ""}` : ""}</section></div>`;
  }
  U.views.watch = function () {
    var t = S.path[0] === "history" ? "history" : "changes", st = S.mv.state();
    if (!S.mv.events.length || (st !== "done" && t === "changes")) return `<div class="empty"><h2>${st ? "The load is still running" : "Nothing loaded yet"}</h2><p>${st ? "" : "Changes on both sides show up here after the load."}</p><div class="row"><a class="btn main" href="#move">Go to Move</a>${st ? "" : U.btn("Load the demo now", "prep", { data: { to: "loaded", go: "watch" }, cls: "quiet" })}</div></div>`;
    return `<div class="bar"><nav class="tabs" aria-label="Watch"><a href="#watch"${t === "changes" ? ' aria-current="page"' : ""}>Changes</a><a href="#watch/history"${t === "history" ? ' aria-current="page"' : ""}>History</a></nav></div>${t === "history" ? history() : changes()}`;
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
