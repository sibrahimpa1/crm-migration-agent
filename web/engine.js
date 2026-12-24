/* Browser copy of ferry/mapping.py, rehearse.py, dedupe.py and edits.py, so every mapping edit on
   the page is checked and rehearsed again at once. tests/test_parity.py runs both on the same
   mappings and edits and requires identical results. */
var FerryEngine = (function () {
  "use strict";
  var D, F = typeof FerryFormula !== "undefined" ? FerryFormula : require("./formula.js");
  var OBJECTS = { companies: "Accounts", contacts: "Contacts", deals: "Deals" }, ONE = { companies: "company", contacts: "contact", deals: "deal" };
  var ORDER = ["companies", "contacts", "deals"];
  var COMPATIBLE = { text: { string: null, text: null }, textarea: { text: null, string: null }, url: { string: "domain_from_url" }, email: { email: "lower" },
    phone: { phone: null }, currency: { number: "money" }, date: { date: "date_dmy" }, picklist: { "enum": "picklist", stage: "stage", string: null },
    owner: { owner: "owner" }, lookup: { association: "association" } };
  var EMAIL = /^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i;
  function init(data) { D = data; F.use({ money: money, realDate: realDate, domainFromUrl: domainFromUrl, EMAIL: EMAIL }); }
  function size(s) { return Array.from(s).length; }
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function pyRound2(x) { return Math.round(x * 100 + (x >= 0 ? 1e-9 : -1e-9)) / 100; }

  var GROUPED_DE = /^(\d{1,3}(\.\d{3})+(,\d{1,2})?|\d+,\d{1,2})$/, GROUPED_EN = /^\d{1,3}(,\d{3})+(\.\d{1,2})?$/, PLAIN = /^(\d+(\.\d+)?|\.\d+)$/;
  var MONTH_DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  function money(v) {
    var s = String(v || "").replace(/[€\s]/g, ""), neg = false;
    if (s[0] === "(" && s[s.length - 1] === ")") { neg = true; s = s.slice(1, -1); }
    else if (s[0] === "-") { neg = true; s = s.slice(1); }
    else if (s[s.length - 1] === "-") { neg = true; s = s.slice(0, -1); }
    if (GROUPED_DE.test(s)) s = s.replace(/\./g, "").replace(",", ".");
    else if (GROUPED_EN.test(s)) s = s.replace(/,/g, "");
    else if (!PLAIN.test(s)) return null;
    var n = pyRound2(parseFloat(s));
    return neg && n ? -n : n;
  }
  function realDate(y, mo, d) {
    var leap = y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0);
    return y >= 1 && mo >= 1 && mo <= 12 && d >= 1 && d <= (mo === 2 && !leap ? 28 : MONTH_DAYS[mo - 1]);
  }
  function dateDmy(v) {
    var m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec((v || "").trim());
    if (!m || !realDate(+m[3], +m[2], +m[1])) return null;
    return m[3] + "-" + ("0" + m[2]).slice(-2) + "-" + ("0" + m[1]).slice(-2);
  }
  function domainFromUrl(v) { var m = /^(?:https?:\/\/)?(?:www\.)?([^\/\s]+)/.exec((v || "").trim().toLowerCase()); return m ? m[1] : null; }

  function usedValues(obj, field, ex) {
    var c = {};
    ex[OBJECTS[obj]].forEach(function (r) { var v = r[field] == null ? "" : r[field]; if (v !== "") c[v] = (c[v] || 0) + 1; });
    return c;
  }
  function freeTarget(obj, t, m) {
    var used = {}; m.fields[obj].forEach(function (r) { used[r.to] = 1; });
    var tg = D.hubspot[obj], keys = Object.keys(tg);
    for (var i = 0; i < keys.length; i++) if (!used[keys[i]] && tg[keys[i]].type === tg[t].type) return keys[i];
    return null;
  }
  function checkMapping(m, ex) {
    var out = { companies: [], contacts: [], deals: [] };
    ex = ex || D.export;
    Object.keys(m.fields).forEach(function (obj) {
      var tgt = D.hubspot[obj], seen = {}, mapped = {};
      m.fields[obj].forEach(function (r) {
        checkRow(obj, r, m, ex, seen).forEach(function (i) { i.to = r.to; out[obj].push(i); });
        mapped[r.to] = 1;
      });
      Object.keys(((m.constants || {})[obj]) || {}).forEach(function (k) { mapped[k] = 1; });
      Object.keys(tgt).forEach(function (t) {
        var c = {}; c[t] = D.pipeline.id;
        if (tgt[t].required && !mapped[t]) out[obj].push({ level: "block", field: t, to: t, text: "Every HubSpot " + ONE[obj] + " needs " + t + ", and nothing maps to it.", fix: tgt[t].type === "pipeline" ? { constant: c } : null });
      });
    });
    out.stages = checkStages(m.stages);
    out.owners = checkOwners(m.owners, m.approved_owners || {});
    return out;
  }
  function checkRow(obj, r, m, ex, seen) {
    var out = [], src = D.zohoFields[OBJECTS[obj]], tgt = D.hubspot[obj], f = r.from, t = r.to, tf = r.transform || "none";
    function block(text, fix) { var i = { level: "block", field: f, text: text }; if (fix) i.fix = fix; out.push(i); }
    if (tf === "formula" && has(tgt, t)) { out = checkFormula(obj, r, seen, ex); if (!has(seen, t)) seen[t] = f; return out; }
    if (!has(src, f)) { block(f + " isn't in the Zoho export."); return out; }
    if (!has(tgt, t)) { block("HubSpot has no " + ONE[obj] + " property called " + t + "."); return out; }
    var ok = COMPATIBLE[src[f]] || {};
    if (!has(ok, tgt[t].type)) { block("A Zoho " + src[f] + " can't go into a HubSpot " + tgt[t].type + " property (" + t + ")."); return out; }
    var need = ok[tgt[t].type];
    if (need && tf !== need) block(f + " needs the " + need + " transform to fit " + t + ".", { transform: need });
    if (has(seen, t) && !r.merge) block(f + " and " + seen[t] + " both go into " + t + "; one would overwrite the other.", { suggest: freeTarget(obj, t, m) });
    if (!has(seen, t)) seen[t] = f;
    if (tf === "picklist") {
      var vals = usedValues(obj, f, ex), opts = tgt[t].options || [], bad = Object.keys(vals).filter(function (k) { return opts.indexOf((r.values || {})[k]) < 0; }).sort();
      if (bad.length) block(bad.length + " " + f + " value" + (bad.length !== 1 ? "s" : "") + " with no valid " + t + " option: " + bad.map(function (k) { return k + " (" + vals[k] + " records)"; }).join(", ") + ".");
      if (t === "hs_lead_status" && f === "Lead_Source") block("Lead source is where a lead came from; hs_lead_status is how far sales got. They mean different things.", { to: "lead_source" });
    }
    var mx = tgt[t].max, long = mx ? ex[OBJECTS[obj]].filter(function (rec) { return size(rec[f] || "") > mx; }).length : 0;
    if (long) out.push({ level: "warn", field: f, text: long + " record" + (long !== 1 ? "s" : "") + " longer than " + mx + " characters would be cut in " + t + "." });
    return out;
  }
  function checkFormula(obj, r, seen, ex) {
    var f = r.from, t = r.to, spec = D.hubspot[obj][t], got, out = [], bad = {}, keys;
    try { got = F.trial(r.formula || "", D.zohoFields[OBJECTS[obj]], spec, ex[OBJECTS[obj]]); }
    catch (e) { if (!e.formula) throw e; return [{ level: "block", field: f, text: t + ": " + e.text }]; }
    if (has(seen, t)) out.push({ level: "block", field: f, text: f + " and " + seen[t] + " both go into " + t + "; one would overwrite the other." });
    got.rows.forEach(function (x) { if (x.state === "refused" && spec.type === "enum") bad[x.value] = (bad[x.value] || 0) + 1; });
    keys = Object.keys(bad).sort();
    if (keys.length) out.push({ level: "block", field: f, text: keys.length + " value" + (keys.length !== 1 ? "s" : "") + " with no " + t + " option: " + keys.slice(0, 6).map(function (k) { return k + " (" + bad[k] + " records)"; }).join(", ") + "." });
    else if (got.totals.refused) out.push({ level: "warn", field: f, text: got.totals.refused + " records give a value " + t + " can't keep as it is." });
    if (got.totals.failed) out.push({ level: "warn", field: f, text: "The formula can't read " + got.totals.failed + " records." });
    return out;
  }
  function reads(row) {
    if (row.transform !== "formula") return [row.from];
    try { return F.fieldsOf(F.parse(row.formula || "")); } catch (e) { if (!e.formula) throw e; return []; }
  }
  function checkStages(stages) {
    var out = [], P = D.pipeline.stages;
    Object.keys(D.zohoStages).forEach(function (z) {
      var p = D.zohoStages[z], h = stages[z];
      if (!has(P, h)) { out.push({ level: "block", field: z, text: "Zoho stage " + z + " has no HubSpot stage." }); return; }
      var hp = P[h].p;
      if ((p === 100) !== (hp === 1.0) || (p === 0) !== (hp === 0.0))
        out.push({ level: "block", field: z, text: z + " (" + p + "%) would become " + P[h].label + " (" + Math.trunc(hp * 100) + "%): won and lost must stay won and lost.", fix: { stage: p === 100 ? "closedwon" : p === 0 ? "closedlost" : null } });
    });
    var opens = Object.keys(D.zohoStages).filter(function (z) { var p = D.zohoStages[z]; return p > 0 && p < 100 && has(P, stages[z]); })
      .map(function (z) { return [D.zohoStages[z], P[stages[z]].p]; }).sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    for (var i = 1; i < opens.length; i++) if (opens[i][1] < opens[i - 1][1]) { out.push({ level: "warn", field: "order", text: "Open stages don't keep their order: a later Zoho stage lands on an earlier HubSpot stage." }); break; }
    return out;
  }
  function checkOwners(owners, approved) {
    var out = [], byEmail = {}; Object.keys(D.hubOwners).forEach(function (i) { byEmail[D.hubOwners[i]] = i; });
    Object.keys(D.zohoOwners).forEach(function (z) {
      var email = D.zohoOwners[z], exact = byEmail[email], h = owners[z];
      if (exact) {
        if (h !== exact) out.push({ level: "block", field: z, text: email + " exists in HubSpot as user " + exact + ", but the mapping sends their records to " + (D.hubOwners[h] || h) + ".", fix: { owner: exact } });
        return;
      }
      if (h && has(D.hubOwners, h) && approved[z] === h) out.push({ level: "info", field: z, text: email + " has no HubSpot user; their records go to " + D.hubOwners[h] + ", approved." });
      else if (h && has(D.hubOwners, h)) out.push({ level: "block", field: z, text: email + " has no HubSpot user. Sending their records to " + D.hubOwners[h] + " is a guess; someone must approve it.", fix: { approve_owner: h } });
      else if (!h) out.push({ level: "block", field: z, text: email + " has no HubSpot user and no one is chosen for their records." });
    });
    return out;
  }
  function blocking(iss) { var o = []; Object.keys(iss).forEach(function (k) { iss[k].forEach(function (i) { if (i.level === "block") o.push(Object.assign({ where: k }, i)); }); }); return o; }

  function convert(obj, rec, m) {
    var props = { zoho_id: rec.id }, probs = [], tgt = D.hubspot[obj];
    m.fields[obj].forEach(function (r) {
      var f = r.from, t = r.to, tf = r.transform || "none", raw = rec[f] == null ? "" : rec[f];
      if (tf === "formula") { if (has(tgt, t)) formula(obj, r, rec, props, probs); return; }
      if (raw === "" || !has(tgt, t)) return;
      var v = raw;
      if (tf === "money") { v = money(raw); if (v === null) { probs.push({ level: "error", field: f, text: "Can't read the amount “" + raw + "”." }); return; } }
      else if (tf === "date_dmy") { v = dateDmy(raw); if (v === null) { probs.push({ level: "error", field: f, text: "Can't read the date “" + raw + "”." }); return; } }
      else if (tf === "domain_from_url") v = domainFromUrl(raw);
      else if (tf === "lower") v = raw.trim().toLowerCase();
      else if (tf === "picklist") {
        v = (r.values || {})[raw];
        if (v == null || (tgt[t].options || []).indexOf(v) < 0) { probs.push({ level: "warn", field: f, text: "“" + raw + "” has no " + t + " option; the field is left empty." }); return; }
      }
      else if (tf === "stage") v = m.stages[raw];
      else if (tf === "owner") {
        v = m.owners[raw];
        if (has(m.owners, raw) && D.zohoOwners[raw] && (m.approved_owners || {})[raw] === v && v) probs.push({ level: "info", field: f, text: "Owner has left; records go to the approved replacement." });
      }
      if (has(props, t) && t !== "zoho_id") {
        if (r.merge === "first_non_empty") return;
        probs.push({ level: "warn", field: f, text: "Overwrites the " + t + " value from another field." });
      }
      var mx = tgt[t].max;
      if (mx && typeof v === "string" && size(v) > mx) { probs.push({ level: "warn", field: f, text: "Cut from " + size(v) + " to " + mx + " characters." }); v = Array.from(v).slice(0, mx).join(""); }
      if (tgt[t].type === "email" && !EMAIL.test(v)) { probs.push({ level: "warn", field: f, text: "“" + raw + "” isn't a valid email; the contact is imported without one and can't be deduplicated." }); return; }
      props[t] = v;
    });
    var cons = ((m.constants || {})[obj]) || {}; Object.keys(cons).forEach(function (t) { if (!has(props, t)) props[t] = cons[t]; });
    var fill = ((m.fill_empty || {})[obj]) || {};
    Object.keys(fill).forEach(function (t) { if (props[t] == null || props[t] === "") { props[t] = fill[t]; probs.push({ level: "warn", field: t, text: t + " was empty; filled with " + fill[t] + ", the default the operator chose." }); } });
    Object.keys(tgt).forEach(function (t) { if (tgt[t].required && (props[t] == null || props[t] === "")) probs.push({ level: "error", field: t, text: "HubSpot requires " + t + ", and this record has none." }); });
    return [props, probs];
  }
  var compiled = {};
  function formula(obj, r, rec, props, probs) {
    var t = r.to, f = r.from, spec = D.hubspot[obj][t], key = obj + "|" + t + "|" + r.formula, v, why;
    try { v = F.run(compiled[key] || (compiled[key] = F.check(r.formula || "", D.zohoFields[OBJECTS[obj]], spec)[0]), rec); }
    catch (e) { if (!e.formula) throw e; probs.push({ level: "error", field: f, text: t + ": " + e.text }); return; }
    if (v == null || v === "") return;
    why = F.refusal(spec, v);
    if (why && (spec.type === "enum" || spec.type === "email")) { probs.push({ level: "warn", field: f, text: "“" + Array.from(v).slice(0, 80).join("") + "” is " + why + " for " + t + "; the field is left empty." }); return; }
    if (has(props, t)) probs.push({ level: "warn", field: f, text: "Overwrites the " + t + " value from another field." });
    if (why) { probs.push({ level: "warn", field: f, text: "Cut from " + size(v) + " to " + spec.max + " characters." }); v = Array.from(v).slice(0, spec.max).join(""); }
    props[t] = v;
  }
  function rehearse(m, ex) {
    var out = {}, totals = {}, ids = {}, groups;
    ex = ex || D.export;
    ORDER.forEach(function (obj) {
      var rows = ex[OBJECTS[obj]].map(function (rec) {
        var cp = convert(obj, rec, m), props = cp[0], probs = cp[1], link = props.company_zoho_id;
        if (link && !(ids.companies && ids.companies[link])) { probs.push({ level: "warn", field: "Account_ID", text: "Linked account " + link + " isn't in the export; imported without a company." }); delete props.company_zoho_id; }
        return { id: rec.id, props: props, problems: probs };
      });
      if (obj === "contacts") groups = mergeRows(rows, m, ex.Contacts);
      rows.forEach(function (row) { var p = row.problems; row.status = p.some(function (x) { return x.level === "error"; }) ? "error" : p.some(function (x) { return x.level === "warn"; }) ? "warn" : "ok"; });
      var lost = {}; rows.forEach(function (r) { if (r.status === "error") lost[r.id] = 1; });
      rows.forEach(function (r) { if (r.merged_into && lost[r.merged_into]) { r.problems.push({ level: "error", field: "merge", text: "Merged into " + r.merged_into + ", which would fail." }); r.status = "error"; } });
      ids[obj] = {}; rows.forEach(function (r) { if (r.status !== "error") ids[obj][r.id] = 1; });
      out[obj] = rows;
      totals[obj] = { ok: 0, warn: 0, error: 0, merged: 0 };
      rows.forEach(function (r) { totals[obj][r.status]++; if (r.merged_into) totals[obj].merged++; });
    });
    return { objects: out, totals: totals, duplicates: groups };
  }

  /* ---- one person entered twice (dedupe.py) */
  var RULES = { newest: "Newest", oldest: "Oldest", longest: "Longest", main: "From the main record" }, LIKELY = 60;
  function fold(v) { return (v || "").toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").trim(); }   // matching.py
  function name(v) { return fold(v).replace(/[^\p{L}\p{M} ]/gu, "").trim(); }
  function digits(v) { return (v || "").replace(/[^0-9]/g, ""); }
  /* a mobile that is also the phone may be the office line, which colleagues share */
  function mobile(p) { var m = digits(p.mobilephone); return m === digits(p.phone) ? "" : m; }
  function near(a, b) {
    if (a === b || Math.abs(a.length - b.length) > 1 || Math.min(a.length, b.length) < 4) return a === b;
    var i = 0; while (i < Math.min(a.length, b.length) && a[i] === b[i]) i++;
    return a.slice(i + 1) === b.slice(i + 1) || a.slice(i + 1) === b.slice(i) || a.slice(i) === b.slice(i + 1);
  }
  function evidence(a, b) {
    var score = 0, pro = [], con = [], fa = name(a.firstname), fb = name(b.firstname), la = name(a.lastname), lb = name(b.lastname);
    var ea = a.email, eb = b.email, ma = mobile(a), mb = mobile(b);
    if (ea && ea === eb) return [100, ["Same email"], []];
    if (la && la === lb && fa && fa === fb) { score = 50; pro.push("Same name"); }
    else if (la && la === lb && fa && fb && fa[0] === fb[0] && (fa.length === 1 || fb.length === 1)) { score = 35; pro.push("Same last name and initial"); }
    else if (la && lb && near(la, lb) && fa && fa === fb) { score = 35; pro.push("Last names one letter apart"); }
    if (ma && ma === mb) { score += 60; pro.push("Same mobile"); }
    if (a.company_zoho_id && a.company_zoho_id === b.company_zoho_id) { score += 30; pro.push("Same company"); }
    if (ea && eb) { score -= 5; con.push("Different emails"); }
    if (ma && mb && ma !== mb) { score -= 15; con.push("Different mobiles"); }
    return [score, pro, con];
  }
  function hasPair(pairs, a, b) { return (pairs || []).some(function (p) { return (p[0] === a && p[1] === b) || (p[0] === b && p[1] === a); }); }
  function findGroups(rows, dd) {
    var where = {}, by = {}, ids = rows.map(function (r, i) { where[r.id] = i; by[r.id] = r; return r.id; }), seen = new Map(), cand = [], done = {};
    rows.forEach(function (r) {
      var p = r.props;
      [["e", p.email], ["m", mobile(p)], ["c", p.company_zoho_id]].forEach(function (k) { if (k[1]) { var x = k[0] + k[1]; if (!seen.has(x)) seen.set(x, []); seen.get(x).push(r.id); } });
    });
    Array.from(seen.values()).concat((dd.merge || []).concat(dd.separate || []).filter(function (p) { return p.every(function (i) { return has(where, i); }); }).map(function (p) { return p.slice().sort(function (a, b) { return where[a] - where[b]; }); }))
      .forEach(function (l) { l.forEach(function (a, i) { l.slice(i + 1).forEach(function (b) { if (!done[a + "|" + b]) { done[a + "|" + b] = 1; cand.push([a, b]); } }); }); });
    cand.sort(function (x, y) { return where[x[0]] - where[y[0]] || where[x[1]] - where[y[1]]; });
    function sets() {
      var up = {}; ids.forEach(function (i) { up[i] = i; });
      var s = { find: function (i) { while (up[i] !== i) i = up[i]; return i; }, join: function (a, b) { a = s.find(a); b = s.find(b); if (where[a] > where[b]) { var t = a; a = b; b = t; } up[b] = a; } };
      return s;
    }
    var one = sets(), close = sets(), pairs = [], groups = {};
    cand.forEach(function (c) {
      var a = c[0], b = c[1], e = evidence(by[a].props, by[b].props), chosen = hasPair(dd.merge, a, b), apart = hasPair(dd.separate, a, b);
      if (e[0] < LIKELY && !chosen && !apart) return;
      var state = e[0] === 100 && e[1][0] === "Same email" ? "same email" : chosen ? "merge" : apart ? "separate" : "open";
      pairs.push({ a: a, b: b, score: e[0], why: e[1], but: e[2], state: state });
      close.join(a, b); if (state === "same email" || state === "merge") one.join(a, b);
    });
    pairs.forEach(function (p) { var k = close.find(p.a); (groups[k] = groups[k] || []).push(p); });
    return Object.keys(groups).sort(function (a, b) { return where[a] - where[b]; }).map(function (main) {
      var members = ids.filter(function (i) { return close.find(i) === main; }), cl = new Map(), ps = groups[main];
      members.forEach(function (i) { var k = one.find(i); if (!cl.has(k)) cl.set(k, []); cl.get(k).push(i); });
      var same = ps.every(function (p) { return p.state === "same email"; });
      ps.forEach(function (p) { if (p.state === "open" && one.find(p.a) === one.find(p.b)) p.state = "merge"; });
      return { main: main, members: members, merged: Array.from(cl.values()).filter(function (c) { return c.length > 1; }), pairs: ps,
               state: ps.some(function (p) { return p.state === "open"; }) ? "open" : same ? "same email" : "decided" };
    });
  }
  function pairProblems(groups) {
    var out = [];
    groups.forEach(function (g) { g.pairs.forEach(function (p) { if (p.state === "separate" && g.merged.some(function (c) { return c.indexOf(p.a) >= 0 && c.indexOf(p.b) >= 0; })) out.push(p.a + " and " + p.b + " are kept separate, but both are merged with another record."); }); });
    return out;
  }
  function golden(ids, by, mod, dd) {
    var main = ids[0], props = Object.assign({}, by[main].props), notes = {};
    Object.keys(D.hubspot.contacts).forEach(function (p) {
      if (p === "zoho_id") return;
      var have = ids.filter(function (i) { var v = by[i].props[p]; return v != null && v !== ""; });
      if (!have.length) return;
      var rule = (dd.rules || {})[p] || "newest", pick = ((dd.pick || {})[main] || {})[p], win = have[0], time = function (i) { return mod[i] || ""; };
      if (have.indexOf(pick) >= 0) { win = pick; rule = "picked"; }
      else have.slice(1).forEach(function (i) {
        if (rule === "newest" ? time(i) > time(win) : rule === "oldest" ? time(i) < time(win) : rule === "longest" ? size(String(by[i].props[p])) > size(String(by[win].props[p])) : false) win = i;
      });
      props[p] = by[win].props[p];
      var text = {}; ids.forEach(function (i) { text[String(by[i].props[p] || "")] = 1; });
      if (Object.keys(text).length > 1) notes[p] = { from: win, rule: rule, options: ids.map(function (i) { var v = by[i].props[p]; return { id: i, value: v == null ? null : v }; }) };
    });
    return [props, notes];
  }
  function mergeRows(rows, m, records) {
    var dd = m.dedupe || {}, by = {}, mod = {};
    rows.forEach(function (r) { by[r.id] = r; }); records.forEach(function (r) { mod[r.id] = r.Modified || ""; });
    var groups = findGroups(rows, dd);
    groups.forEach(function (g) {
      g.merged.forEach(function (ids) {
        var main = by[ids[0]], gp = golden(ids, by, mod, dd), taken = {};
        main.props = gp[0]; main.golden = gp[1];
        Object.keys(gp[1]).forEach(function (p) { var f = gp[1][p].from; if (f !== ids[0]) (taken[f] = taken[f] || []).push(p); });
        main.problems = main.problems.filter(function (x) { return !(x.level === "error" && x.text.indexOf("HubSpot requires") === 0 && main.props[x.field] != null && main.props[x.field] !== ""); });
        main.problems.push({ level: "info", field: "merge", text: "One contact from " + ids.join(", ") + "." + Object.keys(taken).sort().map(function (i) { return " " + i + " gives " + taken[i].join(", ") + "."; }).join("") });
        ids.slice(1).forEach(function (i) {
          var r = by[i], same = r.props.email && r.props.email === main.props.email;
          r.merged_into = ids[0];
          r.problems = r.problems.map(function (p) { return p.level === "error" ? Object.assign({}, p, { level: "warn" }) : p; });
          r.problems.push({ level: "warn", field: same ? "Email" : "merge", text: same ? "Same email as " + ids[0] + "; HubSpot keeps one contact, so the two are merged." : "Merged into " + ids[0] + "." });
        });
      });
    });
    return groups;
  }

  /* ---- changing the mapping (edits.py) */
  var TRANSFORMS = ["none", "lower", "money", "date_dmy", "domain_from_url", "picklist", "stage", "owner", "association", "formula"];
  function bad(text) { var e = new Error(text); e.edit = true; throw e; }
  function oneOf(v, options, what) {
    if (typeof v !== "string" || (Array.isArray(options) ? options.indexOf(v) < 0 : !has(options, v))) bad("Unknown " + what + ": " + String(v).slice(0, 60) + ".");
    return v;
  }
  function fitting(obj, f, t) { return (COMPATIBLE[D.zohoFields[OBJECTS[obj]][f]] || {})[D.hubspot[obj][t].type] || "none"; }
  function fits(obj, f, t) { return has(COMPATIBLE[D.zohoFields[OBJECTS[obj]][f]] || {}, D.hubspot[obj][t].type); }
  function sameValues(obj, f, t) {
    var o = {}, out = {}; (D.hubspot[obj][t].options || []).forEach(function (x) { o[x.toLowerCase()] = x; });
    Object.keys(usedValues(obj, f, D.export)).sort().forEach(function (v) { if (has(o, v.toLowerCase())) out[v] = o[v.toLowerCase()]; });
    return out;
  }
  function keeps(spec, v) {
    if (spec.type === "date") { var p = /^(\d{4})-(\d\d)-(\d\d)$/.exec(v); return !!p && realDate(+p[1], +p[2], +p[3]); }
    if (spec.type === "enum") return spec.options.indexOf(v) >= 0;
    if (spec.type === "stage") return has(D.pipeline.stages, v);
    if (spec.type === "pipeline") return v === D.pipeline.id;
    if (spec.type === "owner") return has(D.hubOwners, v);
    return ["string", "text", "phone"].indexOf(spec.type) >= 0;
  }
  function edit(m, c) {
    var d = c["do"], obj, to, rows, at = -1, targets = function (o) { return Object.keys(D.hubspot[o]).filter(function (t) { return t !== "zoho_id"; }); };
    var ids = function () { return D.export.Contacts.map(function (r) { return r.id; }); };
    if (["field", "remove", "value", "constant", "fill"].indexOf(d) >= 0) {
      obj = oneOf(c.obj, OBJECTS, "object"); to = oneOf(c.to, targets(obj), "property"); rows = m.fields[obj];
      rows.some(function (r, i) { if (r.to === to) { at = i; return true; } return false; });
    }
    if (d === "field") {
      var f = oneOf(c.from, D.zohoFields[OBJECTS[obj]], "source field"), row = { from: f, to: to, transform: oneOf(c.transform || fitting(obj, f, to), TRANSFORMS, "transform") }, old = rows[at], src = -1;
      if (row.transform === "formula") { if (typeof c.formula !== "string" || size(c.formula) > 1000) bad("A formula is text of up to 1000 characters."); row.formula = c.formula; }
      if (row.transform === "picklist") row.values = old && old.from === f && old.values && Object.keys(old.values).length ? Object.assign({}, old.values) : sameValues(obj, f, to);
      if (c.was) rows.some(function (r, i) { if (r.to === c.was && r.from === f) { src = i; return true; } return false; });
      if (src >= 0 && src !== at) rows[src] = row; else if (at < 0) rows.push(row); else rows[at] = row;
    } else if (d === "remove") { if (at < 0) bad("Nothing goes into " + to + "."); rows.splice(at, 1); }
    else if (d === "value") {
      if (at < 0 || rows[at].transform !== "picklist") bad(to + " has no value list.");
      var values = Object.assign({}, rows[at].values);
      if (c.option) values[String(c.value)] = oneOf(c.option, D.hubspot[obj][to].options || [], "option"); else delete values[String(c.value)];
      rows[at].values = values;
    } else if (d === "constant" || d === "fill") {
      var k = d === "constant" ? "constants" : "fill_empty"; m[k] = m[k] || {}; m[k][obj] = m[k][obj] || {};
      if (c.value == null || c.value === "") delete m[k][obj][to];
      else if (typeof c.value !== "string" || size(c.value) > 255 || !keeps(D.hubspot[obj][to], c.value)) bad(to + " can't hold " + String(c.value).slice(0, 60) + ".");
      else m[k][obj][to] = c.value;
    } else if (d === "stage") { oneOf(c.stage, D.zohoStages, "stage"); m.stages[c.stage] = oneOf(c.to, D.pipeline.stages, "HubSpot stage"); }
    else if (d === "owner") { oneOf(c.owner, D.zohoOwners, "owner"); m.owners[c.owner] = c.to ? oneOf(c.to, D.hubOwners, "HubSpot user") : ""; if (m.approved_owners) delete m.approved_owners[c.owner]; }
    else if (d === "pair") {
      var all = ids(), a = oneOf(c.a, all, "contact"), b = oneOf(c.b, all, "contact"), as = c.as == null ? null : c.as;
      if (a === b || ["merge", "separate", null].indexOf(as) < 0) bad("Merge two contacts or keep them separate.");
      var dd = m.dedupe = m.dedupe || {};
      ["merge", "separate"].forEach(function (x) { dd[x] = (dd[x] || []).filter(function (p) { return !hasPair([p], a, b); }); });
      if (as) dd[as].push([a, b].sort(function (x, y) { return all.indexOf(x) - all.indexOf(y); }));
    } else if (d === "rule") { to = oneOf(c.to, targets("contacts"), "property"); m.dedupe = m.dedupe || {}; m.dedupe.rules = m.dedupe.rules || {}; m.dedupe.rules[to] = oneOf(c.rule, RULES, "rule"); }
    else if (d === "pick") {
      var main = oneOf(c.main, ids(), "contact"); to = oneOf(c.to, targets("contacts"), "property");
      m.dedupe = m.dedupe || {}; m.dedupe.pick = m.dedupe.pick || {}; m.dedupe.pick[main] = m.dedupe.pick[main] || {};
      if (c.from) m.dedupe.pick[main][to] = oneOf(c.from, ids(), "contact"); else delete m.dedupe.pick[main][to];
    } else bad("Unknown change.");
  }

  /* ---- hashes: the same text and the same SHA-1 as Python's json.dumps(sort_keys=True) */
  function canon(v) {
    if (Array.isArray(v)) return "[" + v.map(canon).join(", ") + "]";
    if (v && typeof v === "object") return "{" + Object.keys(v).sort().map(function (k) { return canon(k) + ": " + canon(v[k]); }).join(", ") + "}";
    return JSON.stringify(v).replace(/[\u007f-\uffff]/g, function (c) { return "\\u" + ("000" + c.charCodeAt(0).toString(16)).slice(-4); });
  }
  function sha1(s) {                                        // s is ASCII
    var n = s.length, w = [], h = [0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0], i, j, x, a, b, c, d, e, t, words = ((n + 8) >> 6) * 16 + 16;
    for (i = 0; i < words; i++) w[i] = 0;
    for (i = 0; i < n; i++) w[i >> 2] |= s.charCodeAt(i) << (24 - (i % 4) * 8);
    w[n >> 2] |= 0x80 << (24 - (n % 4) * 8); w[words - 1] = n * 8;
    for (i = 0; i < words; i += 16) {
      x = w.slice(i, i + 16); a = h[0]; b = h[1]; c = h[2]; d = h[3]; e = h[4];
      for (j = 0; j < 80; j++) {
        if (j > 15) { t = x[j - 3] ^ x[j - 8] ^ x[j - 14] ^ x[j - 16]; x[j] = (t << 1) | (t >>> 31); }
        t = (((a << 5) | (a >>> 27)) + e + x[j] + (j < 20 ? ((b & c) | (~b & d)) + 0x5a827999 : j < 40 ? (b ^ c ^ d) + 0x6ed9eba1 : j < 60 ? ((b & c) | (b & d) | (c & d)) + 0x8f1bbcdc : (b ^ c ^ d) + 0xca62c1d6)) | 0;
        e = d; d = c; c = (b << 30) | (b >>> 2); b = a; a = t;
      }
      h = [(h[0] + a) | 0, (h[1] + b) | 0, (h[2] + c) | 0, (h[3] + d) | 0, (h[4] + e) | 0];
    }
    return h.map(function (v) { return ("0000000" + (v >>> 0).toString(16)).slice(-8); }).join("");
  }
  function version(m) {
    var o = {}; ["fields", "stages", "owners", "constants", "approved_owners", "fill_empty", "dedupe"].forEach(function (k) { if (has(m, k)) o[k] = m[k]; });
    return sha1(canon(o)).slice(0, 8);
  }
  return { fold: fold, init: init, checkMapping: checkMapping, blocking: blocking, rehearse: rehearse, convert: convert, money: money, reads: reads, edit: edit, fitting: fitting, fits: fits, canon: canon, sha1: sha1, version: version, pairProblems: pairProblems, RULES: RULES, usedValues: usedValues, domainFromUrl: domainFromUrl, ORDER: ORDER, OBJECTS: OBJECTS, ONE: ONE };
})();
if (typeof module !== "undefined") module.exports = FerryEngine;
