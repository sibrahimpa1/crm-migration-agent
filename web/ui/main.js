/* The sidebar, the routes, the demo at a later point, and the keyboard. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, E = U.E, esc = U.esc, n = U.n, $ = U.$;
  function stops() {
    var st = S.mv.state(), mv = S.mv, todo = S.openMatches.length + S.openDup.length, next = st === "running" || st === "paused" ? mv.next() : null;
    var open = mv.drifts.filter((d) => d.status === "open").length + (mv.delta || []).filter((d) => d.status === "needs a decision").length;
    /* view, label, icon, how many wait, what the number means, done */
    return [["map", "Map", "waypoints", S.blocks.length, "to fix", !S.blocks.length], ["rehearse", "Rehearse", "flask-conical", st ? 0 : todo, "to decide", !!st || !S.blocks.length && !todo],
      ["move", "Move", "ship", next ? next.n - mv.run.first + 1 + "/" + mv.run.chunks.length : 0, "batches", st === "done"], ["watch", "Watch", "radar", open, "to decide", st === "done" && !!mv.baseline && !open]];
  }
  U.shell = function () {
    var s = stops(), u = D.svc.users[S.user], done = 0; while (done < 4 && s[done][5]) done++;
    var link = (v, label, icon, extra) => `<a href="#${v === "map" ? "map/companies" : v}" id="nav-${v}"${S.view === v ? ' aria-current="page"' : ""}>${U.tile(icon)}${label}${extra}</a>`;
    $("#nav").innerHTML = link("overview", "Overview", "layout-dashboard", "") + link("value", "Value", "euro", "") + s.map((x, i) => link(x[0], x[1], x[2], x[3] ? `<span class="count${x[0] === "map" ? " bad" : ""}" title="${x[3]} ${x[4]}">${x[3]}</span>` : i < done ? `<span class="count good" title="Done">${U.icon("check")}</span>` : "")).join("");
    $("#mark").innerHTML = U.icon("ship"); $("#trip").innerHTML = `<p>Zoho CRM${U.icon("arrow-right")}HubSpot</p><div class="segs" role="img" aria-label="${done} of 4 steps done">${s.map((x, i) => `<i class="${i < done ? "on" : ""}"></i>`).join("")}</div><small>${done} of 4 steps done</small>`;
    $("#who").innerHTML = `${U.avatar(S.user)}<span><b>${esc(u.name)}</b><small>${esc(u.role)}</small></span>${U.icon("chevrons-up-down")}`; $("#who").setAttribute("aria-label", u.name + ", " + u.role + ". Switch person");
    $("#set").innerHTML = U.icon("settings"); if (S.view === "settings") $("#set").setAttribute("aria-current", "page"); else $("#set").removeAttribute("aria-current");
    document.title = { overview: "Overview", value: "Value", map: "Map", rehearse: "Rehearse", move: "Move", watch: "Watch", settings: "Settings" }[S.view] + " | Ferry";
  };

  /* ---- the demo at a later point, for links and the demo menu */
  var fresh = () => { Object.assign(S, { m: U.clone(D.sample), decisions: {}, clean: [], approval: null, accept: false, undo: [], redo: [], sel: null, draft: {}, batch: null }); S.mv.reset(); S.mv.run = null; S.hist.to = null; S.val.side = "all"; S.val.pick = null; };
  function prep(to) {
    var user = S.user, order = ["start", "fixed", "signed", "loaded", "cutover"], k = order.indexOf(to); fresh(); U.compute();
    if (k >= 1) {
      D.fixed.forEach((c) => E.edit(S.m, c)); S.m.approved_owners = { z4: "104", z5: "105" }; S.m.owners.z4 = "104"; S.m.owners.z5 = "105";
      D.cleanup.default.forEach((r, i) => S.clean.push({ n: i + 1, rule: r, changes: D.cleanup.changes.filter((c) => c.rule === r) }));
    }
    if (k >= 2) { [["C003", "C004", "merge"], ["C012", "C013", "merge"], ["C063", "C064", "separate"]].forEach((p) => E.edit(S.m, { do: "pair", a: p[0], b: p[1], as: p[2] })); S.decisions = { A030: "separate", C031: "merge", C051: "separate" }; S.accept = true; }
    U.compute(); if (k >= 2) S.approval = { by: "omar", version: S.version };
    if (k >= 3) { S.user = "nina"; U.start(); while (S.mv.run.state === "running") S.mv.step(); S.user = user; }
    if (k >= 4) { U.delta(); U.meanwhile(); S.mv.watch(); }
    U.compute();
  }

  /* ---- routes, the old ones included */
  var OLD = { sources: "settings/sources", stages: "map/stages", owners: "map/owners", clean: "rehearse/clean", rehearsal: "rehearse", matches: "rehearse/matches", signoff: "move", load: "move", cutover: "watch", evals: "settings/checks", admin: "settings/activity" };
  var NEEDS = { signoff: "fixed", load: "loaded", cutover: "cutover", watch: "cutover" };
  function route(first) {
    var raw = location.hash.slice(1); try { raw = decodeURIComponent(raw); } catch (e) { raw = ""; }
    var h = raw.split("?"), p = h[0].split("/"), q = {}; (h[1] || "").split("&").forEach((x) => { var kv = x.split("="); if (kv[0]) q[kv[0]] = kv[1] || "1"; });
    if (q.as && D.svc.users[q.as]) S.user = q.as;
    if (q.prep || (first && NEEDS[p[0]])) prep(q.prep || NEEDS[p[0]]);
    if (OLD[p[0]]) { p = OLD[p[0]].split("/"); history.replaceState(null, "", "#" + p.join("/")); }
    if (!U.views[p[0]]) p = ["overview"];
    var was = S.view + "/" + (S.path[0] || ""); S.view = p[0]; S.path = p.slice(1).filter(Boolean);
    if (S.view === "map" && !["companies", "contacts", "deals", "stages", "owners"].includes(S.path[0])) S.path = ["companies"];
    if (S.view === "map" && S.path[1]) { U.pickField(S.path[0], S.path[1]); history.replaceState(null, "", "#map/" + S.path[0]); } else if (was !== S.view + "/" + (S.path[0] || "")) { S.sel = null; S.draft = {}; }
    if ($("#drawer").open) $("#drawer").close();
    U.render(); if (!first && was.split("/")[0] !== S.view) scrollTo(0, 0);
    else if (!first && S.view === "rehearse" && innerWidth <= 760) $(".pane").scrollIntoView({ block: "start" });   // on a phone the list is above what it opens
  }

  /* ---- menus */
  Object.assign(U.acts, {
    skip: () => $("#view").focus(),
    undo: () => U.back(S.undo, S.redo), redo: () => U.back(S.redo, S.undo),
    record: (d) => U.record(d.obj, d.id),
    close: () => $("#drawer").close(),
    who: (d, el) => U.pop(el, `<ul class="menu">${Object.keys(D.svc.users).map((u) => `<li><button type="button" data-act="as" data-user="${u}"${u === S.user ? ' aria-current="true"' : ""}>${U.avatar(u)}<span>${esc(D.svc.users[u].name)}<small>${esc(D.svc.users[u].role)}</small></span></button></li>`).join("")}</ul>`),
    as: (d) => { S.user = d.user; U.render(); },
    demo: (d, el) => U.pop(el, `<div class="about"><p>${esc(D.company)} is made up, its records are generated, and both CRMs are mocked.</p><a href="https://github.com/sibrahimpa1/crm-migration-agent">Source on GitHub</a><h3>Start from</h3><ul class="menu">${[["start", "The first mapping"], ["signed", "Ready to load"], ["loaded", "Loaded"], ["cutover", "Both systems in use"]].map((x) => `<li><button type="button" data-act="prep" data-to="${x[0]}">${x[1]}</button></li>`).join("")}</ul></div>`),
    prep: (d) => { prep(d.to); var go = d.go || { start: "map/companies", signed: "move", loaded: "move", cutover: "watch" }[d.to]; if (location.hash === "#" + go) U.render(); else location.hash = go; U.toast({ start: "Back at the first mapping", signed: "Ready to load", loaded: "Loaded", cutover: "Both systems in use" }[d.to]); },
  });
  document.addEventListener("click", (e) => {
    var b = e.target.closest("[data-act]"); if (!b) { if (!e.target.closest("#pop")) U.unpop(); if (e.target.id === "drawer") $("#drawer").close(); return; }
    if (b.getAttribute("aria-disabled") === "true") return U.toast(b.title);
    if (!["who", "demo"].includes(b.dataset.act)) U.unpop(); U.acts[b.dataset.act](b.dataset, b);
  });
  document.addEventListener("change", (e) => { var f = e.target.dataset && U.inputs[e.target.dataset.in]; if (f) f(e.target); });
  document.addEventListener("keydown", (e) => {
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
    if (e.key === "Escape") { if (!$("#pop").hidden) return U.unpop(true); if (!typing && !$("#drawer").open && S.view === "map" && S.sel) U.acts.unpick(); return; }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z" && !typing && !$("#drawer").open) { e.preventDefault(); U.acts[e.shiftKey ? "redo" : "undo"](); }
  });
  U.after.push(() => { var a = $(".seg [aria-current]"); if (a) a.parentNode.scrollLeft = a.offsetLeft - a.parentNode.offsetLeft - (a.parentNode.clientWidth - a.offsetWidth) / 2; });
  addEventListener("hashchange", () => route(false));
  U.compute(); route(true);
})();
