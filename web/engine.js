/* Browser copy of ferry/mapping.py and ferry/rehearse.py, so every mapping edit in the demo
   is re-checked and re-rehearsed at once. tests/test_parity.py runs both on the same
   mappings and requires identical results. */
var FerryEngine = (function () {
  "use strict";
  var D;
  var OBJECTS = { companies: "Accounts", contacts: "Contacts", deals: "Deals" }, ONE = { companies: "company", contacts: "contact", deals: "deal" };
  var ORDER = ["companies", "contacts", "deals"];
  var COMPATIBLE = { text: { string: null, text: null }, textarea: { text: null, string: null }, url: { string: "domain_from_url" }, email: { email: "lower" },
    phone: { phone: null }, currency: { number: "money" }, date: { date: "date_dmy" }, picklist: { "enum": "picklist", stage: "stage", string: null },
    owner: { owner: "owner" }, lookup: { association: "association" } };
  var EMAIL = /^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i;
  function init(data) { D = data; }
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

  function usedValues(obj, field) {
    var c = {};
    D.export[OBJECTS[obj]].forEach(function (r) { var v = r[field] == null ? "" : r[field]; if (v !== "") c[v] = (c[v] || 0) + 1; });
    return c;
  }
  function freeTarget(obj, t, m) {
    var used = {}; m.fields[obj].forEach(function (r) { used[r.to] = 1; });
    var tg = D.hubspot[obj], keys = Object.keys(tg);
    for (var i = 0; i < keys.length; i++) if (!used[keys[i]] && tg[keys[i]].type === tg[t].type) return keys[i];
    return null;
  }
  function checkMapping(m) {
    var out = { companies: [], contacts: [], deals: [] };
    Object.keys(m.fields).forEach(function (obj) {
      var src = D.zohoFields[OBJECTS[obj]], tgt = D.hubspot[obj], seen = {};
      m.fields[obj].forEach(function (r) {
        var f = r.from, t = r.to, tf = r.transform || "none";
        if (!has(src, f)) { out[obj].push({ level: "block", field: f, text: f + " isn't in the Zoho export." }); return; }
        if (!has(tgt, t)) { out[obj].push({ level: "block", field: f, text: "HubSpot has no " + ONE[obj] + " property called " + t + "." }); return; }
        var ok = COMPATIBLE[src[f]] || {};
        if (!has(ok, tgt[t].type)) { out[obj].push({ level: "block", field: f, text: "A Zoho " + src[f] + " can't go into a HubSpot " + tgt[t].type + " property (" + t + ")." }); return; }
        var need = ok[tgt[t].type];
        if (need && tf !== need) out[obj].push({ level: "block", field: f, text: f + " needs the " + need + " transform to fit " + t + ".", fix: { transform: need } });
        if (has(seen, t) && !r.merge) out[obj].push({ level: "block", field: f, text: f + " and " + seen[t] + " both go into " + t + "; one would overwrite the other.", fix: { suggest: freeTarget(obj, t, m) } });
        if (!has(seen, t)) seen[t] = f;
        if (tf === "picklist") {
          var vals = usedValues(obj, f), opts = tgt[t].options || [], bad = Object.keys(vals).filter(function (k) { return opts.indexOf((r.values || {})[k]) < 0; }).sort();
          if (bad.length) out[obj].push({ level: "block", field: f, text: bad.length + " " + f + " value" + (bad.length !== 1 ? "s" : "") + " with no valid " + t + " option: " + bad.map(function (k) { return k + " (" + vals[k] + " records)"; }).join(", ") + "." });
          if (t === "hs_lead_status" && f === "Lead_Source") out[obj].push({ level: "block", field: f, text: "Lead source is where a lead came from; hs_lead_status is how far sales got. They mean different things.", fix: { to: "lead_source" } });
        }
        var mx = tgt[t].max;
        if (mx) {
          var long = D.export[OBJECTS[obj]].filter(function (rec) { return (rec[f] || "").length > mx; }).length;
          if (long) out[obj].push({ level: "warn", field: f, text: long + " record" + (long !== 1 ? "s" : "") + " longer than " + mx + " characters would be cut in " + t + "." });
        }
      });
      var mapped = {}; m.fields[obj].forEach(function (r) { mapped[r.to] = 1; });
      Object.keys(((m.constants || {})[obj]) || {}).forEach(function (k) { mapped[k] = 1; });
      Object.keys(tgt).forEach(function (t) {
        if (tgt[t].required && !mapped[t]) out[obj].push({ level: "block", field: t, text: "Every HubSpot " + ONE[obj] + " needs " + t + ", and nothing maps to it.", fix: tgt[t].type === "pipeline" ? { constant: (function () { var c = {}; c[t] = D.pipeline.id; return c; })() } : null });
      });
    });
    out.stages = checkStages(m.stages);
    out.owners = checkOwners(m.owners, m.approved_owners || {});
    return out;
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
      if (mx && typeof v === "string" && v.length > mx) { probs.push({ level: "warn", field: f, text: "Cut from " + v.length + " to " + mx + " characters." }); v = v.slice(0, mx); }
      if (tgt[t].type === "email" && !EMAIL.test(v)) { probs.push({ level: "warn", field: f, text: "“" + raw + "” isn't a valid email; the contact is imported without one and can't be deduplicated." }); return; }
      props[t] = v;
    });
    var cons = ((m.constants || {})[obj]) || {}; Object.keys(cons).forEach(function (t) { if (!has(props, t)) props[t] = cons[t]; });
    var fill = ((m.fill_empty || {})[obj]) || {};
    Object.keys(fill).forEach(function (t) { if (props[t] == null || props[t] === "") { props[t] = fill[t]; probs.push({ level: "warn", field: t, text: t + " was empty; filled with " + fill[t] + ", the default the operator chose." }); } });
    Object.keys(tgt).forEach(function (t) { if (tgt[t].required && (props[t] == null || props[t] === "")) probs.push({ level: "error", field: t, text: "HubSpot requires " + t + ", and this record has none." }); });
    return [props, probs];
  }
  function rehearse(m) {
    var out = {}, totals = {}, ids = {};
    ORDER.forEach(function (obj) {
      var rows = [], byEmail = {};
      D.export[OBJECTS[obj]].forEach(function (rec) {
        var cp = convert(obj, rec, m), props = cp[0], probs = cp[1], link = props.company_zoho_id;
        if (link && !(ids.companies && ids.companies[link])) { probs.push({ level: "warn", field: "Account_ID", text: "Linked account " + link + " isn't in the export; imported without a company." }); delete props.company_zoho_id; }
        var row = { id: rec.id, props: props, problems: probs }, em = props.email;
        if (em && has(byEmail, em)) { row.merged_into = byEmail[em]; probs.push({ level: "warn", field: "Email", text: "Same email as " + byEmail[em] + "; HubSpot keeps one contact, so the two are merged." }); }
        else if (em) byEmail[em] = rec.id;
        row.status = probs.some(function (p) { return p.level === "error"; }) ? "error" : probs.some(function (p) { return p.level === "warn"; }) ? "warn" : "ok";
        rows.push(row);
      });
      ids[obj] = {}; rows.forEach(function (r) { if (r.status !== "error") ids[obj][r.id] = 1; });
      out[obj] = rows;
      totals[obj] = { ok: 0, warn: 0, error: 0, merged: 0 };
      rows.forEach(function (r) { totals[obj][r.status]++; if (r.merged_into) totals[obj].merged++; });
    });
    return { objects: out, totals: totals };
  }
  return { init: init, checkMapping: checkMapping, blocking: blocking, rehearse: rehearse, convert: convert, money: money, ORDER: ORDER, OBJECTS: OBJECTS, ONE: ONE };
})();
if (typeof module !== "undefined") module.exports = FerryEngine;
