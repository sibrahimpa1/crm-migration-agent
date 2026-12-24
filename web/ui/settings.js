/* Settings: everything around the migration. The tables come from a run of the Python service
   (ferry/service.py, demo_run), stored with the page. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, V = D.svc, esc = U.esc;
  var LIST = [["sources", "Sources", "database"], ["people", "People and roles", "users"], ["checks", "Checks", "shield-check"], ["jobs", "Jobs", "layers"], ["activity", "Activity", "activity"], ["keys", "API keys and limits", "key-round"], ["connections", "Connections", "plug"]];
  var PERM = { "mapping.edit": "Edit the mapping", "migration.run": "Run rehearsal and load", "cutover.run": "Carry over changes", "conflicts.decide": "Decide conflicts", "matches.decide": "Decide matches", "batch.rollback": "Roll back and restore",
               "mapping.signoff": "Sign off", "owners.approve": "Approve owners", "errors.manage": "Error queue", "settings.edit": "Settings", "keys.manage": "API keys", "cleanup.apply": "Clean data", "watch.run": "Compare systems", "drift.decide": "Decide differences", export: "Download lists", read: "Read" };
  var table = (head, rows) => `<div class="scrollx"><table class="data"><thead><tr>${head.map((h) => `<th${/^#/.test(h) ? ' class="num"' : ""}>${h.replace(/^#/, "")}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c, i) => `<td${/^#/.test(head[i]) ? ' class="num"' : ""}>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  /* each table is a card of its own */
  var card = (icon, title, body, end) => `<section class="card flush"><div class="card-head">${U.chip(icon, title)}${end ? `<div class="end">${end}</div>` : ""}</div>${body}</section>`;
  var yes = (ok, a, b) => U.badge(ok ? a : b, ok ? "good" : "bad");
  var state = (s) => `<span class="badge ${/\b(dead|dropped|refused|revoked|denied)\b/.test(s) ? "bad" : /\b(done|delivered|active|ok)\b/.test(s) ? "good" : ""}">${esc(s)}</span>`;
  var LOOK = { zoho: "Amounts in the user’s locale, day-first dates, owners by id", salesforce: "18-character ids, ISO dates, numbers as numbers", pipedrive: "Emails and phones as lists, custom fields by hash, won and lost as a status" };
  var pages = {
    sources: () => { var s = V.sources, cur = V.settings.source; return card("database", "Sources", table(["Source", "Objects", "How values arrive", "Already lost there"], s.list.map((k) => [`<b>${esc(s[k].name)}</b>${k === cur ? `<span class="sub">This migration</span>` : ""}`, Object.values(s[k].objects).map(esc).join(", "), esc(LOOK[k]), s[k].losses.map(esc).join("<br>") || "Nothing"]))) +
      card("user-round", "One contact, as each source sends it", `<div class="three">${s.list.map((k) => `<div><b>${esc(s[k].name)}</b><pre>${esc(JSON.stringify(s[k].sample.contacts, null, 1))}</pre></div>`).join("")}</div>`); },
    people: () => card("users", "People", `<div class="list">${Object.keys(V.users).map((u) => `<div>${U.avatar(u)}<div class="grow"><b>${esc(V.users[u].name)}</b></div>${U.badge(V.users[u].role, "accent")}</div>`).join("")}</div>`) +
      card("shield-check", "Roles", table(["Can"].concat(V.roles.roles), Object.keys(V.roles.actions).map((a) => [PERM[a] || a].concat(V.roles.actions[a].map((x) => (x ? U.badge("Yes", "good", "check") : '<span class="none">No</span>')))))),
    checks: () => { var g = D.evals; return card("circle-alert", "Mistakes planted in the sample mapping", table(["Mistake", "Where", "Result"], g.planted.map((p) => [esc(p.mistake), esc(p.where + ", " + p.field), yes(p.caught, "Caught", "Missed")]))) + card("shield-check", "Guardrails", table(["Rule", "Result"], Object.keys(g.guards).map((k) => [esc(k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())), yes(g.guards[k], "Holds", "Broken")]))) +
      card("sparkles", "Cleaning rules", table(["Value", "Cleaned to", "Result"], g.cleanup.cases.map((c) => [esc(c.value) || '<span class="none">empty</span>', c.want == null ? "Left alone" : esc(c.want), yes(c.ok, "Right", "Wrong")]))); },
    jobs: () => card("layers", "Jobs", table(["Job", "State", "#Tries", "Finished", "Last error"], V.jobs.map((j) => [esc(j.kind), state(j.status), j.attempts, j.finished_at ? U.when(j.finished_at) : "", esc(U.cut(j.last_error || "", 90))]))),
    activity: () => (S.log.length ? card("clock", "This visit", table(["When", "Who", "What"], S.log.slice(0, 60).map((a) => [U.when(a.at), esc(U.person(a.actor)), esc(a.action)]))) : "") +
      card("activity", "Service log", table(["When", "Who", "What", "Target", "Hash"], V.audit.map((a) => [U.when(a.at), esc(U.person(a.actor)), state(a.action), esc(a.target || ""), `<code>${esc(a.hash.slice(0, 10))}</code>`])), yes(V.audit_ok.ok, "Chain intact", "Chain broken")),
    keys: () => card("key-round", "API keys", table(["Name", "Person", "Created", "State"], V.keys.map((k) => [esc(k.label), esc(U.person(k.user_id)), U.when(k.created_at), state(k.revoked_at ? "revoked" : "active")]))) + card("lock", "Limits", table(["Setting", "Value", "Allowed"], Object.keys(V.settings).map((k) => { var s = V.settings_spec[k] || {}; return [esc(k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())), `<b>${esc(String(V.settings[k]))}</b>`, s.choices ? s.choices.map(esc).join(", ") : s.min != null ? s.min + " to " + s.max : { bool: "true or false", url: "Public https address", datetime: "Date and time", channel: "Channel name" }[s.type] || ""]; }))),
    connections: () => card("plug", "Connections", table(["System", "State", "#Calls", "Variables"], V.integrations.map((i) => [`<b>${esc(i.name)}</b>`, U.badge(i.mode === "mock" ? "Mocked in the demo" : i.mode), i.calls, i.env.map((e) => `<code>${esc(e)}</code>`).join(" ")]))) + card("mail", "Messages sent", table(["When", "Event", "About", "To"], V.deliveries.map((d) => [U.when(d.at), esc(d.event), esc(d.ref), esc(d.to === "slack" ? d.channel + " in Slack" : d.to)]))),
  };
  U.views.settings = function () {
    var cur = LIST.find((l) => l[0] === S.path[0]) || LIST[0];
    return U.head("Settings", "") + `<div class="work"><nav class="card todo set" aria-label="Settings"><ul>${LIST.map((l) => `<li><a class="nv" href="#settings/${l[0]}"${l === cur ? ' aria-current="page"' : ""}>${U.tile(l[2])}<span>${l[1]}</span></a></li>`).join("")}</ul></nav><div class="stack">${pages[cur[0]]()}</div></div>`;
  };
})();
