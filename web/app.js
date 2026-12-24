/* Ferry demo. The mapping starts as Claude's recorded proposal; every edit is re-checked and
   re-rehearsed by web/engine.js (identical to the Python, by a parity test). The load runs
   against a mock HubSpot with the same rules as ferry/migration.py. */
(function () {
  "use strict";
  var D = window.FERRY, E = window.FerryEngine;
  E.init(D);
  var clone = function (x) { return JSON.parse(JSON.stringify(x)); };
  var S = { user: "nina", m: clone(D.recorded), view: "map", obj: "companies", sel: null, approval: null, log: [], ack: false,
            hub: { companies: {}, contacts: {}, deals: {} }, calls: 0, limitOn: 3, reject: { C037: 1 }, batches: [], loading: false, open: {} };
  var $ = function (s) { return document.querySelector(s); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
  var LBL = { block: "Blocks", warn: "Warning", info: "Note", error: "Fails" };
  function toast(t) { var el = $("#toast"); el.textContent = t; el.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(function () { el.classList.remove("show"); }, 2800); }
  function recompute() { S.iss = E.checkMapping(S.m); S.reh = E.rehearse(S.m); S.blocks = E.blocking(S.iss); }
  function version(m) {
    var keys = ["fields", "stages", "owners", "constants", "approved_owners", "fill_empty"], o = {}, s, h = 5381;
    keys.forEach(function (k) { if (m[k]) o[k] = m[k]; }); s = JSON.stringify(o);
    for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
    return ("0000000" + h.toString(16)).slice(-8);
  }
  function operator() { return D.people[S.user].role === "operator"; }
  function edit(fn, what) {
    if (!operator()) return toast("Only " + D.people.nina.name + " edits the mapping. Omar approves it.");
    fn(S.m);
    if (S.approval) { S.approval = null; what += " Sign-off withdrawn: the mapping changed."; }
    S.log.push({ who: S.user, what: what }); recompute(); toast(what); render();
  }
  function worst(list) { return list.some(function (i) { return i.level === "block" || i.level === "error"; }) ? "block" : list.some(function (i) { return i.level === "warn"; }) ? "warn" : list.length ? "info" : "ok"; }
  function errs() { var n = 0; E.ORDER.forEach(function (o) { n += S.reh.totals[o].error; }); return n; }
  function stepState() {
    var fieldBlocks = S.blocks.filter(function (b) { return b.where !== "stages" && b.where !== "owners"; }).length, soBlocks = S.blocks.length - fieldBlocks;
    return { map: fieldBlocks ? "blocked" : "done", rules: soBlocks ? "blocked" : "done", rehearsal: S.blocks.length ? "" : errs() ? (S.ack ? "done" : "") : "done",
             signoff: S.approval && S.approval.version === version(S.m) ? "done" : "", load: S.batches.length ? "done" : "" };
  }

  /* ------------------------------------------------------------ chrome */
  var STEPS = [["sources", "#sources", "Sources"], ["map", "#map/companies", "Map"], ["rules", "#stages", "Stages"], ["clean", "#clean", "Clean"], ["rehearsal", "#rehearsal", "Rehearse"], ["matches", "#matches", "Matches"], ["signoff", "#signoff", "Sign off"], ["load", "#load", "Load"], ["cutover", "#cutover", "Cutover"], ["watch", "#watch", "Watch"]];
  function chrome() {
    $("#co").textContent = D.company;
    var st = stepState(), steps = STEPS.map(function (s) { return s[0] === "map" ? ["map", "#map/" + S.obj, "Map"] : s; });
    st.sources = "done"; st.matches = D.svc.matches._status === "done" ? "done" : "";
    st.clean = S.cleanVersions.some(function (v) { return v.status === "applied"; }) ? "done" : "";
    var cur = { sources: "sources", clean: "clean", map: "map", stages: "rules", owners: "rules", rehearsal: "rehearsal", matches: "matches", signoff: "signoff", load: "load", cutover: "cutover", watch: "watch", evals: "", admin: "" }[S.view];
    $("#steps").innerHTML = steps.map(function (s, i) { return '<li><a href="' + s[1] + '" class="' + (cur === s[0] ? "on " : "") + (st[s[0]] || "") + '"><i>' + (st[s[0]] === "done" ? "✓" : st[s[0]] === "blocked" ? "!" : i + 1) + "</i>" + s[2] + "</a></li>"; }).join("") +
      '<li class="sep"><a href="#evals" class="' + (S.view === "evals" ? "on" : "") + '"><i>✦</i>Evals</a></li><li><a href="#admin" class="' + (S.view === "admin" ? "on" : "") + '"><i>⚙</i>Admin</a></li>';
    $("#who").innerHTML = ["nina", "omar"].map(function (u) { return '<button data-user="' + u + '" class="' + (S.user === u ? "on" : "") + '" title="' + esc(D.people[u].title) + '">' + esc(D.people[u].name.split(" ")[0]) + "<small>" + (u === "nina" ? "RevOps" : "Approver") + "</small></button>"; }).join("");
  }

  /* ------------------------------------------------------------ mapping canvas */
  function rowFor(obj, f) { return S.m.fields[obj].filter(function (r) { return r.from === f; })[0]; }
  function fieldIssues(obj, f) { return S.iss[obj].filter(function (i) { return i.field === f; }); }
  function sample(obj, f) { var r = D.export[E.OBJECTS[obj]].filter(function (x) { return x[f]; })[0]; return !r ? "" : f === "Owner" ? D.zohoOwners[r[f]] : r[f]; }
  function fillRate(obj, f) { var rs = D.export[E.OBJECTS[obj]]; return Math.round(100 * rs.filter(function (x) { return x[f]; }).length / rs.length); }
  function renderMap() {
    var obj = S.obj, src = D.zohoFields[E.OBJECTS[obj]], dst = D.hubspot[obj], cons = (S.m.constants || {})[obj] || {};
    var counts = function (o) { var b = 0, w = 0; S.iss[o].forEach(function (i) { if (i.level === "block") b++; else if (i.level === "warn") w++; }); return (b ? '<span class="cnt b">' + b + "</span>" : "") + (w ? '<span class="cnt w">' + w + "</span>" : "") + (!b && !w ? '<span class="cnt k">✓</span>' : ""); };
    var h = '<h1>Map Zoho fields onto HubSpot</h1><p class="sub">Claude proposed this mapping from the export and HubSpot’s schema. Code checks every line: types, transforms, picklist values, required properties and fields that would overwrite each other. Click a field to inspect it, fix it, and see real records before and after.</p>';
    h += '<div class="tabs">' + E.ORDER.map(function (o) { return '<a href="#map/' + o + '" class="' + (o === obj ? "on" : "") + '">' + E.OBJECTS[o] + ' → ' + o + " " + counts(o) + "</a>"; }).join("") + "</div>";
    var used = {}; S.m.fields[obj].forEach(function (r) { used[r.to] = (used[r.to] || 0) + 1; });
    h += '<div class="canvas"><div class="side"><div class="wirebox" id="wb"><svg class="wires" id="wires"></svg><div><div class="colh s"><span>Zoho · ' + E.OBJECTS[obj] + "</span><span>" + D.export[E.OBJECTS[obj]].length + " records</span></div>" +
      Object.keys(src).map(function (f) {
        var r = rowFor(obj, f), iss = fieldIssues(obj, f), w = worst(iss);
        return '<button class="fld src' + (r ? "" : " unused") + (S.sel === f ? " sel" : "") + '" data-f="' + f + '" id="s-' + f + '"><div class="n">' + (iss.length ? '<span class="dot ' + w + '"></span>' : "") + esc(f) + '<span class="t">' + src[f] + '</span></div><div class="sm">' + esc(sample(obj, f)) + '</div><div class="fill"><i style="width:' + fillRate(obj, f) + '%"></i></div></button>';
      }).join("") + '</div><div><div class="colh d"><span>HubSpot · ' + obj + "</span><span>* required</span></div>" +
      Object.keys(dst).filter(function (t) { return t !== "zoho_id"; }).map(function (t) {
        var req = dst[t].required, isConst = cons[t] != null, miss = req && !used[t] && !isConst;
        return '<div class="fld dst' + (used[t] || isConst ? "" : " unused") + '" id="d-' + t + '"' + (miss ? ' style="box-shadow:inset 0 0 0 1px var(--bad)"' : "") + '><div class="n">' + (miss ? '<span class="dot block"></span>' : "") + esc(t) + (req ? '<span class="req">*</span>' : "") + '<span class="t">' + dst[t].type + "</span></div>" +
          (isConst ? '<div class="sm">set to “' + esc(cons[t]) + '” for every record</div>' : used[t] > 1 ? '<div class="sm bad">' + used[t] + " fields write here</div>" : "") + "</div>";
      }).join("") + '<div class="fld dst" style="opacity:.6"><div class="n">zoho_id<span class="t">key</span></div><div class="sm">Zoho record id, for upserts and rollback</div></div></div></div></div><aside class="insp" id="insp"></aside></div>';
    $("#view").innerHTML = h;
    inspector();
    requestAnimationFrame(wires);
  }
  function wires() {
    var wb = $("#wb"); if (!wb) return;
    var r0 = wb.getBoundingClientRect(), p = "";
    S.m.fields[S.obj].forEach(function (r) {
      var a = document.getElementById("s-" + r.from), b = document.getElementById("d-" + r.to);
      if (!a || !b) return;
      var ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect(), w = worst(fieldIssues(S.obj, r.from));
      var x1 = ra.right - r0.left, y1 = ra.top + ra.height / 2 - r0.top, x2 = rb.left - r0.left, y2 = rb.top + rb.height / 2 - r0.top, mx = (x1 + x2) / 2;
      var col = w === "block" ? "#f85149" : w === "warn" ? "#d29922" : "url(#g)", sel = S.sel === r.from;
      p += '<path data-f="' + r.from + '" d="M' + x1 + " " + y1 + " C" + mx + " " + y1 + " " + mx + " " + y2 + " " + x2 + " " + y2 + '" stroke="' + col + '" stroke-width="' + (sel ? 3.5 : 2) + '" fill="none" opacity="' + (S.sel && !sel ? 0.35 : 0.95) + '"' + (w === "block" ? ' stroke-dasharray="5 4"' : "") + "/>";
    });
    var svg = $("#wires");
    svg.setAttribute("width", r0.width); svg.setAttribute("height", r0.height);
    svg.innerHTML = '<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="#4fd1c5"/><stop offset="1" stop-color="#ff8a4c"/></linearGradient></defs>' + p;
  }
  function fixButton(fix, where, field) {
    if (!fix) return "";
    var label = fix.transform ? "Use the " + fix.transform + " transform" : fix.suggest ? "Send it to " + fix.suggest : fix.to ? "Map it to " + fix.to : fix.constant ? "Put every record in “" + fix.constant[Object.keys(fix.constant)[0]] + "”" :
      fix.stage ? "Map it to " + D.pipeline.stages[fix.stage].label : fix.owner ? "Send to user " + fix.owner : fix.approve_owner ? "Approve " + D.hubOwners[fix.approve_owner] : "";
    if (!label) return "";
    return '<div class="fx"><button class="btn sm go" data-fix=\'' + esc(JSON.stringify(fix)) + '\' data-where="' + where + '" data-field="' + esc(field) + '">' + esc(label) + "</button></div>";
  }
  function issList(list, where) { return list.length ? '<ul class="iss">' + list.map(function (i) { return '<li class="' + i.level + '"><b>' + LBL[i.level] + ".</b> " + esc(i.text) + fixButton(i.fix, where, i.field) + "</li>"; }).join("") + "</ul>" : ""; }
  function inspector() {
    var el = $("#insp"), obj = S.obj;
    if (!S.sel) {
      var objIss = S.iss[obj];
      el.innerHTML = '<div class="lbl">' + E.OBJECTS[obj] + " → " + obj + "</div>" + (objIss.length ? issList(objIss, obj) : '<p style="color:var(--ok)">Nothing blocks this object.</p>') +
        '<div class="lbl">Rehearsal</div>' + rehBar(obj) + '<p style="font-size:12.5px;color:var(--mute)">Click a Zoho field to inspect its mapping. <span class="mono">Esc</span> clears the selection.</p>' +
        '<div class="lbl">Claude’s notes</div><p style="font-size:13px;color:var(--ink2);margin:0">' + esc(S.m.notes) + "</p>";
      return;
    }
    var f = S.sel, r = rowFor(obj, f), type = D.zohoFields[E.OBJECTS[obj]][f], tgt = D.hubspot[obj];
    var h = '<div class="lbl">Field</div><div class="route2"><span class="a">' + esc(f) + '</span> <span class="arrow">→</span> <span class="b">' + esc(r ? r.to : "not migrated") + '</span></div><div style="font-size:12px;color:var(--mute)">Zoho ' + type + " · " + fillRate(obj, f) + "% filled</div>";
    h += '<div class="row2"><select id="tgt"' + (operator() ? "" : " disabled") + '><option value="">(don’t migrate)</option>' + Object.keys(tgt).filter(function (t) { return t !== "zoho_id"; }).map(function (t) { return '<option value="' + t + '"' + (r && r.to === t ? " selected" : "") + ">" + t + " · " + tgt[t].type + "</option>"; }).join("") + "</select></div>";
    if (r) h += '<div class="row2"><select id="tf"' + (operator() ? "" : " disabled") + ">" + ["none", "lower", "money", "date_dmy", "domain_from_url", "picklist", "stage", "owner", "association"].map(function (x) { return '<option' + ((r.transform || "none") === x ? " selected" : "") + ">" + x + "</option>"; }).join("") + "</select></div>";
    h += issList(fieldIssues(obj, f), obj);
    if (r && r.transform === "picklist") {
      var vals = {}; D.export[E.OBJECTS[obj]].forEach(function (x) { if (x[f]) vals[x[f]] = (vals[x[f]] || 0) + 1; });
      var opts = tgt[r.to].options || [];
      h += '<div class="lbl">Values</div><table class="t"><tbody>' + Object.keys(vals).sort().map(function (v) {
        var cur = (r.values || {})[v], ok = opts.indexOf(cur) >= 0;
        return "<tr><td class=mono>" + esc(v) + ' <span style="color:var(--faint)">×' + vals[v] + '</span></td><td><select data-val="' + esc(v) + '"' + (operator() ? "" : " disabled") + ' style="' + (ok ? "" : "border-color:var(--bad)") + '"><option value="">(no value)</option>' + opts.map(function (o) { return "<option" + (o === cur ? " selected" : "") + ">" + o + "</option>"; }).join("") + "</select></td></tr>";
      }).join("") + "</tbody></table>";
    }
    if (r) {
      var rows = D.export[E.OBJECTS[obj]].filter(function (x) { return x[f]; }).slice(0, 6);
      h += '<div class="lbl">Before and after</div><table class="t"><thead><tr><th>Zoho</th><th>HubSpot ' + esc(r.to) + "</th></tr></thead><tbody>" + rows.map(function (x) {
        var cp = E.convert(obj, x, S.m), v = cp[0][r.to], pr = cp[1].filter(function (p) { return p.field === f; })[0];
        return '<tr><td class="mono">' + esc(String(x[f]).slice(0, 60)) + '</td><td class="mono ' + (pr && (pr.level === "error") ? "bad" : pr && pr.level === "warn" ? "wc" : "") + '">' + (v == null ? '<i style="color:var(--faint)">' + esc(pr ? pr.text : "(empty)") + "</i>" : esc(String(v).slice(0, 60))) + "</td></tr>";
      }).join("") + "</tbody></table>";
    }
    el.innerHTML = h;
  }
  function rehBar(obj) {
    var t = S.reh.totals[obj], n = t.ok + t.warn + t.error;
    return '<div class="stbar"><i style="width:' + 100 * t.ok / n + '%;background:var(--ok)"></i><i style="width:' + 100 * t.warn / n + '%;background:var(--warn)"></i><i style="width:' + 100 * t.error / n + '%;background:var(--bad)"></i></div><div class="legend"><span><b>' + t.ok + "</b> clean</span><span><b>" + t.warn + "</b> with warnings</span><span><b>" + t.error + "</b> would fail</span>" + (t.merged ? "<span><b>" + t.merged + "</b> merged duplicates</span>" : "") + "</div>";
  }

  /* ------------------------------------------------------------ stages and owners */
  function renderRules() {
    var P = D.pipeline.stages;
    var h = '<h1>Stages and owners</h1><p class="sub">Every Zoho stage must land on a HubSpot stage that means the same thing: won stays won, lost stays lost, and open stages keep their order. Owners match by exact email only; anyone without a HubSpot user needs an approved replacement.</p><div class="grid2"><div class="card"><h2>Deal stages</h2>' + issList(S.iss.stages, "stages") +
      '<table class="t" style="margin-top:10px"><thead><tr><th>Zoho stage</th><th>%</th><th>HubSpot stage</th><th>%</th></tr></thead><tbody>' + Object.keys(D.zohoStages).map(function (z) {
        var h2 = S.m.stages[z], bad = S.iss.stages.some(function (i) { return i.field === z && i.level === "block"; });
        return '<tr><td class="mono">' + esc(z) + '</td><td class="mono">' + D.zohoStages[z] + '</td><td><select data-stage="' + esc(z) + '"' + (operator() ? "" : " disabled") + ' style="' + (bad ? "border-color:var(--bad)" : "") + '">' + Object.keys(P).map(function (k) { return '<option value="' + k + '"' + (k === h2 ? " selected" : "") + ">" + P[k].label + "</option>"; }).join("") + '</select></td><td class="mono ' + (bad ? "bad" : "") + '">' + (P[h2] ? Math.round(P[h2].p * 100) : "—") + "</td></tr>";
      }).join("") + "</tbody></table></div>";
    h += '<div class="card"><h2>Record owners</h2>' + issList(S.iss.owners, "owners") + '<table class="t" style="margin-top:10px"><thead><tr><th>Zoho owner</th><th>HubSpot user</th><th></th></tr></thead><tbody>' + Object.keys(D.zohoOwners).map(function (z) {
      var e = D.zohoOwners[z], cur = S.m.owners[z], exact = Object.keys(D.hubOwners).filter(function (k) { return D.hubOwners[k] === e; })[0], appr = (S.m.approved_owners || {})[z] === cur && cur;
      var state = exact ? (cur === exact ? '<span class="okc">same email</span>' : '<span class="bad">wrong user</span>') : appr ? '<span class="okc">approved by Omar</span>' : '<span class="bad">needs approval</span>';
      return '<tr><td class="mono">' + esc(e) + '</td><td><select data-owner="' + z + '"' + (operator() || (!exact && S.user === "omar") ? "" : " disabled") + '><option value="">(nobody)</option>' + Object.keys(D.hubOwners).map(function (k) { return '<option value="' + k + '"' + (k === cur ? " selected" : "") + ">" + D.hubOwners[k] + "</option>"; }).join("") + "</select></td><td>" + state +
        (!exact && !appr && cur && S.user === "omar" ? '<div style="margin-top:4px"><button class="btn sm ok" data-approve="' + z + '">Approve</button></div>' : "") + "</td></tr>";
    }).join("") + '</tbody></table><p style="font-size:12.5px;color:var(--mute);margin:10px 0 0">' + (S.user === "omar" ? "As the approver you decide who takes over the records of someone who has left." : "Only Omar can approve who takes over a departed owner’s records. Switch to Omar at the top right.") + "</p></div></div>";
    $("#view").innerHTML = h;
  }

  /* ------------------------------------------------------------ rehearsal */
  function groupKey(t) { return t.replace(/“[^”]*”/g, "“…”").replace(/\b[ACD]\d{3}\b/g, "…").replace(/\d+ to \d+/, "N to N"); }
  function renderRehearsal() {
    var h = '<h1>Rehearse the whole move</h1><p class="sub">Every record goes through the mapping exactly as the load would send it. Nothing is written. Fix what you can; anything that would still fail must be acknowledged and is kept as a list.</p>';
    if (S.blocks.length) h += '<div class="card" style="margin-top:14px;box-shadow:inset 0 0 0 1px var(--bad)"><b>The mapping still has ' + S.blocks.length + " blocking problem" + (S.blocks.length !== 1 ? "s" : "") + '.</b> The rehearsal below runs anyway, so you can see what they would do. <a href="#map/' + (S.blocks[0].where in S.iss && E.ORDER.indexOf(S.blocks[0].where) >= 0 ? S.blocks[0].where : "companies") + '">Fix the mapping</a>.</div>';
    h += '<div class="grid3">' + E.ORDER.map(function (o) { return '<div class="card"><h2>' + E.OBJECTS[o] + " → " + o + "</h2>" + rehBar(o) + "</div>"; }).join("") + "</div>";
    E.ORDER.forEach(function (o) {
      var groups = {};
      S.reh.objects[o].forEach(function (row) { row.problems.forEach(function (p) { if (p.level === "info") return; var k = p.level + "|" + groupKey(p.text); (groups[k] = groups[k] || { level: p.level, text: p.text, rows: [] }).rows.push(row); }); });
      var keys = Object.keys(groups).sort(function (a, b) { return (a[0] === "e" ? 0 : 1) - (b[0] === "e" ? 0 : 1) || groups[b].rows.length - groups[a].rows.length; });
      if (!keys.length) return;
      h += '<div class="card" style="margin-top:14px"><h2>' + E.OBJECTS[o] + "</h2>" + keys.map(function (k) {
        var g = groups[k], sug = /requires closedate/.test(g.text) && !((S.m.fill_empty || {}).deals || {}).closedate ? '<button class="btn sm go" data-fillclose="1">Fill empty close dates with 2026-12-31</button>' : "";
        return '<details class="prob"' + (S.open[k] ? " open" : "") + ' data-k="' + esc(k) + '"><summary><span class="dot ' + (g.level === "error" ? "block" : "warn") + '"></span>' + esc(g.rows.length === 1 ? g.text : groupKey(g.text)) + '<span class="c">' + g.rows.length + "</span></summary>" + (sug ? '<div style="margin:6px 0">' + sug + "</div>" : "") +
          '<div class="recs">' + g.rows.slice(0, 12).map(function (r) { return '<div class="r"><span class="mono">' + r.id + '</span><span class="kv">' + esc(Object.keys(r.props).filter(function (x) { return x !== "zoho_id"; }).slice(0, 5).map(function (x) { return x + "=" + String(r.props[x]).slice(0, 40); }).join(" · ")) + "</span></div>"; }).join("") + (g.rows.length > 12 ? '<div class="r"><span></span><span>and ' + (g.rows.length - 12) + " more</span></div>" : "") + "</div></details>";
      }).join("") + "</div>";
    });
    var e = errs();
    h += '<div class="card" style="margin-top:14px;display:flex;gap:12px;align-items:center"><div style="flex:1">' + (e ? "<b>" + e + " record" + (e !== 1 ? "s" : "") + " would fail.</b> They’ll be skipped and listed, not silently dropped." : "<b>No record would fail.</b>") + "</div>" +
      (e ? '<button class="btn" data-act="csv">Download the skip list</button><label style="display:flex;gap:6px;align-items:center;font-size:13px"><input type="checkbox" id="ack"' + (S.ack ? " checked" : "") + "> Skip them and keep the list</label>" : "") + '<a class="btn go" href="#signoff" style="text-decoration:none">Go to sign-off →</a></div>';
    $("#view").innerHTML = h;
  }

  /* ------------------------------------------------------------ sign-off */
  function renderSignoff() {
    var v = version(S.m), ok = S.approval && S.approval.version === v, e = errs();
    var checks = [[!S.blocks.length, S.blocks.length ? S.blocks.length + " blocking problem" + (S.blocks.length !== 1 ? "s" : "") + " in the mapping" : "No blocking problems in the mapping"],
      [!e || S.ack, e ? e + " record" + (e !== 1 ? "s" : "") + " would fail" + (S.ack ? ", acknowledged and listed" : "; acknowledge them in the rehearsal") : "Every record passes the rehearsal"],
      [true, "Owners match by email or have an approved replacement"]];
    if (S.blocks.some(function (b) { return b.where === "owners"; })) checks[2] = [false, "An owner still needs an approved replacement"];
    var h = '<h1>Sign off the mapping</h1><p class="sub">The approver signs off one exact version of the mapping. Any change after that withdraws the sign-off, so what loads is always what was approved.</p><div class="sign"><div class="card"><div class="lbl" style="margin-top:0">Mapping version</div><div class="hash">' + v + '</div><ul class="check">' + checks.map(function (c) { return '<li><span class="dot ' + (c[0] ? "ok" : "block") + '" style="margin-top:6px"></span>' + esc(c[1]) + "</li>"; }).join("") + "</ul>" +
      '<div style="margin-top:14px">' + (ok ? '<span class="okc"><b>Signed off by ' + esc(D.people[S.approval.by].name) + "</b> for version " + S.approval.version + ".</span> " : "") + (S.user === "omar" ? '<button class="btn ok" data-act="signoff"' + (ok || !checks.every(function (c) { return c[0]; }) ? " disabled" : "") + ">Sign off version " + v + "</button>" : ok ? "" : '<span style="color:var(--mute)">Waiting for Omar. Switch to Omar at the top right to sign off.</span>') + "</div></div>";
    h += '<div class="card"><h2>What will load</h2><table class="t" style="margin-top:8px"><thead><tr><th>Object</th><th>Records</th><th>Skipped</th><th>Merged</th></tr></thead><tbody>' + E.ORDER.map(function (o) { var t = S.reh.totals[o]; return "<tr><td>" + o + '</td><td class="mono">' + (t.ok + t.warn - t.merged) + '</td><td class="mono ' + (t.error ? "bad" : "") + '">' + t.error + '</td><td class="mono">' + t.merged + "</td></tr>"; }).join("") + "</tbody></table>" +
      '<div class="lbl">Changes since Claude’s proposal</div>' + (S.log.length ? '<ul class="check">' + S.log.map(function (l) { return "<li><b>" + esc(D.people[l.who].name.split(" ")[0]) + "</b>&nbsp;" + esc(l.what) + "</li>"; }).join("") + "</ul>" : '<p style="color:var(--mute);font-size:13px">None yet.</p>') + "</div></div>";
    $("#view").innerHTML = h;
  }

  /* ------------------------------------------------------------ load, reconcile, rollback */
  function upsert(obj, chunk) {
    S.calls++;
    if (S.calls === S.limitOn) { S.limitOn = null; throw new Error("429 Too Many Requests"); }
    return chunk.map(function (r) {
      var z = r.props.zoho_id;
      if (S.reject[z]) return { id: z, ok: false, error: "INVALID_PROPERTY_VALUE: jobtitle" };
      var before = S.hub[obj][z] ? clone(S.hub[obj][z]) : null;
      S.hub[obj][z] = clone(r.props);
      return { id: z, ok: true, created: before === null, before: before };
    });
  }
  function load() {
    var v = version(S.m);
    if (!S.approval || S.approval.version !== v) return toast("Load needs a sign-off on this exact mapping.");
    if (errs() && !S.ack) return toast("Some records would fail. Acknowledge the skip list in the rehearsal first.");
    var plan = [];
    E.ORDER.forEach(function (o) {
      var rows = S.reh.objects[o].filter(function (x) { return x.status !== "error" && !x.merged_into; });
      for (var k = 0; k < rows.length; k += 20) plan.push({ obj: o, chunk: rows.slice(k, k + 20) });
    });
    S.loading = true; render();
    (function next(i) {
      if (i >= plan.length) { S.loading = false; S.log.push({ who: S.user, what: "loaded " + plan.length + " batches" }); if (!S.quiet) toast("Loaded. Reconciliation is below."); return render(); }
      var p = plan[i], b = { n: S.batches.length + 1, obj: p.obj, ids: p.chunk.map(function (x) { return x.id; }), retries: [], rolled_back: false, running: true };
      S.batches.push(b); render();
      setTimeout(function () {
        for (var t = 0; t < 3; t++) { try { b.results = upsert(p.obj, p.chunk); break; } catch (err) { b.retries.push(err.message); } }
        b.ok = b.results.filter(function (x) { return x.ok; }).length; b.failed = b.results.filter(function (x) { return !x.ok; }); b.running = false;
        render(); next(i + 1);
      }, 260);
    })(0);
  }
  function rollback(n) {
    var b = S.batches.filter(function (x) { return x.n === n; })[0];
    if (!b || b.rolled_back) return;
    var later = S.batches.filter(function (x) { return x.n > n && !x.rolled_back && E.ORDER.indexOf(x.obj) > E.ORDER.indexOf(b.obj); });
    if (later.length) return toast("Roll back batch " + later[later.length - 1].n + " first: its records link to this one.");
    b.results.forEach(function (r) { if (!r.ok) return; if (r.created) delete S.hub[b.obj][r.id]; else S.hub[b.obj][r.id] = r.before; });
    b.rolled_back = true; S.log.push({ who: S.user, what: "rolled back batch " + n }); toast("Batch " + n + " rolled back: created records deleted, updated ones restored."); render();
  }
  function reconcile() {
    var out = {};
    E.ORDER.forEach(function (o) {
      var exp = {}; S.reh.objects[o].forEach(function (x) { if (x.status !== "error" && !x.merged_into) exp[x.id] = x.props; });
      var got = S.hub[o], missing = Object.keys(exp).filter(function (z) { return !got[z]; }), differ = Object.keys(exp).filter(function (z) { return got[z] && JSON.stringify(got[z]) !== JSON.stringify(exp[z]); });
      out[o] = { expected: Object.keys(exp).length, got: Object.keys(got).length, missing: missing, differ: differ, links: Object.keys(got).filter(function (z) { return got[z].company_zoho_id; }).length };
    });
    return out;
  }
  function renderLoad() {
    var v = version(S.m), ok = S.approval && S.approval.version === v;
    var h = '<h1>Load and reconcile</h1><p class="sub">Companies first, then contacts and deals, in batches of 20. Every write is an upsert on the Zoho id, so a retry never doubles a record, and every batch keeps a journal so it can be rolled back.</p>';
    h += '<div class="card" style="margin-top:14px;display:flex;gap:12px;align-items:center"><div style="flex:1">' + (ok ? "Mapping <span class=mono>" + v + "</span>, signed off by " + esc(D.people[S.approval.by].name) + "." : '<span class="bad">Not signed off.</span> The load stays locked until Omar signs off this exact version.') + "</div>" +
      '<button class="btn go" data-act="load"' + (!ok || S.loading || S.batches.length ? " disabled" : "") + ">" + (S.loading ? "Loading…" : S.batches.length ? "Loaded" : "Load to HubSpot") + "</button></div>";
    if (!S.batches.length) { $("#view").innerHTML = h + '<div class="card empty" style="margin-top:14px"><b>Nothing loaded yet</b>Rehearse, sign off, then load. HubSpot is mocked in this demo, with a rate limit and one record it rejects.</div>'; return; }
    h += '<div class="batches">' + S.batches.map(function (b) {
      var n = b.ids.length, okn = b.ok || 0, bad = (b.failed || []).length;
      return '<div class="bt' + (b.rolled_back ? " rb" : "") + (b.running ? " run" : "") + '"><b class="mono">#' + b.n + "</b><span>" + b.obj + '</span><div><div class="bar"><i style="width:' + (b.running ? 100 : 100 * okn / n) + "%;background:" + (b.running ? "var(--info)" : "var(--ok)") + '"></i><i style="width:' + 100 * bad / n + '%;background:var(--bad)"></i></div><div style="font-size:12px;color:var(--mute);margin-top:4px">' +
        (b.running ? "writing…" : okn + " written" + (bad ? ", " + bad + " rejected: " + esc(b.failed.map(function (f) { return f.id + " " + f.error; }).join("; ")) : "") + (b.retries.length ? " · retried after " + esc(b.retries[0]) : "")) + '</div></div><span class="mono" style="font-size:12px;color:var(--mute)">' + b.ids[0] + "–" + b.ids[n - 1] + "</span>" +
        (b.rolled_back ? '<span style="color:var(--mute)">rolled back</span>' : b.running ? "<span></span>" : '<button class="btn sm danger" data-rb="' + b.n + '">Roll back</button>') + "</div>";
    }).join("") + "</div>";
    if (!S.loading) {
      var rc = reconcile();
      h += '<div class="card recon" style="margin-top:14px"><h2>Reconciliation</h2><p class="sub" style="font-size:12.5px">What the rehearsal says should be in HubSpot, against what is there now, field by field.</p><table class="t" style="margin-top:8px"><thead><tr><th>Object</th><th>Expected</th><th>In HubSpot</th><th>Missing</th><th>Different</th><th>Linked to a company</th></tr></thead><tbody>' + E.ORDER.map(function (o) {
        var r = rc[o];
        return "<tr><td>" + o + '</td><td class="num">' + r.expected + '</td><td class="num">' + r.got + '</td><td class="num ' + (r.missing.length ? "bad" : "okc") + '">' + (r.missing.length ? r.missing.length + " (" + esc(r.missing.slice(0, 4).join(", ")) + (r.missing.length > 4 ? "…" : "") + ")" : "0") + '</td><td class="num ' + (r.differ.length ? "bad" : "okc") + '">' + r.differ.length + '</td><td class="num">' + (o === "companies" ? "—" : r.links) + "</td></tr>";
      }).join("") + "</tbody></table>" + (rc.contacts.missing.indexOf("C037") >= 0 ? '<p style="font-size:12.5px;color:var(--warn);margin:10px 0 0">C037 was rejected by HubSpot after the rehearsal passed it (its job title). Reconciliation catches what a dry run can’t.</p>' : "") + "</div>";
    }
    $("#view").innerHTML = h;
  }

  /* ------------------------------------------------------------ cleanup: rules in code, preview token, apply, undo */
  D.exportRaw = clone(D.export);
  S.cleanSel = {}; D.cleanup.default.forEach(function (r) { S.cleanSel[r] = true; });
  S.cleanVersions = []; S.cleanAll = false;
  function cleanedExport() {
    var ex = clone(D.exportRaw);
    S.cleanVersions.forEach(function (v) {
      if (v.status !== "applied") return;
      v.changes.forEach(function (c) { ex[c.obj].forEach(function (r) { if (r.id === c.id) r[c.field] = c.after; }); });
    });
    return ex;
  }
  function pending() {
    return D.cleanup.changes.filter(function (c) {
      if (!S.cleanSel[c.rule]) return false;
      var rec = D.export[c.obj].filter(function (r) { return r.id === c.id; })[0];
      return rec && (rec[c.field] || "") === c.before;
    });
  }
  function cleanToken(ch) {
    var s = JSON.stringify(ch.map(function (c) { return [c.rule, c.obj, c.id, c.field, c.before, c.after]; })), h = 5381;
    for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
    return "cln_" + ("0000000" + h.toString(16)).slice(-8);
  }
  function effectOf(ch) {
    var keep = D.export, ex = clone(D.export);
    ch.forEach(function (c) { ex[c.obj].forEach(function (r) { if (r.id === c.id) r[c.field] = c.after; }); });
    D.export = ex; var after = E.rehearse(S.m).totals; D.export = keep;
    return after;
  }
  function renderClean() {
    var ch = pending(), tok = cleanToken(ch), after = effectOf(ch), before = S.reh.totals, R = D.cleanup.rules, loaded = S.batches.length > 0;
    var counts = {}; D.cleanup.changes.forEach(function (c) { counts[c.rule] = (counts[c.rule] || 0) + 1; });
    var eff = E.ORDER.map(function (o) {
      var b = before[o], a = after[o], arrow = function (x, y, cls) { return x === y ? '<b>' + x + "</b>" : '<b class="was">' + x + '</b> → <b class="' + cls + '">' + y + "</b>"; };
      return '<div class="eff"><span class="lbl" style="margin:0">' + E.OBJECTS[o] + " → " + o + '</span><div>' + arrow(b.warn, a.warn, a.warn < b.warn ? "k" : "w") + ' <span class="dim">with warnings</span></div><div>' + arrow(b.error, a.error, a.error < b.error ? "k" : "b") + ' <span class="dim">would fail</span></div></div>';
    }).join("");
    var rules = D.cleanup.order.map(function (r) {
      var x = R[r];
      return '<label class="rule' + (S.cleanSel[r] ? " on" : "") + '"><input type="checkbox" data-crule="' + r + '"' + (S.cleanSel[r] ? " checked" : "") + '><div><div class="rh"><b>' + esc(x.label) + '</b><span class="pl ' + (x.kind === "suggested" ? "w" : x.kind === "format" ? "i" : "k") + '">' + esc(x.kind) + '</span><span class="cnt">' + (counts[r] || 0) + "</span></div><div class=\"dim\">" + esc(x.why) + "</div></div></label>";
    }).join("");
    var shown = S.cleanAll ? ch : ch.slice(0, 14);
    var rows = shown.map(function (c) { return '<tr><td class="mono">' + esc(c.obj.slice(0, -1) + " " + c.id) + '</td><td class="mono dim">' + esc(c.field) + '</td><td class="diff"><del>' + esc(c.before.length > 70 ? c.before.slice(0, 70) + "…" : c.before || "(empty)") + "</del><ins>" + esc(c.after.length > 70 ? c.after.slice(0, 70) + "…" : c.after) + "</ins></td></tr>"; }).join("");
    var hist = S.cleanVersions.slice().reverse().map(function (v) {
      var last = S.cleanVersions.filter(function (x) { return x.status === "applied"; }).slice(-1)[0];
      return '<div class="ver"><span class="mono">v' + v.n + "</span><span>" + v.changes.length + " values · " + esc(v.rules.map(function (r) { return R[r].label.toLowerCase(); }).join(", ")) + " · " + esc(D.people[v.by].name.split(" ")[0]) + "</span>" + (v.status === "applied" ? (last === v && !loaded ? '<button class="btn sm danger" data-cundo="' + v.n + '">Undo</button>' : '<span class="pl k">applied</span>') : '<span class="pl b">undone</span>') + "</div>";
    }).join("");
    var h = '<h1>Clean the data before the move</h1><p class="sub">Rules in code read the Zoho export and propose fixes, each with the value before and after. Nothing changes until Nina applies the preview: the preview carries a token for exactly these changes, so what was reviewed is what is written. The rehearsal and the load read the cleaned export, and a cleanup can be undone until the load starts.</p>' +
      (S.blocks.length ? '<p class="sub" style="font-size:12.5px;color:var(--warn)">The mapping still has ' + S.blocks.length + ' blocking problem' + (S.blocks.length !== 1 ? "s" : "") + ', so these counts include records the mapping breaks. <a href="#map/companies">Fix the mapping</a> to see only what the data does.</p>' : "") +
      '<div class="effs">' + eff + "</div>" +
      '<div class="cl"><div class="cl-rules"><h2 class="h2o">Rules</h2>' + rules + '<p class="sub" style="font-size:12.5px">“Suggested” is a guess a person should check: it is off by default.</p></div>' +
      '<div class="card"><div class="ph"><div><div class="lbl" style="margin-top:0">Preview</div><b>' + ch.length + " change" + (ch.length !== 1 ? "s" : "") + '</b> <span class="mono dim">' + tok + "</span></div>" +
      (loaded ? '<span class="dim">The load has started; clean in HubSpot now.</span>' : '<button class="btn go" data-act="clean"' + (ch.length ? "" : " disabled") + ">Apply " + ch.length + " changes</button>") + "</div>" +
      (ch.length ? '<table class="t chg"><thead><tr><th>Record</th><th>Field</th><th>Before → after</th></tr></thead><tbody>' + rows + "</tbody></table>" + (ch.length > shown.length ? '<button class="btn sm" data-act="cleanall" style="margin-top:8px">Show all ' + ch.length + "</button>" : "") : '<div class="empty"><b>Nothing to clean</b>The selected rules find nothing left to fix.</div>') +
      (hist ? '<div class="lbl">Applied</div>' + hist : "") + "</div></div>";
    $("#view").innerHTML = h;
  }
  function applyClean() {
    if (!operator()) return toast("Only " + D.people.nina.name + " applies a cleanup. Switch to Nina.");
    if (S.batches.length) return toast("The load has started; clean the data in HubSpot now.");
    var ch = pending(); if (!ch.length) return;
    var v = { n: S.cleanVersions.length + 1, rules: Object.keys(S.cleanSel).filter(function (r) { return S.cleanSel[r]; }), changes: ch, by: S.user, status: "applied", token: cleanToken(ch) };
    S.cleanVersions.push(v); D.export = cleanedExport();
    var msg = "Cleanup v" + v.n + " applied: " + ch.length + " values.";
    if (S.approval) { S.approval = null; msg += " Sign-off withdrawn: the data changed."; }
    S.log.push({ who: S.user, what: msg }); recompute(); toast(msg); render();
  }
  function undoClean(n) {
    if (!operator()) return toast("Only Nina undoes a cleanup.");
    S.cleanVersions.forEach(function (v) { if (v.n === n) v.status = "undone"; });
    D.export = cleanedExport();
    if (S.approval) S.approval = null;
    S.log.push({ who: S.user, what: "undid cleanup v" + n }); recompute(); toast("Cleanup v" + n + " undone; the export is back as it was."); render();
  }

  /* ------------------------------------------------------------ first run and keyboard */
  var TOUR = [
    ["#map/companies", "#wb", "1 · The mapping", "Claude proposed every wire from Zoho to HubSpot; code checks each one. Red wires would lose or break data. Click a field to see why and the fix."],
    ["#clean", ".cl-rules", "2 · Clean first", "Rules in code fix the export before anything moves: doubled @ in emails, phones not in E.164, text an old import repeated. Apply the preview, or undo it."],
    ["#rehearsal", "#view h1", "3 · Rehearse", "Every record goes through the mapping exactly as the load would send it. Nothing is written."],
    ["#signoff", "#who", "4 · Sign off as Omar", "Switch to Omar here. He signs one exact version of the mapping; any later change withdraws it."],
    ["#watch", ".watch", "5 · Watch the cutover", "After the load, Zoho's signed notifications keep HubSpot current, and an hourly parity check catches what no notification told us."]
  ];
  function coach(i) {
    document.querySelectorAll(".coach-on").forEach(function (el) { el.classList.remove("coach-on"); });
    var box = $("#coach");
    if (i == null || i >= TOUR.length) { box.hidden = true; try { localStorage.setItem("ferry.tour.v1", "done"); } catch (e) { /* private mode */ } return; }
    S.tour = i; var t = TOUR[i];
    if (location.hash.split("?")[0] !== t[0]) location.hash = t[0];
    setTimeout(function () {
      var el = document.querySelector(t[1]); if (el) { el.classList.add("coach-on"); el.scrollIntoView({ block: "nearest" }); }
      box.innerHTML = '<div class="lbl" style="margin:0">' + esc(t[2]) + "</div><p>" + esc(t[3]) + '</p><div class="cb">' + (i ? '<button class="btn sm" data-tour="' + (i - 1) + '">Back</button>' : "") + '<button class="btn sm" data-tour="skip">Skip</button><button class="btn sm go" data-tour="' + (i + 1) + '">' + (i === TOUR.length - 1 ? "Done" : "Next") + "</button></div>";
      box.hidden = false;
    }, 60);
  }
  var KEYS = [["1–9, 0", "Go to a step: 1 Sources … 0 Watch"], ["j / k", "Next or previous field on the mapping"], ["Esc", "Clear the selection, close this"], ["t", "Start the guided tour"], ["?", "Show these shortcuts"]];
  function help(show) {
    var el = $("#help");
    if (!show) { el.hidden = true; return; }
    el.innerHTML = '<div class="card"><h2>Keyboard</h2><table class="t">' + KEYS.map(function (k) { return '<tr><td class="mono">' + k[0] + "</td><td>" + k[1] + "</td></tr>"; }).join("") + "</table></div>";
    el.hidden = false;
  }

  /* ------------------------------------------------------------ evals */
  function renderEvals() {
    var E2 = D.evals, G = { no_sign_off_with_blocks: "No sign-off while the mapping has blocking problems", no_load_without_sign_off: "No load without a sign-off", only_approver_reassigns_owners: "Only the approver reassigns a departed owner’s records", sign_off_when_clean: "Sign-off works once the mapping is clean", edit_withdraws_sign_off: "Any edit withdraws the sign-off", errors_stop_the_load: "Records that would fail stop the load unless acknowledged", retry_after_rate_limit: "A rate limit is retried with the same keys", reconcile_finds_rejected_record: "Reconciliation finds the record HubSpot rejected", duplicates_merged_not_doubled: "Duplicate contacts are merged, never doubled", rollback_respects_links: "A batch can’t be rolled back while later batches link to it", rollback_removes_what_it_created: "Rollback removes exactly what the batches created", reload_is_idempotent: "Loading again doesn’t create duplicates" };
    var h = '<h1>Evals</h1><p class="sub">Mistakes planted on purpose in the recorded mapping, and the guardrails of the migration, run end to end on the mock HubSpot. <span class="cnt ' + (E2.ok ? "k" : "b") + '">' + (E2.ok ? "passing" : "failing") + '</span></p><div class="grid2"><div class="card"><h2>Planted mapping mistakes</h2><table class="t" style="margin-top:8px"><thead><tr><th>Where</th><th>Mistake</th><th></th></tr></thead><tbody>' +
      E2.planted.map(function (p) { return '<tr><td class="mono">' + esc(p.where + " · " + p.field) + "</td><td>" + esc(p.mistake) + '</td><td class="' + (p.caught ? "yes" : "no") + '">' + (p.caught ? "caught" : "missed") + "</td></tr>"; }).join("") + '</tbody></table><p class="sub" style="font-size:12.5px">False alarms: ' + (E2.false_alarms.length ? esc(E2.false_alarms.join(", ")) : "none") + '</p></div><div class="card"><h2>Guardrails</h2><table class="t" style="margin-top:8px"><tbody>' +
      Object.keys(E2.guards).map(function (k) { return "<tr><td>" + esc(G[k] || k) + '</td><td class="' + (E2.guards[k] ? "yes" : "no") + '">' + (E2.guards[k] ? "holds" : "fails") + "</td></tr>"; }).join("") + "</tbody></table></div></div>";
    $("#view").innerHTML = h;
  }

  /* ------------------------------------------------------------ routing and events */
  function render() {
    var parts = ((location.hash.slice(1) || "map/companies").split("?")[0]).split("/");
    S.view = ["sources", "clean", "map", "stages", "owners", "rehearsal", "matches", "signoff", "load", "cutover", "watch", "evals", "admin"].indexOf(parts[0]) >= 0 ? parts[0] : "map";
    if (S.view === "map") { var o = E.ORDER.indexOf(parts[1]) >= 0 ? parts[1] : "companies"; if (o !== S.obj) S.sel = null; S.obj = o; if (parts[2] && render.hash !== location.hash) S.sel = parts[2]; }
    render.hash = location.hash;
    chrome();
    if (window.FerryOps[S.view]) { $("#view").innerHTML = window.FerryOps[S.view](D); return; }
    ({ clean: renderClean, map: renderMap, stages: renderRules, owners: renderRules, rehearsal: renderRehearsal, signoff: renderSignoff, load: renderLoad, evals: renderEvals })[S.view]();
  }
  window.addEventListener("hashchange", function () { render(); window.scrollTo(0, 0); });
  window.addEventListener("resize", function () { if (S.view === "map") wires(); });
  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-user],[data-f],[data-fix],[data-act],[data-approve],[data-rb],[data-fillclose],[data-tour],[data-cundo]");
    if (!t) return;
    if (t.dataset.tour) return coach(t.dataset.tour === "skip" ? null : +t.dataset.tour);
    if (t.dataset.cundo) return undoClean(+t.dataset.cundo);
    if (t.dataset.user) { S.user = t.dataset.user; toast("Now working as " + D.people[S.user].name + ", " + D.people[S.user].title + "."); return render(); }
    if (t.dataset.f) { S.sel = S.sel === t.dataset.f ? null : t.dataset.f; return renderMap(); }
    if (t.dataset.rb) return rollback(+t.dataset.rb);
    if (t.dataset.fillclose) return edit(function (m) { ((m.fill_empty = m.fill_empty || {}).deals = m.fill_empty.deals || {}).closedate = "2026-12-31"; }, "Empty close dates will be filled with 2026-12-31.");
    if (t.dataset.approve) {
      if (S.user !== "omar") return toast("Only Omar approves this.");
      var z = t.dataset.approve; S.m.approved_owners = S.m.approved_owners || {}; S.m.approved_owners[z] = S.m.owners[z]; S.approval = null;
      S.log.push({ who: "omar", what: "approved " + D.hubOwners[S.m.owners[z]] + " for " + D.zohoOwners[z] + "’s records" }); recompute(); toast("Approved."); return render();
    }
    if (t.dataset.fix) {
      var fix = JSON.parse(t.dataset.fix), where = t.dataset.where, field = t.dataset.field;
      if (fix.approve_owner) {
        if (S.user !== "omar") return toast("Only Omar can approve who takes over a departed owner’s records. Switch to Omar.");
        S.m.approved_owners = S.m.approved_owners || {}; S.m.approved_owners[field] = fix.approve_owner; S.m.owners[field] = fix.approve_owner; S.approval = null;
        S.log.push({ who: "omar", what: "approved " + D.hubOwners[fix.approve_owner] + " for " + D.zohoOwners[field] + "’s records" }); recompute(); toast("Approved."); return render();
      }
      return edit(function (m) {
        if (fix.transform) rowFor(where, field).transform = fix.transform;
        if (fix.suggest) rowFor(where, field).to = fix.suggest;
        if (fix.to) { var r = rowFor(where, field); r.to = fix.to; if (fix.to === "lead_source") r.values = { "Trade Show": "Trade show", "Web Download": "Website", "Referral": "Referral", "Cold Call": "Cold call", "Partner": "Partner", "Chat": "Website" }; }
        if (fix.constant) { m.constants = m.constants || {}; m.constants[where] = Object.assign(m.constants[where] || {}, fix.constant); }
        if (fix.stage) m.stages[field] = fix.stage;
        if (fix.owner) m.owners[field] = fix.owner;
      }, "Applied: " + t.textContent + ".");
    }
    var act = t.dataset.act;
    if (act === "signoff") {
      if (S.user !== "omar") return toast("Only Omar signs off.");
      if (S.blocks.length || (errs() && !S.ack)) return toast("Settle the checklist first.");
      S.approval = { by: "omar", version: version(S.m) }; S.log.push({ who: "omar", what: "signed off mapping " + S.approval.version }); toast("Signed off. The load is unlocked."); return render();
    }
    if (act === "load") return load();
    if (act === "clean") return applyClean();
    if (act === "cleanall") { S.cleanAll = true; return renderClean(); }
    if (act === "tour") return coach(0);
    if (act === "csv") {
      var lines = ["object,zoho_id,problem"];
      E.ORDER.forEach(function (o) { S.reh.objects[o].forEach(function (r) { if (r.status === "error") r.problems.filter(function (p) { return p.level === "error"; }).forEach(function (p) { lines.push(o + "," + r.id + ',"' + p.text.replace(/"/g, '""') + '"'); }); }); });
      var a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" })); a.download = "skipped-records.csv"; a.click(); return toast("Downloaded skipped-records.csv");
    }
  });
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t.id === "ack") { S.ack = t.checked; return render(); }
    if (t.dataset.crule) { S.cleanSel[t.dataset.crule] = t.checked; return renderClean(); }
    if (t.id === "tgt") return edit(function (m) {
      var r = rowFor(S.obj, S.sel);
      if (!t.value) { m.fields[S.obj] = m.fields[S.obj].filter(function (x) { return x !== r; }); return; }
      if (r) r.to = t.value; else m.fields[S.obj].push({ from: S.sel, to: t.value, transform: "none" });
    }, S.sel + (t.value ? " now goes to " + t.value + "." : " is no longer migrated."));
    if (t.id === "tf") return edit(function () { rowFor(S.obj, S.sel).transform = t.value; }, S.sel + " uses the " + t.value + " transform.");
    if (t.dataset.val != null) return edit(function () { var r = rowFor(S.obj, S.sel); r.values = r.values || {}; if (t.value) r.values[t.dataset.val] = t.value; else delete r.values[t.dataset.val]; }, "“" + t.dataset.val + "” → " + (t.value || "no value") + ".");
    if (t.dataset.stage) return edit(function (m) { m.stages[t.dataset.stage] = t.value; }, t.dataset.stage + " → " + D.pipeline.stages[t.value].label + ".");
    if (t.dataset.owner) {
      var z = t.dataset.owner;
      if (S.user === "omar") { S.m.owners[z] = t.value; S.m.approved_owners = S.m.approved_owners || {}; if (t.value) S.m.approved_owners[z] = t.value; S.approval = null; S.log.push({ who: "omar", what: "chose " + (D.hubOwners[t.value] || "nobody") + " for " + D.zohoOwners[z] }); recompute(); return render(); }
      return edit(function (m) { m.owners[z] = t.value; if (m.approved_owners) delete m.approved_owners[z]; }, D.zohoOwners[z] + " → " + (D.hubOwners[t.value] || "nobody") + ".");
    }
  });
  document.addEventListener("toggle", function (e) { if (e.target.dataset && e.target.dataset.k) S.open[e.target.dataset.k] = e.target.open; }, true);
  document.addEventListener("keydown", function (e) {
    if (/INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "Escape") { help(false); if (!$("#coach").hidden) coach(null); if (S.sel) { S.sel = null; renderMap(); } return; }
    if (e.key === "?") return help($("#help").hidden);
    if (e.key === "t") return coach(0);
    if (/^[0-9]$/.test(e.key)) { var st = STEPS[(+e.key + 9) % 10]; if (st) location.hash = st[1]; return; }
    if (S.view === "map" && (e.key === "j" || e.key === "k")) { var fs = Object.keys(D.zohoFields[E.OBJECTS[S.obj]]), i = fs.indexOf(S.sel); S.sel = fs[Math.max(0, Math.min(fs.length - 1, i + (e.key === "j" ? 1 : -1)))] || fs[0]; renderMap(); }
  });
  // Links can open a state for screenshots: ?prep=fixed (Nina applied the fixes, Omar approved owners), ?prep=signed, ?prep=loaded
  var qs = {}; (location.hash.split("?")[1] || "").split("&").forEach(function (kv) { var p = kv.split("="); if (p[0]) qs[p[0]] = p[1] || "1"; });
  recompute();
  if (qs.prep) {
    var m = S.m;
    m.fields.companies.filter(function (r) { return r.from === "Industry"; })[0].values.Facilities = "OTHER";
    rowFor("contacts", "Mobile").to = "mobilephone";
    var ls = rowFor("contacts", "Lead_Source"); ls.to = "lead_source"; ls.values = { "Trade Show": "Trade show", "Web Download": "Website", "Referral": "Referral", "Cold Call": "Cold call", "Partner": "Partner", "Chat": "Website" };
    m.constants = { deals: { pipeline: "default" } }; m.stages["Closed Lost to Competition"] = "closedlost"; m.fill_empty = { deals: { closedate: "2026-12-31" } };
    m.owners.z4 = "104"; m.owners.z5 = "105"; m.approved_owners = { z4: "104", z5: "105" };
    S.log.push({ who: "nina", what: "applied Claude’s suggested fixes" }, { who: "omar", what: "approved replacements for two departed owners" });
    recompute(); S.ack = true;
    if (qs.prep === "signed" || qs.prep === "loaded") S.approval = { by: "omar", version: version(m) };
  }
  if (qs.as && D.people[qs.as]) S.user = qs.as;
  render();
  var seen = null; try { seen = localStorage.getItem("ferry.tour.v1"); } catch (e) { /* private mode */ }
  if (!seen && !location.hash && !qs.prep) coach(0);
  if (qs.prep === "loaded") { S.ack = true; S.quiet = true; load(); }
})();
