/* Ferry: sources, records HubSpot already has, cutover, and the admin view. Built from the Python
   service run in ferry/service.py (demo_run); nothing on these pages is simulated in the browser. */
(function () {
  "use strict";
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
  var pre = function (o) { return '<pre class="code">' + esc(typeof o === "string" ? o : JSON.stringify(o, null, 1)) + "</pre>"; };
  var P = { done: "k", applied: "k", "written back": "k", "kept hubspot": "k", "kept source": "k", kept: "k", update: "k", merge: "k", written: "k",
            separate: "i", review: "w", "needs a decision": "w", queued: "i", retry: "w", refused: "b", dead: "b", dropped: "b", "rolled back": "b", denied: "b", sync: "k", archive: "b", accept: "i", revoked: "b", undone: "b" };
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


  /* ------------------------------------------------------------ the cutover watch */
  function ts(D, at) { var d = new Date(at * 1000); return d.toISOString().slice(5, 16).replace("T", " "); }
  function watch(D) {
    var S = D.svc, W = S.watch, A = S.audit;
    var inbound = A.filter(function (a) { return /^webhook\./.test(a.action); }).reverse();
    var lane = inbound.map(function (a) {
      var ok = a.action === "webhook.received", dup = a.action === "webhook.duplicate", ev = (a.target || "").replace("event:", "");
      var e = D.svc.events.filter(function (x) { return x.event_id === ev; })[0];
      var edit = e && W.edits.filter(function (x) { return x.via === "webhook" && x.obj === e.obj && x.id === e.id; })[0];
      return '<li class="ev ' + (ok ? "ok" : dup ? "dup" : "bad") + '"><span class="t mono">' + ts(D, a.at) + "</span><div><b>" + (ok ? "Notification applied" : dup ? "Redelivered, ignored" : "Refused") + "</b> " +
        (e ? '<span class="mono dim">' + esc(e.event_id) + "</span><div class=\"dim\">" + esc(e.obj + " " + e.id + ": " + Object.keys(e.changes).map(function (k) { return k + " → " + e.changes[k]; }).join(", ")) + (edit && edit.synced ? " · HubSpot " + esc(Object.keys(edit.synced).join(", ")) + " updated" : "") + "</div>" : '<div class="dim">' + esc((a.detail && a.detail.why) || "") + (dup ? "same event id; returned job #" + a.detail.job : "") + "</div>") + "</div></li>";
    }).join("");
    var silent = D.svc.silent.map(function (x) { return '<li class="ev silent"><span class="t mono">' + esc(x.at.slice(5).replace("T", " ")) + "</span><div><b>" + (x.kind === "delete" ? "Deleted in Zoho" : "Changed in Zoho") + '</b> <span class="dim">no notification</span><div class="dim">' + esc(x.obj + " " + x.id + (x.field ? ": " + x.field + " → " + x.value : "") + " by " + x.by) + "</div></div></li>"; }).join("");
    var runs = W.runs.map(function (r) { return '<div class="run ' + (r._status === "baseline" ? "base" : r["new"] ? "hit" : "") + '"><span class="mono">#' + r.n + " · " + ts(D, r.at) + "</span><b>" + (r._status === "baseline" ? "Baseline: " + r.baseline + " known differences" : r["new"] ? r["new"] + " new drift" : "No new drift") + "</b><span class=\"dim\">" + (r._status === "baseline" ? "skipped records, merged duplicates, HubSpot edits kept on purpose" : r.drift + " open or decided, alerted once each") + "</span></div>"; }).join("");
    var drift = W.drift.map(function (d) {
      var dec = d.decided ? '<div class="dec">' + pill(d.decided) + " by " + esc(who(D, d.by)) + "</div>" : '<div class="dec">' + d.actions.map(function (x) { return '<button class="btn sm">' + esc(x) + "</button>"; }).join(" ") + "</div>";
      return '<div class="card drift"><div class="dh"><span class="pl ' + (d.kind === "changed" ? "w" : "b") + '">' + esc(d.kind) + '</span><b class="mono">' + esc(d.obj + " " + d.id + (d.prop ? " · " + d.prop : "")) + "</b></div><p>" + esc(d.why) + "</p>" +
        (d.kind === "changed" ? '<div class="vs"><div><span class="lbl">Zoho now</span><b class="mono src">' + esc(d.source) + '</b></div><div><span class="lbl">HubSpot had</span><b class="mono dst">' + esc(d.hubspot) + "</b></div></div>" : '<div class="vs"><div><span class="lbl">HubSpot record</span><b class="mono dst">' + esc(d.hubspot) + "</b></div></div>") + dec + "</div>";
    }).join("");
    var slack = S.deliveries.filter(function (d) { return d.to === "slack"; }).map(function (d) { return '<div class="slack"><b>Ferry</b> <span class="dim">' + esc(d.channel) + " · " + ts(D, d.at) + "</span><div>" + esc(d.text) + "</div></div>"; }).join("");
    var hooks = S.deliveries.filter(function (d) { return d.to !== "slack"; }).map(function (d) { return "<tr><td class=\"mono\">" + esc(d.event) + '</td><td class="mono dim">' + esc(d.ref) + '</td><td class="mono dim sig">' + esc(d.signature.slice(0, 30)) + "…</td></tr>"; }).join("");
    return '<h1>Cutover watch</h1><p class="sub">Between the load and switching Zoho off, people keep working in both systems. Zoho posts each change as a signed notification, applied once as a job through the signed-off mapping. Notifications get lost and a deletion sends none, so a parity job compares every Zoho record with HubSpot each hour and alerts once per drift. A person decides each one.</p>' +
      '<div class="kps">' + kpi(S.inbound.length, "notifications applied", "k") + kpi(inbound.filter(function (a) { return a.action !== "webhook.received"; }).length, "redelivered or refused", "w") + kpi(W.runs.length, "watch runs") + kpi(W.drift.length, "drift found without a notification", "b") + kpi(W.drift.filter(function (d) { return d.decided; }).length + " / " + W.drift.length, "decided") + "</div>" +
      '<div class="watch"><div><div class="card"><h2>What Zoho sent</h2><ol class="lane">' + lane + silent + '</ol></div><div class="card" style="margin-top:14px"><h2>Parity runs</h2><div class="runs">' + runs + "</div></div></div>" +
      '<div><h2 class="h2o">Drift</h2>' + drift + '<div class="card" style="margin-top:14px"><h2>Alerts in Slack</h2>' + slack + '</div><div class="card" style="margin-top:14px"><h2>Signed webhooks out</h2><table class="t" style="margin-top:8px"><thead><tr><th>Event</th><th>Ref</th><th>X-Ferry-Signature</th></tr></thead><tbody>' + hooks + "</tbody></table></div></div></div>";
  }

  function admin(D) {
    var S = D.svc, J = S.jobs;
    var jobs = J.map(function (j) {
      var p = j.payload, f = p.ids ? "#" + p.n + " " + p.obj + " · " + p.ids.length : p.event_id ? p.obj + " " + p.id + " · " + p.event_id : p.event ? p.event + " → " + p.to : p.source || p.key || "";
      return '<tr><td class="mono">' + j.id + '</td><td class="mono">' + esc(j.kind) + "</td><td>" + pill(j.status) + '</td><td class="mono">' + j.attempts + '</td><td class="mono dim nw">' + esc(f) + '</td><td class="dim">' + esc(j.last_error || "") + "</td></tr>";
    }).join("");
    var aud = S.audit.map(function (a) { return "<tr><td><b>" + esc(a.actor) + '</b> <span class="dim">' + esc(a.role || "") + '</span></td><td class="mono' + (a.action === "denied" || /refused|dead/.test(a.action) ? " bad" : "") + '">' + esc(a.action) + '</td><td class="mono dim">' + esc(a.target || "") + '</td><td class="dim">' + esc(a.detail && Object.keys(a.detail).length ? JSON.stringify(a.detail) : "") + "</td></tr>"; }).join("");
    var mx = Object.keys(S.roles.actions).map(function (p) { return '<tr><td class="mono">' + esc(p) + "</td>" + S.roles.actions[p].map(function (x) { return '<td class="c">' + (x ? '<span class="yes">●</span>' : '<span class="dim">·</span>') + "</td>"; }).join("") + "</tr>"; }).join("");
    var integ = S.integrations.map(function (i) { return "<tr><td><b>" + esc(i.name) + '</b></td><td><span class="pl i">' + esc(i.mode) + '</span></td><td class="mono">' + i.calls + '</td><td class="mono dim">' + esc(i.env.join(" ")) + "</td></tr>"; }).join("");
    var rng = function (sp) { return !sp ? "" : sp.type === "int" ? sp.min + "–" + sp.max : sp.type === "choice" ? sp.choices.join(" · ") : sp.type === "url" ? "https:// or empty" : sp.type === "channel" ? "#channel" : sp.type === "bool" ? "on · off" : "date and time"; };
    var sets = Object.keys(S.settings).map(function (k) { return '<tr><td class="mono">' + esc(k) + '</td><td class="mono">' + esc(S.settings[k]) + '</td><td class="dim">' + esc(rng(S.settings_spec[k])) + "</td></tr>"; }).join("");
    var keys = S.keys.map(function (k) { return '<tr><td class="mono">' + esc(k.id) + "</td><td>" + esc(who(D, k.user_id)) + '</td><td class="dim">' + esc(k.label) + "</td><td>" + (k.revoked_at ? pill("revoked") : '<span class="pl k">active</span>') + "</td></tr>"; }).join("");
    var logs = S.logs.map(function (l) { var r = {}; Object.keys(l).forEach(function (k) { if (["level", "logger", "msg"].indexOf(k) < 0) r[k] = l[k]; }); return '<div class="logline"><b class="' + (l.level === "WARNING" ? "w" : l.level === "ERROR" ? "b" : "") + '">' + esc(l.level) + "</b> " + esc(l.logger) + " " + esc(l.msg) + " <span>" + esc(JSON.stringify(r)) + "</span></div>"; }).join("");
    var denied = S.audit.filter(function (a) { return a.action === "denied"; }).length;
    return '<h1>Admin</h1><p class="sub">Extract, rehearse, match, every load batch, the delta, each write-back, each source notification, the parity watch and every alert are background jobs with idempotency keys. A rate limit is retried with backoff and the same keys; a job that can’t succeed goes to the error queue, where only the Admin retries or drops it. Every action, and every refusal, is in a hash-chained audit log.</p>' +
      '<div class="kps">' + kpi(S.job_counts.done || 0, "jobs done") + kpi(J.filter(function (j) { return j.attempts > 1 && j.status === "done"; }).length, "recovered on retry", "w") + kpi(S.job_counts.dropped || 0, "dropped from the error queue", "b") + kpi(denied, "refused by role", "b") + kpi(S.audit_ok.ok ? "intact" : "broken", "audit chain", S.audit_ok.ok ? "k" : "b") + "</div>" +
      '<div class="adm"><div class="card"><h2>Jobs</h2><table class="t" style="margin-top:8px"><thead><tr><th>#</th><th>Kind</th><th>Status</th><th>Tries</th><th>For</th><th>Last error</th></tr></thead><tbody>' + jobs + "</tbody></table></div>" +
      '<div><div class="card"><h2>Who may do what</h2><table class="t" style="margin-top:8px"><thead><tr><th>Permission</th>' + S.roles.roles.map(function (r) { return '<th class="c">' + esc(r) + "</th>"; }).join("") + "</tr></thead><tbody>" + mx + "</tbody></table></div>" +
      '<div class="card" style="margin-top:14px"><h2>Integrations</h2><table class="t" style="margin-top:8px"><thead><tr><th>Adapter</th><th>Mode</th><th>Calls</th><th>Needs for live</th></tr></thead><tbody>' + integ + "</tbody></table></div>" +
      '<div class="card" style="margin-top:14px"><h2>Settings</h2><table class="t" style="margin-top:8px"><thead><tr><th>Key</th><th>Value</th><th>Allowed</th></tr></thead><tbody>' + sets + "</tbody></table><p class=\"sub\" style=\"font-size:12.5px\">A value outside the range is refused and the refusal is audited (batch size 500 was).</p></div>" +
      '<div class="card" style="margin-top:14px"><h2>API keys</h2><table class="t" style="margin-top:8px"><thead><tr><th>Key</th><th>User</th><th>Label</th><th></th></tr></thead><tbody>' + keys + '</tbody></table><p class="sub" style="font-size:12.5px">Shown once when issued; only a SHA-256 is stored. Each key has its own rate limit (' + esc(S.settings.rate_limit_per_minute) + ' a minute, then 429 with Retry-After). Database schema: migration ' + S.schema_version + ".</p></div></div></div>" +
      '<div class="card" style="margin-top:14px"><h2>Audit trail</h2><table class="t" style="margin-top:8px"><thead><tr><th>Who</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead><tbody>' + aud + "</tbody></table></div>" +
      '<div class="card" style="margin-top:14px"><h2>Structured logs</h2><div style="margin-top:8px;max-height:340px;overflow:auto">' + logs + "</div></div>";
  }

  window.FerryOps = { sources: sources, matches: matches, cutover: cutover, watch: watch, admin: admin };
})();
