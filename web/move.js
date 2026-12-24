/* Browser copy of what ferry/service.py, matching.py, cutover.py, watch.py and history.py do to HubSpot:
   the matches, the load in batches, the delta, conflicts, drift, and going back, all on one journal.
   tests/test_parity.py drives the same scenario through both and requires the same journal. */
var FerryMove = (function () {
  "use strict";
  var E = typeof FerryEngine !== "undefined" ? FerryEngine : require("./engine.js"), D, ORDER = E.ORDER, KEY = E.OBJECTS;
  var clone = function (x) { return x == null ? x : JSON.parse(JSON.stringify(x)); };
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function empty() { return { companies: {}, contacts: {}, deals: {} }; }
  function refuse(text) { var e = new Error(text); e.refused = true; throw e; }

  /* ---- records HubSpot already has (matching.py) */
  function domain(v) { return (v || "").trim().toLowerCase().replace(/^www\./, ""); }
  function nameKey(v) { var s = {}; E.fold(v).replace(/[^\p{L}\p{M}]+/gu, " ").split(" ").forEach(function (t) { if (t && D.move.suffix.indexOf(t) < 0) s[t] = 1; }); return Object.keys(s).sort().join(" "); }
  function domOf(e) { return e && e.indexOf("@") >= 0 ? e.split("@").pop().toLowerCase() : ""; }
  /* one HubSpot record goes to one source record: exact matches first, then likely ones in order */
  function match(reh, ex, decisions) {
    var X = D.move.existing, cities = {}, names = {}, out = {}, untouched = {};
    ex.Accounts.forEach(function (a) { cities[a.id] = a.Billing_City; }); ex.Contacts.forEach(function (c) { names[c.id] = [c.First_Name, c.Last_Name]; });
    var same = {
      companies: function (row, p, ep) {
        if (p.domain && domain(ep.domain) === domain(p.domain)) return [true, "Same domain (" + domain(p.domain) + ")."];
        if (nameKey(ep.name) && nameKey(ep.name) === nameKey(p.name) && ep.city === cities[row.id]) return [false, "Same name and city (" + ep.city + "), different domain (" + domain(ep.domain) + " vs " + domain(p.domain) + ")."];
      },
      contacts: function (row, p, ep) {
        var n = names[row.id];
        if (p.email && ep.email.toLowerCase() === p.email.toLowerCase()) return [true, "Same email" + (ep.email !== p.email ? " (different case)" : "") + "."];
        if (n[1] && E.fold(ep.firstname) === E.fold(n[0]) && E.fold(ep.lastname) === E.fold(n[1]) && (!p.email || domOf(ep.email) === domOf(p.email)))
          return [false, !p.email ? "Same name; the source record has no email, HubSpot has " + ep.email + "." : "Same name at the same company domain, different address (" + ep.email + " vs " + p.email + ")."];
      },
    };
    ["companies", "contacts"].forEach(function (o) {
      var rows = reh.objects[o].filter(function (r) { return r.status !== "error" && !r.merged_into; }), exact = {}, given = {}, met = {};
      rows.forEach(function (row) { X[o].some(function (e) { var g = same[o](row, row.props, e.props); if (!g || !g[0] || given[e.hs_id]) return false; exact[row.id] = [e, g[1]]; given[e.hs_id] = 1; return true; }); });
      out[o] = [];
      rows.forEach(function (row) {
        var hit = exact[row.id], action = "update";
        if (!hit) X[o].some(function (e) { var g = same[o](row, row.props, e.props); if (!g || g[0] || given[e.hs_id]) return false; hit = [e, g[1]]; action = decisions[row.id] || "review"; if (action !== "separate") given[e.hs_id] = 1; return true; });
        if (!hit) return; met[hit[0].hs_id] = 1;
        out[o].push({ id: row.id, action: action, hs_id: hit[0].hs_id, name: o === "companies" ? row.props.name : names[row.id].join(" ").trim(), hs_name: hit[0].props[o === "companies" ? "name" : "email"], reason: hit[1] });
      });
      untouched[o] = X[o].filter(function (e) { return !met[e.hs_id]; }).map(function (e) { return e.hs_id; });
    });
    return { matches: out, untouched: untouched };
  }
  function openReviews(plan) { return plan.matches.companies.concat(plan.matches.contacts).filter(function (m) { return m.action === "review"; }); }

  /* ---- the delta (cutover.py) */
  function targets(m, obj, field) { return m.fields[obj].filter(function (r) { return E.reads(r).indexOf(field) >= 0 && has(D.hubspot[obj], r.to); }).map(function (r) { return r.to; }); }
  function toSource(obj, props, m) {
    var rec = {}, problems = [];
    m.fields[obj].forEach(function (r) {
      var t = r.to, tf = r.transform || "none", v, o;
      if (!has(props, t) || !has(D.hubspot[obj], t) || tf === "formula") return;
      v = props[t];
      if (tf === "picklist") { o = Object.keys(r.values || {}).filter(function (k) { return r.values[k] === v; }); if (o.length > 1) problems.push(t + " “" + v + "” comes from " + o.length + " source values; wrote " + o[0] + "."); v = o[0]; }
      else if (tf === "domain_from_url") v = "https://www." + v;
      else if (tf === "money") v = v.toFixed(2);
      else if (tf === "date_dmy") v = v.split("-").reverse().join("/");
      else if (tf === "owner") { o = D.hubOwners[v]; v = Object.keys(D.zohoOwners).filter(function (z) { return D.zohoOwners[z] === o; })[0]; }
      else if (tf === "stage") v = Object.keys(m.stages).filter(function (k) { return m.stages[k] === v; })[0];
      if (v != null && v !== "" && !has(rec, r.from)) rec[r.from] = v;
    });
    D.move.required[KEY[obj]].forEach(function (f) { if (!rec[f]) problems.push("Zoho requires " + f + ", and this HubSpot record has none: it can't be written back."); });
    return [rec, problems];
  }
  /* Why a change can't be carried into a property; it must not empty what HubSpot holds. */
  function unwritable(m, obj, to, rec, value) {
    var probs = E.convert(obj, rec, m)[1], blank = value == null || value === "", why = null;
    m.fields[obj].filter(function (r) { return r.to === to; }).some(function (r) {
      var raw = rec[r.from] || "", mine = probs.filter(function (p) { return p.field === r.from && p.level !== "info"; });
      if (mine.some(function (p) { return p.level === "error"; }) || (blank && mine.length)) why = mine[0].text;
      else if (blank && raw && r.transform !== "formula") why = "“" + Array.from(raw).slice(0, 60).join("") + "” can't go into " + to + ".";
      return why;
    });
    return why || (blank && D.hubspot[obj][to].required ? "HubSpot requires " + to + "." : null);
  }
  function deltaPlan(m, ex, decisions, edits) {
    var M = D.move, edited = {}, items = [], touched = {}, now = {};
    edits.forEach(function (e) { edited[e.obj + ":" + e.id + ":" + e.prop] = e; });
    ORDER.forEach(function (o) { ex[KEY[o]].forEach(function (r) { now[o + ":" + r.id] = Object.assign({}, r); }); });
    M.changes.forEach(function (c) {
      var rec = now[c.obj + ":" + c.id]; rec[c.field] = c.value;
      var props = E.convert(c.obj, rec, m)[0];
      targets(m, c.obj, c.field).forEach(function (t) {
        var key = c.obj + ":" + c.id + ":" + t, e = edited[key], v = has(props, t) ? props[t] : null, vals = {};
        if (e && e.value !== v) { touched[key] = 1; items.push({ kind: "conflict", key: key, obj: c.obj, id: c.id, prop: t, source: v, hubspot: e.value, source_by: c.by, source_at: c.at, hub_by: e.by, hub_at: e.at, keep: decisions[key] || null }); }
        else { vals[t] = v; items.push({ kind: "update", key: key, obj: c.obj, id: c.id, prop: t, value: v, by: c.by, at: c.at, values: vals }); }
      });
    });
    M.created.forEach(function (n) {
      var cp = E.convert(n.obj, n.record, m);
      items.push({ kind: "create", key: n.obj + ":" + n.record.id, obj: n.obj, id: n.record.id, by: n.by, at: n.at, props: cp[0], problems: cp[1].filter(function (p) { return p.level !== "info"; }).map(function (p) { return p.text; }) });
    });
    Object.keys(edited).forEach(function (k) { var e = edited[k]; if (!touched[k]) items.push({ kind: "kept", key: k, obj: e.obj, id: e.id, prop: e.prop, value: e.value, by: e.by, at: e.at }); });
    M.hub_created.forEach(function (h) { var t = toSource(h.obj, h.props, m); items.push({ kind: "backsync", key: "back:" + h.hs_id, obj: h.obj, id: h.hs_id, via: h.via, at: h.at, record: t[0], problems: t[1], props: h.props }); });
    return items;
  }

  /* ---- drift (watch.py) */
  function diff(m, source, hub) {
    var out = {}, exp = E.rehearse(m, source).objects;
    ORDER.forEach(function (obj) {
      var got = hub[obj], recs = {};
      source[KEY[obj]].forEach(function (r) { recs[r.id] = r; });
      exp[obj].forEach(function (row) {
        var id = row.id, k = obj + ":" + id;
        if (row.merged_into) return;
        if (!has(got, id)) { out[k] = { key: k, obj: obj, id: id, kind: "missing", source: null, hubspot: null }; return; }
        Object.keys(row.props).forEach(function (p) {
          if (p === "zoho_id" || p === "company_zoho_id" || got[id][p] === row.props[p]) return;
          out[k + ":" + p] = { key: k + ":" + p, obj: obj, id: id, prop: p, kind: "changed", source: row.props[p], hubspot: has(got[id], p) ? got[id][p] : null };
        });
        m.fields[obj].forEach(function (r) {                   // cleared in the source
          var p = r.to, f = E.reads(r), v = row.props[p];
          if (has(D.hubspot[obj], p) && p !== "company_zoho_id" && (v == null || v === "") && got[id][p] != null && got[id][p] !== "" && f.length && !f.some(function (x) { return recs[id][x]; }))
            out[k + ":" + p] = { key: k + ":" + p, obj: obj, id: id, prop: p, kind: "changed", source: null, hubspot: got[id][p] };
        });
      });
      Object.keys(got).filter(function (i) { return !recs[i] && /^[ACD]/.test(i); }).sort().forEach(function (i) { var k = obj + ":" + i, g = got[i]; out[k] = { key: k, obj: obj, id: i, kind: "deleted in source", source: null, hubspot: g.dealname || g.name || g.email || null }; });
    });
    return out;
  }
  function drift(m, source, hub, baseline) {
    var d = diff(m, source, hub);
    return Object.keys(d).sort().filter(function (k) { return baseline.indexOf(k) < 0; }).map(function (k) {
      var x = d[k];
      x.why = x.kind === "changed" ? "The source changed " + x.prop + " and HubSpot never got it (no notification arrived)." : x.kind === "deleted in source" ? "The record was deleted in the source after the load; HubSpot still has it." : "The source has this record and HubSpot doesn't.";
      x.actions = x.kind === "deleted in source" ? ["archive", "accept"] : ["sync", "accept"];
      return x;
    });
  }

  /* ---- going back (history.py) */
  function stateAt(events, until) {
    var out = empty();
    events.forEach(function (e) {
      var o = out[e.obj], cur;
      if (until != null && e.seq > until) {
        if (e.op === "match" && !has(o, e.record)) { cur = {}; Object.keys(e.changes).forEach(function (p) { cur[p] = e.changes[p][1]; }); o[e.record] = cur; }
        return;
      }
      if (e.op === "delete") { delete o[e.record]; return; }
      cur = Object.assign({}, o[e.record]);
      Object.keys(e.changes).forEach(function (p) { var v = e.changes[p][1]; if (v == null) delete cur[p]; else cur[p] = v; });
      o[e.record] = cur;
    });
    return out;
  }
  function same(a, b) { return a === b || (a != null && b != null && E.canon(a) === E.canon(b)); }
  function nul(v) { return v === undefined ? null : v; }
  function restorePlan(events, to, scope, people, linked) {
    scope = scope || {}; people = people || "keep";
    var now = stateAt(events), then = stateAt(events, to), since = {}, acts = new Map(), kept = [];
    events.forEach(function (e) { if (e.seq > to && e.op !== "match") (since[e.obj + ":" + e.record] = since[e.obj + ":" + e.record] || []).push(e); });
    function person(obj, id, prop) {
      var es = since[obj + ":" + id] || [];
      es = prop == null ? es.filter(function (e) { return e.cause === "hubspot"; }) : es.filter(function (e) { return has(e.changes, prop); });
      var last = es[es.length - 1]; return last && last.cause === "hubspot" ? last : null;
    }
    function add(obj, id, what, ch) { acts.set(obj + ":" + id, { obj: obj, id: id, "do": what, changes: ch }); }
    function all(o, f) { var c = {}; Object.keys(o).forEach(function (p) { c[p] = f(o[p]); }); return c; }
    function consider(obj, id) {
      var a = now[obj][id], b = then[obj][id], e, p, ch = {};
      if (same(a, b)) return;
      if (b == null) {
        e = people === "keep" ? person(obj, id) : null;
        if (e) { p = Object.keys(e.changes).sort()[0]; kept.push({ obj: obj, id: id, prop: p, value: e.changes[p][1], by: e.actor, at: e.at, whole: true }); }
        else add(obj, id, "archive", all(a, function (v) { return [v, null]; }));
        return;
      }
      if (a == null) return add(obj, id, "create", all(b, function (v) { return [null, v]; }));
      Object.keys(Object.assign({}, a, b)).sort().forEach(function (q) {
        if (a[q] === b[q] || (scope.props && scope.props.length && scope.props.indexOf(q) < 0)) return;
        e = people === "keep" ? person(obj, id, q) : null;
        if (e) kept.push({ obj: obj, id: id, prop: q, value: nul(a[q]), by: e.actor, at: e.at, whole: false }); else ch[q] = [nul(a[q]), nul(b[q])];
      });
      if (Object.keys(ch).length) add(obj, id, "restore", ch);
    }
    ORDER.forEach(function (obj) {
      Object.keys(Object.assign({}, now[obj], then[obj])).sort().forEach(function (id) {
        var p = now[obj][id] || then[obj][id];
        if ((scope.objects && scope.objects.length && scope.objects.indexOf(obj) < 0) || (scope.records && scope.records.length && scope.records.indexOf(id) < 0) || (scope.owner && p.hubspot_owner_id !== scope.owner)) return;
        consider(obj, id);
      });
    });
    if (linked) ORDER.slice(1).forEach(function (obj) {
      Object.keys(now[obj]).sort().forEach(function (id) { var a = acts.get("companies:" + now[obj][id].company_zoho_id); if (a && a["do"] === "archive" && !acts.has(obj + ":" + id)) consider(obj, id); });
    });
    var after = { companies: Object.assign({}, now.companies), contacts: Object.assign({}, now.contacts), deals: Object.assign({}, now.deals) }, broken = [];
    acts.forEach(function (a) {
      if (a["do"] === "archive") { delete after[a.obj][a.id]; return; }
      var c = Object.assign({}, after[a.obj][a.id]); Object.keys(a.changes).forEach(function (p) { if (a.changes[p][1] == null) delete c[p]; else c[p] = a.changes[p][1]; }); after[a.obj][a.id] = c;
    });
    ORDER.slice(1).forEach(function (obj) {
      Object.keys(after[obj]).sort().forEach(function (id) { var l = after[obj][id].company_zoho_id; if (l && !has(after.companies, l) && (has(now.companies, l) || acts.has(obj + ":" + id))) broken.push({ obj: obj, id: id, company: l }); });
    });
    var list = Array.from(acts.values()).sort(function (x, y) { var r = function (a) { return ORDER.indexOf(a.obj) * (a["do"] === "archive" ? -1 : 1); }; return r(x) - r(y) || (x.id < y.id ? -1 : x.id > y.id ? 1 : 0); });
    var out = { to: to, last: events.length ? events[events.length - 1].seq : 0, actions: list, kept: kept, broken: broken };
    out.token = "bck_" + E.sha1(E.canon([out.last, out.to, out.actions, out.kept])).slice(0, 16);
    return out;
  }
  function lineage(m, raw, cleanups, rows, events, obj, id) {
    var key = KEY[obj], row = rows.filter(function (r) { return r.id === id; })[0], mine = events.filter(function (e) { return e.obj === obj && e.record === id; });
    var now = stateAt(events)[obj][id], cur = now || {}, out = [];
    Object.keys(D.hubspot[obj]).forEach(function (p) {
      var why = ((row || {}).golden || {})[p] || null, r = m.fields[obj].filter(function (x) { return x.to === p; })[0], from = why ? why.from : id;
      var writes = mine.filter(function (e) { return has(e.changes, p); }).map(function (e) { return { seq: e.seq, at: e.at, by: e.actor, cause: e.cause, ref: e.ref, was: nul(e.changes[p][0]), value: nul(e.changes[p][1]) }; });
      if (!has(cur, p) && !writes.length && !r) return;
      var rec = raw[key].filter(function (x) { return x.id === from; })[0], origin = [];
      if (r && rec) origin = E.reads(r).map(function (f) {
        var steps = []; cleanups.forEach(function (v) { v.changes.forEach(function (c) { if (c.obj === key && c.id === rec.id && c.field === f) steps.push({ version: v.n, rule: c.rule, value: c.after }); }); });
        return { record: rec.id, field: f, raw: rec[f] == null ? "" : rec[f], cleaned: steps };
      });
      out.push({ prop: p, value: nul(cur[p]), expected: nul(((row || {}).props || {})[p]), origin: origin, transform: !r ? null : r.transform === "formula" ? r.formula : r.transform || "none", merged: why, writes: writes });
    });
    return { obj: obj, id: id, exists: !!now, props: out, writes: mine.map(function (e) { return { seq: e.seq, at: e.at, actor: e.actor, cause: e.cause, ref: e.ref, op: e.op }; }) };
  }

  /* ---- one migration (service.py) */
  function Move(clock) { this.clock = clock || function () { return Date.now() / 1000; }; this.reset(); }
  var P = Move.prototype;
  P.reset = function () {
    this.events = []; this.hub = empty(); this.batches = []; this.run = null; this.runs = 0; this.calls = 0; this.limitOn = 3;
    this.existing = {}; var self = this;
    ORDER.forEach(function (o) { self.existing[o] = {}; (D.move.existing[o] || []).forEach(function (e) { self.existing[o][e.hs_id] = Object.assign({}, e.props); }); });
    this.stamped = empty(); this.edits = []; this.deleted = {}; this.forget();
  };
  P.forget = function () { this.delta = null; this.conflicts = {}; this.baseline = null; this.drifts = []; this.edits.forEach(function (e) { e.status = "received"; }); };
  P.journal = function (actor, cause, ref, obj, id, op, changes) {
    if (this.events.some(function (e) { return e.cause === cause && e.ref === ref && e.obj === obj && e.record === id; })) return;
    this.events.push({ seq: this.events.length + 1, at: this.clock(), actor: actor, cause: cause, ref: ref, obj: obj, record: id, op: op, changes: clone(changes) });
  };
  P.write = function (actor, cause, ref, obj, id, props) {
    var cur = this.hub[obj][id], ch = {}, next;
    if (props == null) { if (cur) { Object.keys(cur).forEach(function (p) { ch[p] = [cur[p], null]; }); this.journal(actor, cause, ref, obj, id, "delete", ch); delete this.hub[obj][id]; } return; }
    Object.keys(props).forEach(function (p) { var was = nul((cur || {})[p]), v = nul(props[p]); if (was !== v) ch[p] = [was, v]; });
    if (!Object.keys(ch).length) return;
    this.journal(actor, cause, ref, obj, id, cur ? "update" : "create", ch);
    next = Object.assign({}, cur, props); Object.keys(next).forEach(function (p) { if (next[p] == null) delete next[p]; }); this.hub[obj][id] = next;
  };
  P.state = function () {
    var r = this.run; if (!r) return null;
    var mine = this.batches.filter(function (b) { return b.n >= r.first; });
    if (r.state !== "running" && mine.length && mine.every(function (b) { return b.rolled_back; })) return null;
    return r.state;
  };
  P.start = function (who, m, ex, decisions, size) {
    if (this.state()) refuse("This migration is already loaded or loading.");
    var reh = E.rehearse(m, ex), plan = match(reh, ex, decisions || {}), self = this, chunks = [], done = this.batches.length;
    if (openReviews(plan).length) refuse(openReviews(plan).length + " likely matches with HubSpot records still need a decision.");
    ORDER.forEach(function (obj) { var ids = reh.objects[obj].filter(function (x) { return x.status !== "error" && !x.merged_into; }).map(function (x) { return x.id; }); for (var k = 0; k < ids.length; k += size) chunks.push({ obj: obj, ids: ids.slice(k, k + size) }); });
    if (!chunks.length) refuse("No record passes the rehearsal, so there is nothing to load.");
    ["companies", "contacts"].forEach(function (o) {
      plan.matches[o].forEach(function (x) {
        var ch = {}; if ((x.action !== "update" && x.action !== "merge") || !has(self.existing[o], x.hs_id)) return;
        self.hub[o][x.id] = Object.assign({}, self.existing[o][x.hs_id], { zoho_id: x.id }); delete self.existing[o][x.hs_id]; self.stamped[o][x.id] = x.hs_id;
        Object.keys(self.hub[o][x.id]).forEach(function (p) { ch[p] = [null, self.hub[o][x.id][p]]; });
        self.journal(who, "match", x.hs_id, o, x.id, "match", ch);
      });
    });
    this.runs++; chunks.forEach(function (c, i) { c.n = done + i + 1; c.run = self.runs; });
    this.run = { n: this.runs, first: done + 1, chunks: chunks, mapping: clone(m), export: ex, version: E.version(m), state: "running", matches: plan };
  };
  P.pause = function () { if (this.state() !== "running") refuse("No load is running."); this.run.state = "paused"; };
  P.stuck = function () { var r = this.run, b = r && this.batches.filter(function (x) { return x.n >= r.first && x.rolled_back; })[0]; return b ? "Batch " + b.n + " was rolled back. Roll back the others too and start the load again." : null; };
  P.resume = function () { if (this.state() !== "paused") refuse("The load isn't paused."); if (this.stuck()) refuse(this.stuck()); this.run.state = "running"; };
  P.next = function () { var got = {}; this.batches.forEach(function (b) { got[b.n] = 1; }); return this.run && this.run.chunks.filter(function (c) { return !got[c.n]; })[0]; };
  /* One batch. {limited: true} is the 429 HubSpot answers once: the same batch goes again. */
  P.step = function () {
    var c = this.next(), self = this; if (!c || this.run.state !== "running") return null;
    if (++this.calls === this.limitOn) { this.limitOn = null; c.retried = true; return { limited: true, n: c.n }; }
    var rows = {}, b = { n: c.n, run: c.run, obj: c.obj, ids: c.ids, ok: 0, failed: [], retried: !!c.retried, rolled_back: false };
    this.rows()[c.obj].forEach(function (r) { rows[r.id] = r; });
    c.ids.forEach(function (id) {
      if (D.move.reject.indexOf(id) >= 0) { b.failed.push({ id: id, error: "INVALID_PROPERTY_VALUE: jobtitle" }); return; }
      self.write("system", "load", c.run + ":" + c.n, c.obj, id, rows[id].props); b.ok++;
    });
    this.batches.push(b); if (!this.next()) this.run.state = "done";
    return b;
  };
  P.rows = function () { if (!this.run.rows) this.run.rows = E.rehearse(this.run.mapping, this.run.export).objects; return this.run.rows; };
  P.reconcile = function () {
    var self = this, out = {};
    ORDER.forEach(function (o) {
      var exp = self.rows()[o].filter(function (r) { return r.status !== "error" && !r.merged_into; }), got = self.hub[o];
      out[o] = { expected: exp.length, in_hubspot: Object.keys(got).length, missing: exp.filter(function (r) { return !has(got, r.id); }).map(function (r) { return r.id; }).sort(),
                 differ: exp.filter(function (r) { return has(got, r.id) && Object.keys(r.props).some(function (k) { return got[r.id][k] !== r.props[k]; }); }).map(function (r) { return r.id; }).sort(),
                 updated_existing: Object.keys(self.stamped[o]).length };
    });
    return out;
  };
  P.canRollback = function (n) {
    var b = this.batches.filter(function (x) { return x.n === n; })[0]; if (!b || b.rolled_back) return "Already rolled back.";
    if (this.state() === "running") return "Pause the load first: the next batches link to this one.";
    var later = this.batches.filter(function (x) { return !x.rolled_back && x.n > n && ORDER.indexOf(x.obj) > ORDER.indexOf(b.obj); });
    if (later.length) return "Roll back batch " + later[later.length - 1].n + " first: its records link to this one.";
    var seq = {}, ref = b.run + ":" + n, t = {}; this.events.forEach(function (e) { if (e.cause === "load" && e.ref === ref) seq[e.record] = e.seq; });
    this.events.forEach(function (e) { if (e.obj === b.obj && has(seq, e.record) && e.seq > seq[e.record]) t[e.record] = 1; });
    t = Object.keys(t).sort(); return t.length ? t.slice(0, 5).join(", ") + (t.length > 5 ? " and others" : "") + " changed after this batch was written; rolling it back would lose those changes." : null;
  };
  P.rollback = function (who, n) {
    var why = this.canRollback(n), b = this.batches.filter(function (x) { return x.n === n; })[0], self = this; if (why) refuse(why);
    this.events.filter(function (e) { return e.cause === "load" && e.ref === b.run + ":" + n; }).reverse().forEach(function (e) {
      var back = {}; Object.keys(e.changes).forEach(function (p) { back[p] = e.changes[p][0]; });
      self.write(who, "rollback", e.ref, b.obj, e.record, e.op === "create" ? null : back);
    });
    b.rolled_back = true;
  };
  P.hubspotChanged = function (edits) { var self = this; edits.forEach(function (e) {
    var p = {}; p[e.prop] = e.value; if (!has(self.hub[e.obj], e.id)) return;
    var ref = self.ref(e.at + ":" + e.prop), same = self.events.filter(function (x) { return x.cause === "hubspot" && x.obj === e.obj && x.record === e.id && x.ref.split("#")[0] === ref; });
    if (same.some(function (x) { return x.changes[e.prop][1] === e.value; })) return;      // the history was read before
    self.write(e.by, "hubspot", ref + (same.length ? "#" + (same.length + 1) : ""), e.obj, e.id, p);
  }); };
  P.hubEdits = function () {
    var out = {}, last = {}, self = this; D.move.hub_edits.forEach(function (e) { out[e.obj + ":" + e.id + ":" + e.prop] = e; });
    this.events.forEach(function (e) { Object.keys(e.changes).forEach(function (p) { last[e.obj + ":" + e.record + ":" + p] = [e, p]; }); });
    Object.keys(last).forEach(function (k) { var e = last[k][0], p = last[k][1]; if (e.cause === "hubspot" && has(self.hub[e.obj], e.record)) out[k] = { obj: e.obj, id: e.record, prop: p, value: e.changes[p][1], at: e.ref.slice(0, e.ref.lastIndexOf(":")), by: e.actor }; });
    return Object.keys(out).map(function (k) { return out[k]; });
  };
  P.onlyInHubspot = function (d) {
    if (d.kind !== "changed") return false;
    var es = this.events.filter(function (e) { return e.obj === d.obj && e.record === d.id && has(e.changes, d.prop); }), i = es.length; while (i && es[i - 1].cause === "hubspot") i--;
    return i < es.length && nul(es[i].changes[d.prop][0]) === d.source;
  };
  P.ref = function (key) { return this.run.n === 1 ? key : key + "@" + this.run.n; };
  P.runDelta = function () {
    if (this.state() !== "done") refuse("Nothing is loaded yet.");
    if (this.delta) return; var self = this;
    this.delta = deltaPlan(this.run.mapping, this.run.export, this.conflicts, this.hubEdits()).map(function (i) {
      if (i.kind === "update" && !has(self.hub[i.obj], i.id)) i.status = "not in HubSpot";
      else if (i.kind === "update" || i.kind === "create") { self.write(i.by, "delta", self.ref(i.key), i.obj, i.id, i.kind === "create" ? i.props : i.values); i.status = "applied"; }
      else if (i.kind === "conflict") i.status = "needs a decision";
      else if (i.kind === "kept") i.status = "kept";
      else i.status = i.problems.some(function (p) { return p.indexOf("can't be written back") >= 0; }) ? "refused" : "written back";
      return i;
    });
    this.edits.forEach(function (e) { if (e.status === "received" && e.via === "webhook") self.sync(e); });
  };
  P.decideConflict = function (key, keep) {
    var i = (this.delta || []).filter(function (x) { return x.key === key; })[0], p = {};
    if (!i || i.kind !== "conflict") refuse("No such conflict."); if (i.status !== "needs a decision") refuse("This conflict is already decided.");
    this.conflicts[key] = keep; i.keep = keep; i.status = "kept " + keep; p[i.prop] = i.source;
    if (keep === "source" && has(this.hub[i.obj], i.id)) this.write("system", "conflict", this.ref(key), i.obj, i.id, p);
  };
  function early(at) { return !!at && at < D.move.snapshot_at; }      // the export already has it
  P.sourceNow = function () {
    var out = clone(this.run.export), self = this, edits = [];
    D.move.created.forEach(function (n) { out[KEY[n.obj]].push(clone(n.record)); });
    D.move.changes.forEach(function (c) { var x = {}; x[c.field] = c.value; edits.push({ obj: c.obj, id: c.id, changes: x, at: c.at }); });
    edits.concat(this.edits).filter(function (e) { return !early(e.at); }).map(function (e, i) { return [e.at || "", i, e]; }).sort(function (a, b) { return a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1]; }).forEach(function (x) {
      var e = x[2], rec = out[KEY[e.obj]].filter(function (r) { return r.id === e.id; })[0];
      if (rec) { Object.assign(rec, e.changes); if (e.at && has(rec, "Modified")) rec.Modified = e.at; }
    });
    ORDER.forEach(function (o) { out[KEY[o]] = out[KEY[o]].filter(function (r) { return !self.deleted[o + ":" + r.id]; }); });
    return out;
  };
  P.lastByPerson = function (obj, id, p) { var es = this.events.filter(function (e) { return e.obj === obj && e.record === id && has(e.changes, p); }), l = es[es.length - 1]; return l && l.cause === "hubspot" ? l : null; };
  /* A signed change notification from the source, already verified. */
  P.notify = function (evt) {
    var ed = { key: evt.event_id, obj: evt.obj, id: evt.id, changes: evt.changes, at: evt.at, by: evt.by, via: "webhook", status: "received" };
    if (this.edits.some(function (e) { return e.key === ed.key; })) return null;
    this.edits.push(ed); return this.sync(ed);
  };
  P.sync = function (ed) {
    var self = this; if (early(ed.at)) { ed.status = "superseded"; return ed; }
    var m = this.run.mapping, now = this.sourceNow(), rows = E.rehearse(m, now).objects[ed.obj], id = ed.id, row = rows.filter(function (r) { return r.id === id; })[0], vals = {}, clash = false;
    if (ed.obj === "contacts" && !has(this.hub.contacts, id) && row && row.merged_into) id = row.merged_into;
    if (!has(this.hub[ed.obj], id)) return ed;
    var fields = Object.keys(ed.changes).filter(function (f) { return !self.edits.some(function (e) { return e !== ed && e.obj === ed.obj && e.id === ed.id && has(e.changes, f) && (e.status === "synced" || e.status === "conflict") && (e.at || "") > (ed.at || ""); }); });
    if (!row || !fields.length) { ed.status = "superseded"; return ed; }
    row = rows.filter(function (r) { return r.id === id; })[0];
    fields.forEach(function (f) { targets(m, ed.obj, f).forEach(function (t) { vals[t] = nul(row.props[t]); }); });
    var rec = now[KEY[ed.obj]].filter(function (r) { return r.id === ed.id; })[0], refused = null;
    Object.keys(vals).forEach(function (t) { var why = unwritable(m, ed.obj, t, rec, vals[t]); if (why) { (refused = refused || {})[t] = why; delete vals[t]; } });
    Object.keys(vals).forEach(function (t) {
      var e = self.lastByPerson(ed.obj, id, t), cur = nul(self.hub[ed.obj][id][t]); if (!e || cur === vals[t]) return;
      (self.delta = self.delta || []).push({ kind: "conflict", key: ed.obj + ":" + id + ":" + t + ":" + ed.key, obj: ed.obj, id: id, prop: t, source: vals[t], hubspot: cur, source_by: ed.by, source_at: ed.at, hub_by: e.actor, hub_at: e.ref.slice(0, e.ref.lastIndexOf(":")), keep: null, status: "needs a decision" });
      delete vals[t]; clash = true;
    });
    if (Object.keys(vals).length) this.write(ed.by || "source", "notification", this.ref(ed.key), ed.obj, id, vals);
    if (refused) ed.refused = refused; ed.status = refused ? "refused" : clash ? "conflict" : "synced"; return ed;
  };
  P.silent = function (i) {
    if (i.kind === "delete") { this.deleted[i.obj + ":" + i.id] = i; return; }
    var c = {}; c[i.field] = i.value; this.edits.push({ key: "silent:" + i.obj + ":" + i.id + ":" + i.field, obj: i.obj, id: i.id, changes: c, at: i.at, by: i.by, via: "no notification", status: "received" });
  };
  P.watch = function () {
    if (this.state() !== "done") refuse("Nothing is loaded yet."); var self = this, src = this.sourceNow(), fresh = 0;
    if (!this.baseline) { this.baseline = Object.keys(diff(this.run.mapping, src, this.hub)).sort(); return { baseline: this.baseline.length }; }
    drift(this.run.mapping, src, this.hub, this.baseline).filter(function (d) { return !self.onlyInHubspot(d); }).forEach(function (d) {
      if (self.drifts.some(function (x) { return x.key === d.key && x.status === "open"; })) return;
      self.drifts = self.drifts.filter(function (x) { return x.key !== d.key; }); d.found_at = self.clock(); d.status = "open"; self.drifts.push(d); fresh++;
    });
    return { fresh: fresh };
  };
  P.decideDrift = function (who, key, action) {
    var d = this.drifts.filter(function (x) { return x.key === key; })[0], p = {}, row; if (!d || d.status !== "open") refuse("This drift is already decided."); if (d.actions.indexOf(action) < 0) refuse("Choose " + d.actions.join(" or ") + ".");
    var ref = key + ":" + d.found_at.toFixed(0);
    if (action !== "accept" && d.kind === "changed" && nul((this.hub[d.obj][d.id] || {})[d.prop]) !== d.hubspot) refuse("HubSpot changed since this check. Run the watch again.");
    if (action === "sync" && d.kind === "changed" && d.source == null && D.hubspot[d.obj][d.prop].required) refuse("HubSpot requires " + d.prop + ". Fill it in the source, or accept the difference.");
    if (action === "sync" && d.kind === "changed") { p[d.prop] = d.source; this.write(who, "drift", ref, d.obj, d.id, p); }
    else if (action === "sync") {
      row = E.rehearse(this.run.mapping, this.sourceNow()).objects[d.obj].filter(function (r) { return r.id === d.id; })[0];
      if (!row || row.merged_into) refuse("The source no longer has this record. Run the watch again.");
      if (row.status === "error") refuse("HubSpot would refuse this record: " + row.problems.filter(function (x) { return x.level === "error"; })[0].text);
      this.write(who, "drift", ref, d.obj, d.id, row.props);
    } else if (action === "archive") this.write(who, "drift", ref, d.obj, d.id, null);
    else this.baseline = this.baseline.concat(key).sort();
    d.status = "resolved"; d.decided = action; d.by = who;
  };
  P.restorePlan = function (to, scope, people, linked) { return restorePlan(this.events, to, scope, people, linked); };
  P.restore = function (who, plan) {
    var self = this, ref = "to-" + plan.to + "-from-" + plan.last, last = this.events.length;
    if (plan.last !== last) refuse("HubSpot changed since this preview. Look at it again and run that.");
    if (this.state() === "running" || this.state() === "paused") refuse("Wait for the load to finish, or for its last batch.");
    if (plan.broken.length) refuse(plan.broken.length + " records would keep a link to an archived company. Include the linked records.");
    if (!plan.actions.length) refuse("Nothing in this scope changed since then.");
    plan.actions.forEach(function (a) { var p = {}; Object.keys(a.changes).forEach(function (k) { p[k] = a.changes[k][1]; }); self.write(who, "restore", ref, a.obj, a.id, a["do"] === "archive" ? null : p); });
    this.batches.forEach(function (b) {
      if (b.rolled_back) return;
      b.rolled_back = self.events.filter(function (e) { return e.cause === "load" && e.ref === b.run + ":" + b.n; }).every(function (e) {
        var now = self.hub[b.obj][e.record]; return e.op === "create" ? !now : !!now && Object.keys(e.changes).every(function (p) { return nul(now[p]) === nul(e.changes[p][0]); });
      });
    });
    if (this.baseline) { var d = diff(this.run.mapping, this.sourceNow(), this.hub), t = {}; plan.actions.forEach(function (a) { t[a.obj + ":" + a.id] = 1; });
      Object.keys(d).forEach(function (k) { if (t[d[k].obj + ":" + d[k].id] && self.baseline.indexOf(k) < 0) self.baseline.push(k); }); this.baseline.sort(); }
    if (this.state() === null) { this.forget(); }
  };
  P.lineage = function (raw, cleanups, obj, id) { return lineage(this.run.mapping, raw, cleanups, this.rows()[obj], this.events, obj, id); };
  return { init: function (d) { D = d; }, Move: Move, match: match, openReviews: openReviews, stateAt: stateAt, restorePlan: restorePlan, lineage: lineage, targets: targets };
})();
if (typeof module !== "undefined") module.exports = FerryMove;
