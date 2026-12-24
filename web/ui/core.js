/* The page's state, the one door every change goes through, and the helpers the views share.
   Decisions are made by web/engine.js and web/move.js, the browser copies of the Python. */
var UI = (function () {
  "use strict";
  var D = window.FERRY, E = FerryEngine, F = FerryFormula, MV = FerryMove;
  E.init(D); MV.init(D);
  var clone = (x) => JSON.parse(JSON.stringify(x));
  var clock = Date.UTC(2026, 11, 1, 9, 0) / 1000;
  var S = { user: "nina", m: clone(D.sample), decisions: {}, clean: [], approval: null, accept: false, undo: [], redo: [], log: [], view: "", path: [],
            mv: new MV.Move(() => (clock += 20)), draft: {}, busy: false };
  var OBJ = { companies: "Companies", contacts: "Contacts", deals: "Deals" };

  /* ---- text */
  var esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  var n = (x, one, many) => x + " " + (x === 1 ? one : many || one + "s");
  var cut = (s, k) => { var a = Array.from(String(s)); return a.length > k ? a.slice(0, k - 1).join("") + "…" : String(s); };
  var MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var when = (t) => {
    var d = typeof t === "number" ? new Date(t * 1000) : new Date(t + (t.length < 17 ? ":00Z" : "Z")), p = (x) => ("0" + x).slice(-2);
    return d.getUTCDate() + "\u00a0" + MON[d.getUTCMonth()] + "\u00a0" + p(d.getUTCHours()) + ":" + p(d.getUTCMinutes());
  };
  var person = (u) => {
    if (D.svc.users[u]) return D.svc.users[u].name;
    if (u === "system") return "Ferry";
    if (u === "source") return "Zoho CRM";
    return String(u || "").split("@")[0].split(".").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
  };
  var hubUser = (id) => person(D.hubOwners[id] || id);
  var val = (p, v) => v == null || v === "" ? '<span class="none">empty</span>'
    : p === "hubspot_owner_id" ? esc(hubUser(v)) : p === "dealstage" && D.pipeline.stages[v] ? esc(D.pipeline.stages[v].label)
    : typeof v === "number" ? esc(v.toLocaleString("en-GB", { maximumFractionDigits: 2 })) : esc(cut(v, 90));
  var icon = (k) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${FerryIcons[k]}</svg>`;
  var tile = (k, cls) => `<span class="tile ${cls || ""}">${icon(k)}</span>`;
  var chip = (k, label) => `<h2 class="chip"><span class="ico">${icon(k)}</span>${esc(label)}</h2>`;
  var badge = (label, cls, k) => `<span class="badge ${cls || ""}">${k ? icon(k) : ""}${esc(label)}</span>`;
  var head = (title, say, end) => `<header class="head"><div class="grow"><h1>${esc(title)}</h1>${say ? `<p>${esc(say)}</p>` : ""}</div>${end ? `<div class="end">${end}</div>` : ""}</header>`;
  var ICON = { companies: "building-2", contacts: "user-round", deals: "handshake" };
  var euro = (v) => "€" + Math.round(v).toLocaleString("en-GB");
  var short = (v) => { var a = Math.abs(v); return (v < 0 ? "-" : "") + "€" + (a >= 1e6 ? (a / 1e6).toFixed(2) + "m" : a >= 1e4 ? Math.round(a / 1e3) + "k" : Math.round(a).toLocaleString("en-GB")); };
  var initials = (u) => D.svc.users[u].name.split(" ").map((w) => w[0]).join("").slice(0, 2);
  var avatar = (u) => `<span class="avatar${D.svc.users[u].role === "approver" ? " amber" : ""}" aria-hidden="true">${esc(initials(u))}</span>`;
  var rec = (obj, id, label) => `<button class="rec" data-act="record" data-obj="${obj}" data-id="${esc(id)}">${esc(label || id)}</button>`;
  var nameOf = (obj, p) => obj === "contacts" ? ((p.firstname || "") + " " + (p.lastname || "")).trim() || p.email || "" : p.name || p.dealname || "";

  /* ---- who may do what */
  var may = (perm) => (D.perms[perm] || []).includes(D.svc.users[S.user].role);
  var whoMay = (perm) => Object.keys(D.svc.users).filter((u) => (D.perms[perm] || []).includes(D.svc.users[u].role)).map((u) => D.svc.users[u].name).join(" or ");
  /* A button that explains itself when it can't be used. */
  var btn = (label, act, o) => {
    o = o || {};
    var why = o.perm && !may(o.perm) ? "Only " + whoMay(o.perm) + " can do this" : o.off || "";
    var data = Object.keys(o.data || {}).map((k) => ` data-${k}="${esc(o.data[k])}"`).join("");
    return `<button type="button" class="btn ${o.cls || ""}" data-act="${act}"${data}${o.key ? ` id="${esc(o.key)}"` : ""}${why ? ` aria-disabled="true" title="${esc(why)}"` : o.title ? ` title="${esc(o.title)}"` : ""}>${o.icon ? icon(o.icon) : ""}${esc(label)}${o.next ? icon("arrow-right") : ""}</button>`;
  };
  var options = (list, cur, blank) => (blank != null ? `<option value="">${esc(blank)}</option>` : "") + list.map((o) => { var v = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v[0])}"${v[0] === cur ? " selected" : ""}>${esc(v[1])}</option>`; }).join("");

  /* ---- derived from the state, once per change */
  function applyClean(ex, versions) {
    var out = clone(ex), by = {};
    Object.keys(out).forEach((o) => out[o].forEach((r) => (by[o + r.id] = r)));
    versions.forEach((v) => v.changes.forEach((c) => (by[c.obj + c.id][c.field] = c.after)));
    return out;
  }
  function compute() {
    S.ex = S.clean.length ? applyClean(D.export, S.clean) : D.export;
    S.iss = E.checkMapping(S.m, S.ex); S.blocks = E.blocking(S.iss); S.reh = E.rehearse(S.m, S.ex); S.version = E.version(S.m);
    S.matches = MV.match(S.reh, S.ex, S.decisions); S.openMatches = MV.openReviews(S.matches);
    S.openDup = S.reh.duplicates.filter((g) => g.state === "open"); S.clash = E.pairProblems(S.reh.duplicates);
    S.fails = E.ORDER.reduce((t, o) => t + S.reh.totals[o].error, 0);
    if (S.approval && S.approval.version !== S.version) S.approval = null;
  }
  var snap = () => clone({ m: S.m, decisions: S.decisions, clean: S.clean, approval: S.approval, accept: S.accept });
  function back(from, to) {
    if (!from.length) return;
    var s = from.pop(); to.push({ what: s.what, was: snap() }); Object.assign(S, clone(s.was)); compute(); render();
  }
  function log(what, target) { S.log.unshift({ at: clock, actor: S.user, action: what, target: target || "" }); }
  /* Every decision before the load: checked, logged, and one step of undo. */
  function change(perm, what, fn, quiet) {
    if (!may(perm)) return toast("Only " + whoMay(perm) + " can do this");
    if (["running", "paused"].includes(S.mv.state())) { render(); return toast("A load is running with the signed-off mapping", "bad"); }
    var was = snap(), signed = S.approval;
    try { fn(); } catch (e) { Object.assign(S, was); if (!e.edit && !e.refused) throw e; return toast(e.message, "bad"); }
    S.undo.push({ what: what, was: was }); S.redo = []; compute(); log(what);
    render(); $("#toast").className = ""; if (!quiet) toast(what + (signed && !S.approval ? ". Sign-off withdrawn" : ""), "", "undo");
  }
  var edit = (what, c, quiet) => change("mapping.edit", what, () => [].concat(c).forEach((x) => E.edit(S.m, x)), quiet);
  /* What happens to HubSpot is undone from History, not from here. */
  function act(perm, what, fn) {
    if (!may(perm)) return toast("Only " + whoMay(perm) + " can do this");
    try { fn(); } catch (e) { if (!e.refused) throw e; return toast(e.message, "bad"); }
    log(what); $("#toast").className = ""; render(); return true;
  }

  /* ---- toast, popover, dialog */
  var $ = (q) => document.querySelector(q);
  function toast(text, cls, undo, run) {
    var t = $("#toast"); t.className = "show " + (cls || "");
    t.innerHTML = `<span>${esc(text)}</span>${undo ? `<button type="button" data-act="${undo}">Undo</button>` : ""}`;
    toast.run = run; clearTimeout(toast.t); toast.t = setTimeout(() => (t.className = ""), undo ? 7000 : 4000);
  }
  function pop(anchor, html) {
    var p = $("#pop"), r = anchor.getBoundingClientRect();
    if (!p.hidden && p.owner === anchor) return unpop();
    p.innerHTML = html; p.hidden = false; p.owner = anchor; anchor.setAttribute("aria-expanded", "true");
    p.style.top = (r.bottom + 6 + p.offsetHeight > innerHeight - 8 ? Math.max(8, r.top - 6 - p.offsetHeight) : r.bottom + 6) + "px"; p.style.left = Math.max(8, Math.min(r.left, innerWidth - p.offsetWidth - 8)) + "px";
    var f = p.querySelector("button,a,input"); if (f) f.focus();
  }
  function unpop(focus) { var p = $("#pop"); if (p.hidden) return; p.hidden = true; if (p.owner) { p.owner.setAttribute("aria-expanded", "false"); if (focus) p.owner.focus(); } }

  /* ---- one record: where each value came from */
  var CAUSE = { match: "HubSpot already had", load: "Loaded", delta: "Carried over from Zoho", conflict: "Conflict decided", notification: "Changed in Zoho", drift: "Drift fixed",
                rollback: "Batch rolled back", restore: "Put back", hubspot: "Edited in HubSpot" };
  var CONV = { none: "As is", lower: "Lower case", money: "Read as an amount", date_dmy: "Read as a day-first date", domain_from_url: "Domain only", picklist: "Value list", stage: "Stage map", owner: "Owner map",
               association: "Link to the company", formula: "Formula" };
  var LEVEL = { block: "circle-alert", error: "circle-alert", warn: "triangle-alert", info: "info" };
  function record(obj, id) {
    var loaded = S.mv.run && S.mv.state(), rows = loaded ? S.mv.rows()[obj] : S.reh.objects[obj], row = rows.find((r) => r.id === id);
    var map = loaded ? S.mv.run.mapping : S.m, L = MV.lineage(map, D.export, S.clean, rows, S.mv.events, obj, id), shown = L.exists || !row ? "value" : "expected";
    var props = L.props.filter((p) => p[shown] != null || p.writes.length), vals = {};
    props.forEach((p) => (vals[p.prop] = p[shown]));
    var into = row && row.merged_into;
    var origin = (p) => {
      var o = p.origin.filter((x) => x.raw !== "" || p.origin.length === 1).map((x) => `<span class="badge src">${esc(x.field)}</span>${x.record !== id ? " of " + esc(x.record) : ""} <q>${x.raw === "" ? "empty" : esc(cut(x.raw, 60))}</q>` +
        x.cleaned.map((c) => ` cleaned to <q>${esc(cut(c.value, 60))}</q>`).join("")).join("<br>");
      var t = p.transform && p.transform !== "none" ? `<div class="how">${CONV[p.transform] ? CONV[p.transform] : `<code>${esc(p.transform)}</code>`}</div>` : "";
      var g = p.merged ? `<div class="how">${p.merged.rule === "picked" ? "Picked by hand" : esc(E.RULES[p.merged.rule]) + " value"} of ${n(p.merged.options.length, "record")}</div>` : "";
      var later = p.writes.filter((w) => w.cause !== "load" || p.writes.length > 1).map((w) => `<div class="how">${esc(CAUSE[w.cause])}${w.cause === "hubspot" || w.cause === "restore" ? " by " + esc(person(w.by)) : ""}, ${when(w.cause === "hubspot" ? w.ref.slice(0, w.ref.lastIndexOf(":")) : w.at)}: ${val(p.prop, w.value)}</div>`).join("");
      return (o ? o + t + g : p.prop === "zoho_id" ? "Record id" : ((map.constants || {})[obj] || {})[p.prop] != null ? "Same for all" : ((map.fill_empty || {})[obj] || {})[p.prop] != null ? "Filled when empty" : "") + later;
    };
    var d = $("#drawer");
    d.innerHTML = `<div class="dh">${tile(ICON[obj], "to")}<div><h2 id="dt">${esc(nameOf(obj, vals) || id)}</h2><p>${badge(id)}${L.exists ? badge("In HubSpot", "good") : into ? `<span class="badge accent">Merged into ${rec(obj, into)}</span>` : S.mv.events.length && loaded ? badge("Not in HubSpot", "bad") : badge("Not moved yet")}</p></div>
      <button type="button" class="icon" data-act="close" aria-label="Close">${icon("x")}</button></div>
      ${row && row.problems.length ? `<ul class="probs">${row.problems.map((p) => `<li class="${p.level}">${icon(LEVEL[p.level])}<p>${esc(p.text)}</p></li>`).join("")}</ul>` : ""}
      <table class="lin"><thead><tr><th>HubSpot property</th><th>Value</th><th>Came from</th></tr></thead><tbody>
      ${props.map((p) => `<tr><th scope="row">${esc(p.prop).replace(/_/g, "_<wbr>")}</th><td>${val(p.prop, p[shown])}</td><td>${origin(p)}</td></tr>`).join("")}</tbody></table>`;
    if (!d.open) d.showModal(); d.scrollTop = 0;
  }

  /* ---- files: a spreadsheet must not run a cell */
  function download(name, head, rows) {
    var cell = (v) => { var s = String(v == null ? "" : v); if (/^\s*[=+\-@\t\r]/.test(s) && !/^-?\d+(\.\d+)?$/.test(s)) s = "'" + s; return '"' + s.replace(/"/g, '""') + '"'; };
    var a = document.createElement("a"); a.download = name;
    a.href = URL.createObjectURL(new Blob(["\ufeff" + [head].concat(rows).map((r) => r.map(cell).join(",")).join("\r\n")], { type: "text/csv" }));
    a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  /* ---- drawing: views return HTML; focus and scroll survive */
  var views = {}, acts = {}, inputs = {}, after = [];
  function render() {
    var a = document.activeElement, id = a && a.id, sel = a && a.selectionStart != null && /TEXTAREA|text|search/.test(a.tagName + a.type) ? [a.selectionStart, a.selectionEnd] : null;
    var scroll = {}; document.querySelectorAll("[data-scroll]").forEach((x) => (scroll[x.dataset.scroll] = x.scrollTop));
    unpop(); UI.shell();
    $("#view").className = "main v-" + S.view + (render.was !== S.view ? " enter" : ""); render.was = S.view; $("#tip").hidden = true; $("#view").innerHTML = views[S.view]();
    document.querySelectorAll("[data-scroll]").forEach((x) => { if (scroll[x.dataset.scroll]) x.scrollTop = scroll[x.dataset.scroll]; });
    after.forEach((f) => f());
    var back2 = id && document.getElementById(id);
    if (back2 && a !== back2) { back2.focus({ preventScroll: true }); if (sel && back2.setSelectionRange) back2.setSelectionRange(sel[0], sel[1]); }
  }
  return { D, E, F, MV, S, OBJ, CAUSE, CONV, esc, n, cut, when, person, hubUser, val, rec, icon, tile, chip, badge, head, avatar, euro, short, ICON, LEVEL, nameOf, may, whoMay, btn, options, compute, change, edit, act, back, log, toast, pop, unpop, record,
           download, views, acts, inputs, after, render, clone, $, tick: (t) => (clock = t), now: () => clock };
})();
