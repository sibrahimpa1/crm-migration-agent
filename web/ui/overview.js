/* Overview: how the move is doing and what needs a person next. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, E = U.E, esc = U.esc, n = U.n;
  var MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  /* Deals as HubSpot has them, or as the rehearsal says it will. */
  function hubDeals() { return S.mv.state() ? Object.values(S.mv.hub.deals) : S.reh.objects.deals.filter((r) => r.status !== "error").map((r) => r.props); }
  function counts() {
    var out = {}, loaded = S.mv.state();
    E.ORDER.forEach((o) => { var rows = loaded ? S.mv.rows()[o] : S.reh.objects[o], c = { merged: 0, error: 0, warn: 0, ok: 0 }; rows.forEach((r) => c[r.merged_into ? "merged" : r.status]++); c.all = rows.length; c.go = c.ok + c.warn; out[o] = c; });
    return out;
  }
  function value() {
    var z = Array(12).fill(0), h = Array(12).fill(0), undated = 0, zt = 0, ht = 0;
    S.ex.Deals.forEach((d) => { var v = E.money(d.Amount) || 0, m = +(d.Closing_Date || "").split("/")[1]; zt += v; if (m) z[m - 1] += v; else undated += v; });
    hubDeals().forEach((p) => { var v = p.amount || 0, m = +(p.closedate || "").split("-")[1]; ht += v; if (m) h[m - 1] += v; });
    return { zoho: z, hub: h, zt: zt, ht: ht, undated: undated };
  }

  /* ---- the one thing to do now */
  function next() {
    var st = S.mv.state(), mv = S.mv, drift = mv.drifts.filter((d) => d.status === "open").length + (mv.delta || []).filter((d) => d.status === "needs a decision").length;
    var go = (label, href) => `<a class="btn" href="${href}">${label}${U.icon("arrow-right")}</a>`;
    if (st === "running" || st === "paused") { var k = mv.next(); return { tag: "Move", title: st === "paused" ? "The load is paused" : "Loading into HubSpot", say: "Batch " + (k.n - mv.run.first + 1) + " of " + mv.run.chunks.length, btn: go("Open the load", "#move") }; }
    if (st === "done") {
      if (!mv.delta) return { tag: "Watch", title: "Carry over what changed", say: "Zoho kept moving while the data was on its way", btn: go("Open Watch", "#watch") };
      if (drift) return { tag: "Watch", title: n(drift, "difference") + " to decide", say: "Zoho and HubSpot disagree", btn: go("Decide", "#watch") };
      return { tag: "Watch", title: mv.baseline ? "Both systems are in step" : "Compare both systems", say: "", btn: go("Open Watch", "#watch") };
    }
    if (S.blocks.length) return { tag: "Map", title: "Fix " + n(S.blocks.length, "mapping problem"), say: S.fails ? n(S.fails, "record") + " would fail as it stands" : "The load is locked until they are gone", btn: go("Open the map", "#map/" + S.blocks[0].where) };
    if (S.openMatches.length) return { tag: "Rehearse", title: n(S.openMatches.length, "possible match", "possible matches") + " to decide", say: "HubSpot may already have them", btn: go("Decide", "#rehearse/matches") };
    if (S.fails && !S.accept) return { tag: "Rehearse", title: n(S.fails, "record") + " would fail", say: "Fix them or leave them behind", btn: go("See why", "#rehearse") };
    if (!S.approval) return { tag: "Sign-off", title: "Sign off version " + S.version, say: "Omar Haddad approves exactly this mapping", btn: go("Open Move", "#move") };
    return { tag: "Signed off", title: "Ready to load", say: "Version " + S.version, btn: go("Open Move", "#move") };
  }
  /* One line per object: solid when all of it gets across, dotted when some would not. */
  function flow(c) {
    return `<svg class="flow" viewBox="0 0 290 84" aria-hidden="true">${E.ORDER.map((o, i) => { var y = 14 + i * 28, bad = c[o].error || c[o].all - c[o].merged > c[o].go; return `<text x="0" y="${y + 4}">${U.OBJ[o]}</text><path class="${bad ? "part" : ""}" d="M90 ${y}C150 ${y} 170 ${y} 262 ${y}"/><circle cx="84" cy="${y}" r="5"/><circle class="r" cx="${bad ? 272 : 270}" cy="${y}" r="5"/>`; }).join("")}</svg>`;
  }
  function hero(c) {
    var x = next(), all = 0, ok = 0, st = S.mv.state(), done = 0;
    E.ORDER.forEach((o) => { all += c[o].all - c[o].merged; ok += c[o].go; done += Object.keys(S.mv.hub[o]).length; });
    var now = st ? Math.min(done, all) : ok;
    return `<section class="card hero"><span class="badge">${esc(x.tag)}</span><h2>${esc(x.title)}</h2><p>${esc(x.say)}</p>${flow(c)}
      <p class="big">${now}<small> of ${all} records ${st ? "in HubSpot" : "ready"}</small></p><div class="bar" aria-hidden="true"><i style="width:${(100 * now / all).toFixed(1)}%"></i></div>${x.btn}</section>`;
  }

  /* ---- deal value by month, before and after */
  function curve(v, top) {
    var X = (i) => (i + 0.5) * 100 / 12, Y = (a) => 100 - 100 * a / top, d = `M${X(0)} ${Y(v[0])}`, i, s = [], m = [];
    for (i = 0; i < 11; i++) s.push(v[i + 1] - v[i]);
    for (i = 0; i < 12; i++) m.push(i === 0 ? s[0] : i === 11 ? s[10] : s[i - 1] * s[i] <= 0 ? 0 : 2 * s[i - 1] * s[i] / (s[i - 1] + s[i]));   // monotone, so the line never dips below a real value
    for (i = 0; i < 11; i++) d += `C${X(i + 1 / 3)} ${Y(v[i] + m[i] / 3)} ${X(i + 2 / 3)} ${Y(v[i + 1] - m[i + 1] / 3)} ${X(i + 1)} ${Y(v[i + 1])}`;
    return d;
  }
  function chart() {
    var v = value(), max = Math.max(1, ...v.zoho, ...v.hub), step = [2e4, 5e4, 1e5, 2e5, 5e5, 1e6].find((s) => max / s <= 4) || max / 3, top = Math.ceil(max / step) * step, lines = [];
    for (var y = 0; y <= top; y += step) lines.push(y);
    var pct = v.zt ? Math.round(100 * v.ht / v.zt) : 0, a = curve(v.zoho, top), b = curve(v.hub, top), loaded = S.mv.state();
    return `<section class="card"><div class="card-head"><div><div class="muted">Deal value ${loaded ? "in HubSpot" : "arriving in HubSpot"}</div><div class="value">${U.euro(v.ht)}</div></div><div class="end">${v.undated && v.ht ? U.badge(U.short(v.undated) + " had no closing date", "") : ""}<a class="btn sm" href="#value">${v.ht === v.zt ? "100" : Math.min(pct, 99.9) === 99.9 && v.ht < v.zt ? "99.9" : pct}% of Zoho${U.icon("arrow-right")}</a></div></div>
      <div class="area" role="group" aria-label="Deal value by closing month">${lines.map((l) => `<div class="y" style="top:${100 - 100 * l / top}%"><span>${U.short(l).replace("€0", "0")}</span></div>`).join("")}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="ga" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#3b4cca" stop-opacity=".34"/><stop offset="1" stop-color="#3b4cca" stop-opacity="0"/></linearGradient><linearGradient id="gz" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#f59e0b" stop-opacity=".2"/><stop offset="1" stop-color="#f59e0b" stop-opacity="0"/></linearGradient></defs>
        <path d="${a}V100H${50 / 12}Z" fill="url(#gz)"/><path d="${b}V100H${50 / 12}Z" fill="url(#ga)"/><path d="${a}" fill="none" stroke="#f59e0b" stroke-width="2.5" stroke-dasharray="5 5" stroke-linecap="round"/><path d="${b}" fill="none" stroke="#3b4cca" stroke-width="3" stroke-linecap="round"/></svg>
        <div class="cols">${MON.map((m, i) => { var t = `${m} 2026\nZoho ${U.euro(v.zoho[i])}\nHubSpot ${U.euro(v.hub[i])}`; return `<button type="button" data-tip="${t}" aria-label="${t.replace(/\n/g, ", ")}"><i style="top:${100 - 100 * v.hub[i] / top}%"></i></button>`; }).join("")}</div></div>
      <div class="xs" aria-hidden="true">${MON.map((m) => `<span>${m[0]}<i>${m.slice(1)}</i></span>`).join("")}</div>
      <div class="legend" style="margin-top:14px"><span><i class="dot" style="--c:var(--a1)"></i>HubSpot</span><span><i class="dot" style="--c:var(--a2)"></i>Zoho</span></div></section>`;
  }

  /* ---- what waits for a person */
  function todo() {
    var out = [], st = S.mv.state(), names = { companies: "Companies", contacts: "Contacts", deals: "Deals", stages: "Deal stages", owners: "Owners" };
    var add = (icon, cls, name, say, href, label) => out.push(`<div>${U.tile(icon, cls)}<div class="grow"><b>${esc(name)}</b><span class="muted small">${esc(say)}</span></div><a class="btn sm" href="${href}" aria-label="${label}: ${esc(name)}">${label}</a></div>`);
    if (!st) {
      Object.keys(names).forEach((w) => { var l = S.blocks.filter((b) => b.where === w); if (l.length) add("waypoints", "bad", names[w], w === "owners" ? n(l.length, "owner") + " with no HubSpot user" : U.cut(l[0].text, 84) + (l.length > 1 ? " +" + (l.length - 1) : ""), "#map/" + w, "Fix"); });
      if (S.openMatches.length) add("database", "to", "Already in HubSpot", S.openMatches.map((m) => m.name).join(", "), "#rehearse/matches", "Decide");
      if (S.openDup.length) add("users", "to", "Entered twice", n(S.openDup.length, "pair") + " to look at", "#rehearse/duplicates", "Decide");
      if (S.fails && !S.accept && !S.blocks.length) add("circle-alert", "bad", "Would fail", n(S.fails, "record"), "#rehearse", "Open");
      if (!S.blocks.length && !S.approval) add("shield-check", "warn", "Sign-off", "Version " + S.version + " waits for Omar Haddad", "#move", "Open");
      if (S.approval) add("ship", "good", "Load", "Signed off, ready to start", "#move", "Open");
    } else {
      if (st !== "done") add("ship", "to", "Load", S.mv.batches.length + " batches written", "#move", "Open");
      else if (!S.mv.delta) add("refresh-cw", "to", "Changes since the export", n(D.move.changes.length + D.move.created.length, "change") + " in Zoho, " + (D.move.hub_edits.length + D.move.hub_created.length) + " in HubSpot", "#watch", "Open");
      (S.mv.delta || []).filter((d) => d.status === "needs a decision").forEach((d) => add("git-compare-arrows", "warn", d.id + " " + d.prop, "Changed in both systems", "#watch", "Decide"));
      S.mv.drifts.filter((d) => d.status === "open").forEach((d) => add("git-compare-arrows", "warn", d.id + (d.prop ? " " + d.prop : ""), { missing: "Missing in HubSpot", changed: "Different in HubSpot", "deleted in source": "Deleted in Zoho" }[d.kind], "#watch", "Decide"));
    }
    var k = out.length;
    return `<section class="card flush"><div class="card-head">${U.chip("list-checks", "Needs you")}<span class="muted small">${k || ""}</span></div>${k ? `<div class="list">${out.slice(0, 7).join("")}</div>` : `<div class="empty">${U.tile("check", "good")}<h2>Nothing waiting</h2></div>`}</section>`;
  }
  function objects(c) {
    var loaded = S.mv.state();
    return `<section class="card"><div class="card-head">${U.chip("layers", "Records")}</div>${E.ORDER.map((o) => { var x = c[o], seg = (k, cls, say) => x[k] ? `<i class="${cls}" style="width:${100 * x[k] / x.all}%" data-tip="${n(x[k], "record")} ${say}"></i>` : "";
      return `<div class="obj"><p><b>${U.OBJ[o]}</b><span class="muted small">${x.go} of ${x.all - x.merged}</span></p><div class="bar">${seg("ok", "ok", "ready")}${seg("warn", "warn", "with a warning")}${seg("error", "error", loaded ? "left behind" : "would fail")}${seg("merged", "merged", "merged")}</div></div>`; }).join("")}
      <div class="legend" style="margin-top:20px"><span><i class="dot"></i>Ready</span><span><i class="dot" style="--c:var(--a2)"></i>Warning</span><span><i class="dot" style="--c:#e11d48"></i>${loaded ? "Left behind" : "Fails"}</span><span><i class="dot" style="--c:#b9c0ee"></i>Merged</span></div></section>`;
  }
  function kpi(label, val, b, c, href) { return `<a class="card kpi" href="${href}"><div class="label"><i class="dot" style="--c:${c}"></i>${label}</div><div class="row"><div class="value">${val}</div>${b}</div></a>`; }
  U.flow = () => flow(counts());
  U.views.overview = function () {
    var c = counts(), fields = 0, used = 0, st = S.mv.state(), wait = S.openMatches.length + S.openDup.length, merged = c.contacts.merged;
    E.ORDER.forEach((o) => { var f = Object.keys(D.zohoFields[E.OBJECTS[o]]), hit = {}; fields += f.length; S.m.fields[o].forEach((r) => E.reads(r).forEach((x) => (hit[x] = 1))); used += f.filter((x) => hit[x]).length; });
    var open = S.mv.drifts.filter((d) => d.status === "open").length + (S.mv.delta || []).filter((d) => d.status === "needs a decision").length, fail = E.ORDER.reduce((a, o) => a + c[o].error, 0);
    return U.head("Overview", D.company + ", " + D.svc.sources[D.svc.settings.source].name + " to HubSpot") +
      `<div class="grid g4">${kpi("Fields mapped", used + "<small>of " + fields + "</small>", S.blocks.length ? U.badge(S.blocks.length + " to fix", "bad") : U.badge("Checked", "good", "check"), "var(--a1)", "#map/companies")}
        ${kpi(st ? "Left behind" : "Would fail", fail, fail ? U.badge(st || S.accept ? "Accepted" : "Of " + E.ORDER.reduce((a, o) => a + c[o].all, 0), st || S.accept ? "" : "bad") : U.badge("None", "good", "check"), "#e11d48", "#rehearse")}
        ${kpi("Merged contacts", merged, wait && !st ? U.badge(wait + " to decide", "warn") : U.badge("Decided", "good", "check"), "#8f9bea", "#rehearse/duplicates")}
        ${kpi("Changes since the export", st === "done" && S.mv.delta ? S.mv.delta.length + S.mv.edits.length : "0", st !== "done" ? U.badge("After the load") : open ? U.badge(open + " to decide", "warn") : U.badge(S.mv.delta ? "In step" : "Not carried over", S.mv.delta ? "good" : ""), "var(--a2)", "#watch")}</div>
      <div class="grid g-side">${chart()}${hero(c)}</div><div class="grid g-side top">${todo()}${objects(c)}</div>`;
  };

  /* ---- one tooltip for everything with data-tip */
  function show(e) { var t = e.target.closest && e.target.closest("[data-tip]"), p = U.$("#tip"); if (!t) { p.hidden = true; return; } var r = t.getBoundingClientRect(), dot = t.querySelector("i"), y = dot ? dot.getBoundingClientRect().top : r.top; p.textContent = t.dataset.tip; p.hidden = false; var w = p.offsetWidth / 2, h = p.offsetHeight; p.style.left = Math.max(w + 6, Math.min(r.left + r.width / 2, innerWidth - w - 6)) + "px"; p.style.top = Math.max(h + 6, y - 8) + "px"; }
  document.addEventListener("pointerover", show); document.addEventListener("focusin", show); addEventListener("scroll", () => (U.$("#tip").hidden = true), { passive: true });
})();
