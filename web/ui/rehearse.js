/* Rehearse: everything the move would do, record by record, and one list of what still needs a person:
   records that would fail, warnings, values to clean, people entered twice, records HubSpot already has. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, E = U.E, esc = U.esc, n = U.n;
  var before = () => !S.mv.state();
  var LOCK = "The load has started";

  /* ---- the worklist */
  var pattern = (t) => t.replace(/“[^”]*”/g, "“…”").replace(/\b[ACD]\d{3}\b/g, "…").replace(/^\S+ (?=was empty)/, "").replace(/from \d+ to \d+/, "to fit");
  var TITLE = [[/^HubSpot requires (\w+)/, "No $1"], [/isn't a valid email/, "Invalid email"], [/^Same email as/, "Same email, merged"], [/^Cut/, "Text too long"], [/^Linked account/, "Company not in the export"], [/^Can't read the amount/, "Amount can’t be read"],
    [/^Can't read the date/, "Date can’t be read"], [/was empty; filled/, "Empty, filled with a default"], [/has no (\w+) option/, "No $1 option"], [/^Overwrites the (\w+)/, "Two values for $1"], [/^Merged into/, "Merged by hand"]];
  function title(text) { for (var i = 0; i < TITLE.length; i++) { var m = TITLE[i][0].exec(text); if (m) return TITLE[i][1].replace("$1", m[1] || ""); } return U.cut(pattern(text), 44); }
  function items() {
    var out = [], by = {};
    E.ORDER.forEach((obj) => S.reh.objects[obj].forEach((r) => r.problems.forEach((p) => {
      if (p.level === "info") return;
      var k = obj + "|" + p.level + "|" + pattern(p.text); if (!by[k]) out.push(by[k] = { id: "p" + E.sha1(E.canon(k)).slice(0, 6), group: p.level === "error" ? "Would fail" : "Warnings", kind: "problem", obj: obj, level: p.level, name: title(p.text), rows: [] });
      by[k].rows.push([r, p]);
    })));
    D.cleanup.order.forEach((rule) => {
      var ch = D.cleanup.changes.filter((c) => c.rule === rule), v = S.clean.find((x) => x.rule === rule);
      if (ch.length) out.push({ id: "c-" + rule, group: "Clean up", kind: "clean", rule: rule, name: D.cleanup.rules[rule].label, count: ch.length, done: !!v });
    });
    S.reh.duplicates.forEach((g) => out.push({ id: "d-" + g.main, group: "Entered twice", kind: "dup", g: g, name: dupName(g), done: g.state !== "open" }));
    ["companies", "contacts"].forEach((o) => S.matches.matches[o].forEach((m) => out.push({ id: "m-" + m.id, group: "Already in HubSpot", kind: "match", obj: o, m: m, name: m.name, done: m.action !== "review" })));
    out.forEach((i) => { if (i.count == null) i.count = i.rows ? i.rows.length : null; });
    var G = ["Would fail", "Already in HubSpot", "Entered twice", "Clean up", "Warnings"];
    return out.sort((a, b) => G.indexOf(a.group) - G.indexOf(b.group) || !!a.done - !!b.done || (b.count || 0) - (a.count || 0));
  }
  var raw = (id) => S.ex.Contacts.find((c) => c.id === id);
  var full = (id) => { var r = raw(id); return (r.First_Name + " " + r.Last_Name).trim() || r.Email || id; };
  var dupName = (g) => g.members.map(full).filter((x, i, a) => a.indexOf(x) === i).slice(0, 2).join(", ");

  /* ---- one mark per record, in the order they load */
  function strip() {
    return `<div class="grid g3">${E.ORDER.map((o) => {
      var t = S.reh.totals[o], live = S.reh.objects[o].filter((r) => !r.merged_into), of = (s) => live.filter((r) => r.status === s).length, bad = of("error"), warn = of("warn");
      return `<section class="card ocard"><div>${U.tile(U.ICON[o], "to")}<h2>${U.OBJ[o]}<span class="sub">to move</span></h2><span class="value">${live.length - bad}</span></div><div class="ticks" role="group" aria-label="${U.OBJ[o]}">${S.reh.objects[o].map((r) => `<button type="button" tabindex="${r.status === "error" ? 0 : -1}" class="${r.merged_into ? "merged" : r.status}" data-act="record" data-obj="${o}" data-id="${r.id}" title="${r.id}${r.merged_into ? ", merged into " + r.merged_into : ""}" aria-label="${r.id}, ${r.merged_into ? "merged" : r.status === "error" ? "would fail" : r.status === "warn" ? "warning" : "fine"}"></button>`).join("")}</div><div class="marks">${U.badge(of("ok") + " fine", "accent")}${warn ? U.badge(warn + " with a warning", "warn") : ""}${bad ? U.badge(bad + " would fail", "bad") : ""}${t.merged ? U.badge(t.merged + " merged") : ""}</div></section>`;
    }).join("")}</div>`;
  }

  /* ---- panes */
  var ph = (name, count, cls) => `<div class="card-head"><h2>${esc(name)}</h2>${count ? U.badge(count, cls) : ""}</div>`;
  function problemPane(i) {
    var field = i.rows[0][1].field, need = /^HubSpot requires (\w+)/.exec(i.rows[0][1].text), to = need && need[1], row = S.m.fields[i.obj].find((r) => r.from === field || r.to === field);
    var spec = to && D.hubspot[i.obj][to], fill = spec && ["date", "string", "enum"].includes(spec.type) && !(S.m.fill_empty && S.m.fill_empty[i.obj] && S.m.fill_empty[i.obj][to]);
    var recs = {}; S.ex[E.OBJECTS[i.obj]].forEach((r) => (recs[r.id] = r)); var src = row ? E.reads(row)[0] : field;
    var one = need ? "Required by HubSpot" : i.rows.every((x) => pattern(x[1].text) === x[1].text) ? i.rows[0][1].text : "";
    return `${ph(i.name, n(i.rows.length, E.ONE[i.obj], i.obj), i.level === "error" ? "bad" : "warn")}<div class="body">${one ? `<p class="muted">${esc(one)}</p>` : ""}
      <div class="row">${fill ? `<label class="f in"><span>Fill with</span><input id="fillv" type="${spec.type === "date" ? "date" : "text"}" value="${spec.type === "date" ? "2026-12-31" : ""}"></label>${U.btn("Fill " + i.rows.length, "fill", { perm: "mapping.edit", cls: "primary", data: { obj: i.obj, to: to }, off: before() ? "" : LOCK })}` : ""}
        ${row ? `<a class="btn" href="#map/${i.obj}/${encodeURIComponent(row.from)}">Open ${esc(row.from)} in Map</a>` : fill ? "" : `<a class="btn" href="#map/${i.obj}">Fix in Map</a>`}${U.btn("Download list", "csv", { data: { id: i.id }, icon: "download" })}</div></div>
      <div class="scrollx"><table class="data"><thead><tr><th>Record</th><th>Name</th><th>${esc(src)}</th>${one ? "" : "<th>What happens</th>"}</tr></thead><tbody>${i.rows.slice(0, 60).map((x) => `<tr><td>${U.rec(i.obj, x[0].id)}</td><td>${esc(U.nameOf(i.obj, x[0].props))}</td><td class="from">${esc(U.cut((recs[x[0].id] || {})[src] || "empty", 60))}</td>${one ? "" : `<td>${esc(x[1].text)}</td>`}</tr>`).join("")}</tbody></table></div>`;
  }
  function cleanPane(i) {
    var ch = D.cleanup.changes.filter((c) => c.rule === i.rule), v = S.clean.find((x) => x.rule === i.rule), obj = { Accounts: "companies", Contacts: "contacts", Deals: "deals" };
    return `${ph(i.name, n(ch.length, "value"))}
      <div class="body"><div class="row">${v ? `${U.badge("Cleaned", "good", "check")}${U.btn("Put the old values back", "unclean", { icon: "undo-2", perm: "cleanup.apply", data: { rule: i.rule }, off: before() ? "" : LOCK })}` : U.btn("Clean " + n(ch.length, "value"), "clean", { perm: "cleanup.apply", cls: "primary", icon: "sparkles", data: { rule: i.rule }, off: before() ? "" : LOCK })}
        ${D.cleanup.rules[i.rule].kind === "suggested" ? U.badge("A guess, check it first", "warn") : ""}</div></div>
      <div class="scrollx"><table class="data"><thead><tr><th>Record</th><th>Field</th><th>Before</th><th>After</th></tr></thead><tbody>${ch.slice(0, 80).map((c) => `<tr><td>${U.rec(obj[c.obj], c.id)}</td><td>${esc(c.field)}</td><td class="from">${esc(U.cut(c.before || "empty", 60))}</td><td class="to">${esc(U.cut(c.after, 60))}</td></tr>`).join("")}</tbody></table></div>${ch.length > 80 ? `<p class="card-foot muted small">and ${ch.length - 80} more</p>` : ""}`;
  }
  /* The records side by side, and the one contact they become. An undecided pair shows what merging would give. */
  function matrix(ids, reh, live) {
    var main = reh.objects.contacts.find((r) => r.id === ids[0]), rows = ids.map((i) => S.pre[i]), g = main.golden || {};
    var props = Object.keys(D.hubspot.contacts).filter((p) => p !== "zoho_id" && rows.some((r) => r[p]));
    var can = live && before() && U.may("mapping.edit");
    return `<div class="scrollx"><table class="gold"><thead><tr><th>Property</th>${ids.map((i, k) => `<th>${U.rec("contacts", i)}${k === 0 ? " " + U.badge("Main", "accent") : ""}<small class="sub">edited ${esc(raw(i).Modified)}</small></th>`).join("")}<th>Rule</th></tr></thead><tbody>${props.map((p) => {
      var d = g[p], rule = ((S.m.dedupe || {}).rules || {})[p] || "newest";
      return `<tr class="${d ? "" : "same"}"><th scope="row">${esc(p)}</th>${ids.map((i, k) => { var win = d ? d.from === i : true, v = U.val(p, rows[k][p]);
        return `<td class="${win && rows[k][p] ? "win" : ""}">${live && d && rows[k][p] ? `<label><input type="radio" name="g-${p}" id="g-${p}-${i}" data-in="pick" data-main="${ids[0]}" data-to="${p}" value="${i}"${win ? " checked" : ""}${can ? "" : " disabled"}> ${v}</label>` : `<span>${v}</span>`}</td>`; }).join("")}
        <td>${d && !live ? esc(E.RULES[d.rule] || "Picked") : d ? `<select id="r-${p}" aria-label="Rule for ${p}" data-in="rule" data-main="${ids[0]}" data-to="${p}"${can ? "" : " disabled"}>${d.rule === "picked" ? '<option value="" selected>Picked</option>' : ""}${U.options(Object.entries(E.RULES), d.rule === "picked" ? null : rule)}</select>` : '<span class="none">same</span>'}</td></tr>`;
    }).join("")}</tbody></table></div>`;
  }
  function dupPane(i) {
    var g = i.g, h = ph(i.name, n(g.members.length, "contact"), "accent"), off = before() ? "" : LOCK, bare = U.clone(S.m); delete bare.dedupe;
    S.pre = {}; S.ex.Contacts.forEach((r) => { if (g.members.includes(r.id)) S.pre[r.id] = E.convert("contacts", r, S.m)[0]; });
    g.pairs.forEach((p) => {
      h += `<div class="pair"><p><b>${esc(p.a)} and ${esc(p.b)}</b> ${esc(p.why.join(", ").toLowerCase())}${p.but.length ? ` ${U.badge("But " + p.but.join(", ").toLowerCase(), "warn long")}` : ""}</p>${p.state === "same email" ? U.badge("HubSpot allows one contact per email", "accent long") : p.state === "open" ?
        U.btn("Merge", "pair", { perm: "mapping.edit", cls: "primary", icon: "git-merge", data: { a: p.a, b: p.b, as: "merge" }, off: off, key: "mg" + p.a + p.b }) + U.btn("Keep separate", "pair", { perm: "mapping.edit", data: { a: p.a, b: p.b, as: "separate" }, off: off, key: "sp" + p.a + p.b }) :
        `${U.badge(p.state === "merge" ? "Merged" : "Kept separate", "good", "check")}${U.btn("Decide again", "pair", { perm: "mapping.edit", cls: "ghost", data: { a: p.a, b: p.b, as: "" }, off: off })}`}</div>`;
    });
    if (g.merged.length) return h + g.merged.map((c) => matrix(c, S.reh, true)).join("");
    var p = g.pairs[0], m = U.clone(S.m); m.dedupe = m.dedupe || {}; m.dedupe.separate = []; m.dedupe.merge = (m.dedupe.merge || []).concat([[p.a, p.b]]);
    return h + matrix([p.a, p.b], p.state === "open" ? E.rehearse(m, S.ex) : S.reh, false);
  }
  function matchPane(i) {
    var m = i.m, hs = D.move.existing[i.obj].find((e) => e.hs_id === m.hs_id).props, mine = S.reh.objects[i.obj].find((r) => r.id === m.id).props, off = before() ? "" : LOCK, join = m.action !== "separate";
    var props = Object.keys(D.hubspot[i.obj]).filter((p) => p !== "zoho_id" && (hs[p] || mine[p]));
    return `${ph(m.name, "")}<div class="pair"><p>${esc(m.reason)}</p>${m.action === "update" ? U.badge("Updates the HubSpot record", "good", "check") : m.action === "review" ?
      U.btn("Same " + E.ONE[i.obj], "match", { perm: "matches.decide", cls: "primary", icon: "git-merge", data: { id: m.id, as: "merge" }, off: off, key: "mm" }) + U.btn("Keep separate", "match", { perm: "matches.decide", data: { id: m.id, as: "separate" }, off: off, key: "ms" }) :
      `${U.badge(m.action === "merge" ? "Updates the HubSpot record" : "Kept separate", "good", "check")}${U.btn("Decide again", "match", { perm: "matches.decide", cls: "ghost", data: { id: m.id, as: "" }, off: off })}`}</div>
      <div class="scrollx"><table class="gold"><thead><tr><th>Property</th><th>Zoho ${U.rec(i.obj, m.id)}</th><th>HubSpot ${esc(m.hs_id)}</th></tr></thead><tbody>${props.map((p) => `<tr><th scope="row">${esc(p)}</th><td class="${mine[p] != null ? "win" : ""}"><span>${U.val(p, mine[p])}</span></td><td class="${!join || mine[p] == null ? "win" : ""}"><span>${U.val(p, hs[p])}</span></td></tr>`).join("")}</tbody></table></div>`;
  }

  U.views.rehearse = function () {
    var list = items(), want = S.path[0], first = { clean: "Clean up", matches: "Already in HubSpot", duplicates: "Entered twice" }[want];
    var cur = list.find((i) => i.id === want) || (first && list.find((i) => i.group === first)) || list.find((i) => !i.done) || list[0], groups = {};
    S.path = [cur.id];   // what is open stays open when a decision reorders the list
    S.items = list; list.forEach((i) => (groups[i.group] = groups[i.group] || []).push(i));
    return U.head("Rehearse", before() ? "What the load would do, record by record" : "What was rehearsed before the load", (S.blocks.length ? `<a class="btn" href="#map/${S.blocks[0].where}">${U.icon("waypoints")}Fix ${n(S.blocks.length, "mapping problem")}</a>` : "") + (before() ? `<a class="btn primary" href="#move">Go to Move${U.icon("arrow-right")}</a>` : "")) + strip() + `
      <div class="work"><nav class="card todo" aria-label="To check" data-scroll="list">${Object.keys(groups).map((g) => `<h3>${g}</h3><ul>${groups[g].map((i) => `<li><a id="i-${i.id}" href="#rehearse/${i.id}"${i === cur ? ' aria-current="true"' : ""}><span>${esc(i.name)}</span>${i.done ? U.badge("Done", "good") : i.count != null ? U.badge(i.count, i.level === "error" ? "bad" : i.level ? "warn" : "") : U.badge("Decide", "accent")}</a></li>`).join("")}</ul>`).join("")}</nav>
      <section class="card flush pane">${{ problem: problemPane, clean: cleanPane, dup: dupPane, match: matchPane }[cur.kind](cur)}</section></div>`;
  };
  U.after.push(() => { if (S.view === "rehearse" && location.hash !== "#rehearse/" + S.path[0]) history.replaceState(null, "", "#rehearse/" + S.path[0]); });
  U.after.push(() => { var a = U.$('.todo [aria-current="true"]'), l = U.$(".todo"); if (!a || l.scrollHeight <= l.clientHeight) return; var y = a.getBoundingClientRect().top - l.getBoundingClientRect().top; if (y < 0 || y > l.clientHeight - 40) l.scrollTop += y - 80; });

  Object.assign(U.acts, {
    fill: (d) => { var v = U.$("#fillv").value; if (!v) return U.toast("Choose a value first"); U.edit("Empty " + d.to + " filled with " + v, { do: "fill", obj: d.obj, to: d.to, value: v }); },
    csv: (d) => { var i = S.items.find((x) => x.id === d.id); if (!U.may("export")) return U.toast("Only " + U.whoMay("export") + " can do this"); U.download("ferry-" + i.obj + "-" + i.level + ".csv", ["record", "name", "problem"], i.rows.map((x) => [x[0].id, U.nameOf(i.obj, x[0].props), x[1].text])); },
    clean: (d) => U.change("cleanup.apply", D.cleanup.rules[d.rule].label + ": cleaned", () => { S.approval = null; S.clean.push({ n: S.clean.reduce((a, v) => Math.max(a, v.n), 0) + 1, rule: d.rule, changes: D.cleanup.changes.filter((c) => c.rule === d.rule) }); }),
    unclean: (d) => U.change("cleanup.apply", D.cleanup.rules[d.rule].label + ": old values back", () => { S.approval = null; S.clean = S.clean.filter((v) => v.rule !== d.rule); }),
    pair: (d) => U.edit(d.a + " and " + d.b + (d.as === "merge" ? " merged" : d.as ? " kept separate" : " open again"), { do: "pair", a: d.a, b: d.b, as: d.as || null }),
    match: (d) => U.change("matches.decide", d.id + (d.as === "merge" ? " updates the HubSpot record" : d.as ? " kept separate" : " open again"), () => { if (d.as) S.decisions[d.id] = d.as; else delete S.decisions[d.id]; }),
  });
  Object.assign(U.inputs, {
    pick: (el) => U.edit(el.dataset.to + " from " + el.value, { do: "pick", main: el.dataset.main, to: el.dataset.to, from: el.value }, true),
    rule: (el) => el.value && U.edit(el.dataset.to + ": " + E.RULES[el.value].toLowerCase() + " value, for every merge", [{ do: "pick", main: el.dataset.main, to: el.dataset.to }, { do: "rule", to: el.dataset.to, rule: el.value }]),
  });
})();
