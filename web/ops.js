/* Ferry: sources, records HubSpot already has, cutover, and the admin view. Built from the Python
   service run in ferry/service.py (demo_run); nothing on these pages is simulated in the browser. */
(function () {
  "use strict";
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); };
  var pre = function (o) { return '<pre class="code">' + esc(typeof o === "string" ? o : JSON.stringify(o, null, 1)) + "</pre>"; };
  var P = { done: "k", applied: "k", "written back": "k", "kept hubspot": "k", "kept source": "k", kept: "k", update: "k", merge: "k", written: "k",
            separate: "i", review: "w", "needs a decision": "w", queued: "i", retry: "w", refused: "b", dead: "b", dropped: "b", "rolled back": "b", denied: "b" };
  var pill = function (s) { return '<span class="pl ' + (P[s] || "i") + '">' + esc(s) + "</span>"; };
  var kpi = function (v, l, c) { return '<div class="kp' + (c ? " " + c : "") + '"><b>' + v + "</b><span>" + l + "</span></div>"; };
  var who = function (D, u) { var x = D.svc.users[u]; return x ? x.name.split(" ")[0] : u; };

  function sources(D) {
    var S = D.svc.sources, cur = D.svc.settings.source, X = D.svc.extract;
    var cards = S.list.map(function (k) {
      var s = S[k];
      return '<div class="card srcc' + (k === cur ? " cur" : "") + '"><div class="srch"><h2>' + esc(s.name) + "</h2>" + (k === cur ? pill("this migration") : '<span class="pl i">same mapping</span>') + "</div>" +
        '<div class="objs">' + ["companies", "contacts", "deals"].map(function (o) { return "<span><i>" + o + "</i><code>" + esc(s.objects[o]) + "</code></span>"; }).join("") + "</div>" +
        '<p class="sub" style="font-size:12.5px;margin-top:10px">' + esc(s.how) + "</p>" +
        (s.losses.length ? '<div class="loss"><b>Lost before Ferry sees it</b>' + s.losses.map(function (l) { return "<div>" + esc(l) + "</div>"; }).join("") + "</div>" : '<div class="loss ok"><b>Nothing lost on the way</b><div>Every field round-trips to the same HubSpot record.</div></div>') + "</div>";
    }).join("");
    var objs = [["Accounts", "Companies"], ["Contacts", "Contacts"], ["Deals", "Deals"]].map(function (o) {
      var f = S.fields.salesforce[o[0]];
      return '<div class="card"><h2>' + o[1] + '</h2><table class="t" style="margin-top:8px"><thead><tr><th>Zoho</th><th>Salesforce</th><th>Pipedrive</th></tr></thead><tbody>' +
        Object.keys(f).map(function (k) { return '<tr><td class="mono s">' + esc(k) + '</td><td class="mono">' + esc(f[k]) + '</td><td class="mono">' + esc(S.fields.pipedrive[o[0]][k]) + "</td></tr>"; }).join("") + "</tbody></table></div>";
    }).join("");
    var samples = S.list.map(function (k) { return '<div class="card"><h2>' + esc(S[k].name) + ' <span class="mono" style="color:var(--mute);font-weight:500">· ' + esc(S[k].objects.contacts) + "</span></h2>" + pre(S[k].sample.contacts) + "</div>"; }).join("");
    return '<h1>Where the data comes from</h1><p class="sub">Ferry reads Zoho CRM, Salesforce or Pipedrive, each in its own export shape, and turns every record into one shape before the mapping, the rehearsal and the load. The same company moved from any of the three lands as the same HubSpot records; the tests check every record. What a source already lost (Salesforce cuts long job titles) is named, not hidden.</p>' +
      '<div class="xrun"><span class="mono">extract</span> ' + esc(S[X.source].name) + ": " + Object.keys(X.counts).map(function (k) { return "<b>" + X.counts[k] + "</b> " + esc(k); }).join(" · ") + ' <span class="retry">↻ first call hit “' + esc(D.svc.extract_error) + '”, retried with backoff</span></div>' +
      '<div class="grid3">' + cards + '</div><h2 style="margin:26px 0 2px">One field list, three dialects</h2><p class="sub">Canonical names on the left; custom fields in Pipedrive use hashed keys and option ids, stages are numbered with won and lost as a status.</p><div class="grid3">' + objs + '</div>' +
      '<h2 style="margin:26px 0 2px">The same contact, as each source sends it</h2><div class="grid3">' + samples + "</div>";
  }

  function matches(D) {
    var M = D.svc.matches, rc = D.svc.reconcile, all = [];
    ["companies", "contacts"].forEach(function (o) { M.matches[o].forEach(function (m) { all.push([o, m]); }); });
    var dec = function (a) { return all.filter(function (x) { return x[1].action === a; }).length; };
    var rows = all.map(function (x) {
      var m = x[1], d = D.svc.match_who[m.id];
      return "<tr><td>" + esc(x[0].slice(0, -1)) + '</td><td><b>' + esc(m.name) + '</b><div class="mono dim">' + esc(m.id) + '</div></td><td class="arr">→</td><td><b>' + esc(m.hs_name) + '</b><div class="mono dim">HubSpot ' + esc(m.hs_id) + "</div></td><td>" + esc(m.reason) + "</td><td>" + pill(m.action) +
        (d ? '<div class="dim" style="margin-top:3px">' + esc(who(D, d)) + "</div>" : m.action === "update" ? '<div class="dim" style="margin-top:3px">exact, by code</div>' : "") + "</td></tr>";
    }).join("");
    var c005 = D.svc.c005;
    return '<h1>Records HubSpot already has</h1><p class="sub">The portal is rarely empty on migration day: marketing has contacts from forms, someone imported a trade-show list. Before the load, every company is matched by domain and every contact by email; an exact match updates the HubSpot record instead of creating a second one. A likely match (same name and city, same name at the same company) waits for a person. The load does not start while one is open.</p>' +
      '<div class="kps">' + kpi(dec("update"), "exact matches, updated") + kpi(dec("merge"), "likely, merged by a person") + kpi(dec("separate"), "likely, kept separate") + kpi(M.untouched.companies.length + M.untouched.contacts.length, "HubSpot records untouched") + kpi(rc.contacts.kept_hubspot_fields, "contacts kept HubSpot-only fields", "k") + "</div>" +
      '<div class="card" style="margin-top:16px;padding:6px 12px"><table class="t mt"><thead><tr><th>Object</th><th>From Zoho</th><th></th><th>Already in HubSpot</th><th>Why</th><th>Decision</th></tr></thead><tbody>' + rows + "</tbody></table></div>" +
      '<div class="grid2"><div class="card"><h2>Survivorship</h2><table class="t" style="margin-top:8px"><tbody>' + D.svc.rules.map(function (r) { return "<tr><td>" + esc(r[0]) + '</td><td class="s">' + esc(r[1]) + "</td></tr>"; }).join("") + '</tbody></table><p class="sub" style="font-size:12.5px">A match is applied by stamping the Zoho id on the HubSpot record before the load, so the upsert keyed on that id updates it.</p></div>' +
      '<div class="card"><h2>Zoe Silva after the load</h2><p class="sub" style="font-size:12.5px">HubSpot had her as a marketing-qualified lead with an upper-case email. Zoho’s fields won; the lifecycle stage only HubSpot had was kept.</p>' + pre(c005) + "</div></div>";
  }

  function cutover(D) {
    var items = D.svc.delta, K = { update: "Update", create: "New record", conflict: "Conflict", kept: "HubSpot edit", backsync: "Write back" };
    var rows = items.map(function (i) {
      var what = i.kind === "conflict" ? "<code>" + esc(i.prop) + "</code>: Zoho “" + esc(i.source) + "” vs HubSpot “" + esc(i.hubspot) + "”" :
        i.kind === "backsync" ? "HubSpot contact " + esc(i.id) + " from the " + esc(i.via) + " → Zoho Contacts" :
        i.kind === "create" ? "Zoho " + esc(i.id) + " " + esc((i.props.firstname || "") + " " + (i.props.lastname || "")) :
        "<code>" + esc(i.prop) + "</code> → " + esc(i.value);
      var by = i.kind === "conflict" ? i.source_by + " in Zoho, " + i.hub_by + " in HubSpot" : i.by || "";
      return '<tr><td><span class="kd ' + i.kind + '">' + K[i.kind] + '</span></td><td class="mono">' + esc(i.kind === "backsync" ? "" : i.id) + "</td><td>" + what + '</td><td class="dim">' + esc(by) + '</td><td class="mono dim">' + esc((i.at || i.source_at || "").replace("T", " ")) + "</td><td>" + pill(i._status) + "</td></tr>";
    }).join("");
    var cf = items.filter(function (i) { return i.kind === "conflict"; })[0], wb = items.filter(function (i) { return i.kind === "backsync"; });
    return '<h1>Cutover</h1><p class="sub">Between the load and switching Zoho off, people keep working on both sides. The delta run takes every Zoho change after the freeze snapshot (' + esc(D.svc.settings.freeze_at.replace("T", " ")) + ") through the same signed-off mapping and the same keys. A field changed on both sides waits for a decision; a field only HubSpot changed is kept; records created in HubSpot are written back to Zoho, so calling the cutover off loses nothing.</p>" +
      '<div class="card" style="margin-top:16px;padding:6px 12px"><table class="t"><thead><tr><th>Kind</th><th>Record</th><th>What changed</th><th>By</th><th>When</th><th>Status</th></tr></thead><tbody>' + rows + "</tbody></table></div>" +
      '<div class="grid2"><div class="card"><h2>The conflict</h2><div class="vs"><div><i>Zoho · ' + esc(cf.source_by) + " · " + esc(cf.source_at.slice(11)) + "</i><b>" + esc(cf.source) + '</b></div><div class="on"><i>HubSpot · ' + esc(cf.hub_by) + " · " + esc(cf.hub_at.slice(11)) + "</i><b>" + esc(cf.hubspot) + '</b></div></div><p class="sub" style="font-size:12.5px">Nothing was overwritten until Nina chose. She kept HubSpot’s newer title; Omar’s attempt to decide was refused (Operators decide conflicts).</p></div>' +
      '<div class="card"><h2>Writing back to Zoho</h2>' + wb.map(function (w) { return '<div class="wb"><div>' + pill(w._status) + ' <span class="dim">HubSpot ' + esc(w.id) + " · " + esc(w.via) + "</span></div>" + pre(w.record) + (w.problems.length ? '<div class="probs">' + w.problems.map(function (p) { return "<div>" + esc(p) + "</div>"; }).join("") + "</div>" : "") + "</div>"; }).join("") + "</div></div>";
  }

  function admin(D) {
    var S = D.svc, J = S.jobs;
    var jobs = J.map(function (j) {
      var p = j.payload, f = p.obj ? "#" + p.n + " " + p.obj + " · " + p.ids.length : p.source || p.key || "";
      return '<tr><td class="mono">' + j.id + '</td><td class="mono">' + esc(j.kind) + "</td><td>" + pill(j.status) + '</td><td class="mono">' + j.attempts + '</td><td class="mono dim nw">' + esc(f) + '</td><td class="dim">' + esc(j.last_error || "") + "</td></tr>";
    }).join("");
    var aud = S.audit.map(function (a) { return "<tr><td><b>" + esc(a.actor) + '</b> <span class="dim">' + esc(a.role || "") + '</span></td><td class="mono' + (a.action === "denied" || /refused|dead/.test(a.action) ? " bad" : "") + '">' + esc(a.action) + '</td><td class="mono dim">' + esc(a.target || "") + '</td><td class="dim">' + esc(a.detail && Object.keys(a.detail).length ? JSON.stringify(a.detail) : "") + "</td></tr>"; }).join("");
    var mx = Object.keys(S.roles.actions).map(function (p) { return '<tr><td class="mono">' + esc(p) + "</td>" + S.roles.actions[p].map(function (x) { return '<td class="c">' + (x ? '<span class="yes">●</span>' : '<span class="dim">·</span>') + "</td>"; }).join("") + "</tr>"; }).join("");
    var integ = S.integrations.map(function (i) { return "<tr><td><b>" + esc(i.name) + '</b></td><td><span class="pl i">' + esc(i.mode) + '</span></td><td class="mono">' + i.calls + '</td><td class="mono dim">' + esc(i.env.join(" ")) + "</td></tr>"; }).join("");
    var sets = Object.keys(S.settings).map(function (k) { return '<tr><td class="mono">' + esc(k) + '</td><td class="mono">' + esc(S.settings[k]) + "</td></tr>"; }).join("");
    var logs = S.logs.map(function (l) { var r = {}; Object.keys(l).forEach(function (k) { if (["level", "logger", "msg"].indexOf(k) < 0) r[k] = l[k]; }); return '<div class="logline"><b class="' + (l.level === "WARNING" ? "w" : l.level === "ERROR" ? "b" : "") + '">' + esc(l.level) + "</b> " + esc(l.logger) + " " + esc(l.msg) + " <span>" + esc(JSON.stringify(r)) + "</span></div>"; }).join("");
    var denied = S.audit.filter(function (a) { return a.action === "denied"; }).length;
    return '<h1>Admin</h1><p class="sub">Extract, rehearse, match, every load batch, the delta and each write-back are background jobs with idempotency keys. A rate limit is retried with backoff and the same keys; a job that can’t succeed goes to the error queue, where only the Admin retries or drops it. Every action, and every refusal, is in a hash-chained audit log.</p>' +
      '<div class="kps">' + kpi(S.job_counts.done || 0, "jobs done") + kpi(J.filter(function (j) { return j.attempts > 1 && j.status === "done"; }).length, "recovered on retry", "w") + kpi(S.job_counts.dropped || 0, "dropped from the error queue", "b") + kpi(denied, "refused by role", "b") + kpi(S.audit_ok.ok ? "intact" : "broken", "audit chain", S.audit_ok.ok ? "k" : "b") + "</div>" +
      '<div class="adm"><div class="card"><h2>Jobs</h2><table class="t" style="margin-top:8px"><thead><tr><th>#</th><th>Kind</th><th>Status</th><th>Tries</th><th>For</th><th>Last error</th></tr></thead><tbody>' + jobs + "</tbody></table></div>" +
      '<div><div class="card"><h2>Who may do what</h2><table class="t" style="margin-top:8px"><thead><tr><th>Permission</th>' + S.roles.roles.map(function (r) { return '<th class="c">' + esc(r) + "</th>"; }).join("") + "</tr></thead><tbody>" + mx + "</tbody></table></div>" +
      '<div class="card" style="margin-top:14px"><h2>Integrations</h2><table class="t" style="margin-top:8px"><thead><tr><th>Adapter</th><th>Mode</th><th>Calls</th><th>Needs for live</th></tr></thead><tbody>' + integ + "</tbody></table></div>" +
      '<div class="card" style="margin-top:14px"><h2>Settings</h2><table class="t" style="margin-top:8px"><tbody>' + sets + "</tbody></table></div></div></div>" +
      '<div class="card" style="margin-top:14px"><h2>Audit trail</h2><table class="t" style="margin-top:8px"><thead><tr><th>Who</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead><tbody>' + aud + "</tbody></table></div>" +
      '<div class="card" style="margin-top:14px"><h2>Structured logs</h2><div style="margin-top:8px;max-height:340px;overflow:auto">' + logs + "</div></div>";
  }

  window.FerryOps = { sources: sources, matches: matches, cutover: cutover, admin: admin };
})();
