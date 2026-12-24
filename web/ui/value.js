/* Value: where every euro of the deals went. Stages flow from Zoho to HubSpot, each as thick as its money, and every
   difference between the two totals has a reason with its deals behind it. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, E = U.E, V = FerryValue, esc = U.esc, n = U.n, cache = {};
  var P = S.val = { side: "all", pick: null }, NAME = { all: "All deals", open: "Open", won: "Won", lost: "Lost" };
  V.init(D);
  var TONE = { failed: "bad", refused: "bad", stage: "bad", amount: "bad", waiting: "", back: "", source: "warn", person: "violet", added: "violet" };
  var euro = (v) => (v < 0 ? "−" : "") + "€" + Math.abs(v).toLocaleString("en-GB", { minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 }), diff = (v) => (v > 0 ? "+" : "") + euro(v);
  var kind = (k) => k === "failed" && S.mv.state() ? "Left behind" : k === "stage" ? "Won, lost or open mixed up" : k === "source" ? "Changed in Zoho since" : D.valueKinds[k];
  function lines() {
    var st = S.mv.state(), key = [S.version, S.clean.length, st, S.mv.events.length, S.mv.batches.length].join("|"); if (cache.key === key && cache.ex === S.ex) return cache.lines;
    var refused = {}; if (st) S.mv.batches.forEach((b) => { if (!b.rolled_back && b.obj === "deals" && b.n >= S.mv.run.first) b.failed.forEach((f) => (refused[f.id] = "Refused by HubSpot: " + f.error)); });
    cache = { key: key, ex: S.ex, lines: st ? V.ledger(S.mv.run.mapping, S.mv.run.export, S.mv.hub.deals, S.mv.events, refused) : V.ledger(S.m, S.ex) };
    return cache.lines;
  }
  U.value = (side) => V.bridge(lines(), side || "all");

  function cards() {
    var card = (s) => { var b = V.bridge(lines(), s), d = b.hubspot - b.source; return `<div class="card kpi"><div class="label"><i class="dot" style="--c:${{ open: "var(--a1)", won: "var(--good)", lost: "#9aa0bd" }[s]}"></i>${NAME[s]}</div><div class="row"><div class="value">${U.euro(b.hubspot)}<small class="of">of ${U.euro(b.source)}</small></div>${d ? U.badge(diff(d), "bad") : U.badge("Same", "good", "check")}</div></div>`; };
    var u = V.SIDES.reduce((t, s) => t + Math.abs(V.bridge(lines(), s).unexplained), 0);
    return `<div class="grid g4">${V.SIDES.map(card).join("")}<div class="card kpi"><div class="label"><i class="dot" style="--c:var(--a2)"></i>Not accounted for</div><div class="row"><div class="value">${euro(u)}</div>${u ? U.badge("Look into it", "bad") : U.badge("All explained", "good", "check")}</div></div></div>`;
  }

  /* ---- the stages, as wide as their money */
  function flows() {
    var by = {}; lines().forEach((x) => { var l = x.from ? x.from.stage : "", r = x.to ? x.to.stage : "", k = l + "|" + r, f = by[k] = by[k] || { l: l, r: r, a: 0, b: 0, k: 0, tone: "" }; f.k++; f.a += x.from ? x.from.cents : 0; f.b += x.to ? x.to.cents : 0;
      x.why.forEach((w) => { var t = TONE[w.kind]; if (t === "bad" || !f.tone) f.tone = t || "grey"; }); if (!x.to) f.tone = "gone"; });
    return Object.values(by).filter((f) => f.a || f.b);
  }
  function draw() {
    var box = U.$("#sankey"); if (!box) return;
    var F = flows(), w = box.clientWidth, slim = w < 560, T = 12, sum = (k, v, end) => F.filter((f) => f[k] === v).reduce((t, f) => t + f[end], 0);
    var cols = [Object.keys(D.zohoStages).concat(""), Object.keys(D.pipeline.stages).concat("")].map((ids, i) => ids.map((id) => ({ id: id, v: sum(i ? "r" : "l", id, i ? "b" : "a"), left: i && !id ? sum("r", "", "a") : 0 })).filter((x) => x.v || x.left));
    var all = Math.max(...cols.map((c) => c.reduce((t, x) => t + x.v + x.left, 0)), 1), k = (slim ? 260 : 330) / all, tall = (c) => c.reduce((t, x) => t + Math.max((x.v + x.left) * k, 38) + 8, -8), H = Math.max(...cols.map(tall)) + 4;
    var at = cols.map((c) => { var y = (H - tall(c)) / 2, out = {}; c.forEach((x) => { var h = Math.max((x.v + x.left) * k, 3), slot = Math.max(h, 38); out[x.id] = { y: y + (slot - h) / 2, h: h, mid: y + slot / 2, used: 0, v: x.v, left: x.left }; y += slot + 8; }); return out; });
    var lefts = cols[0].map((x) => x.id), rights = cols[1].map((x) => x.id), sort = F.slice().sort((a, b) => lefts.indexOf(a.l) - lefts.indexOf(b.l) || rights.indexOf(a.r) - rights.indexOf(b.r));
    sort.forEach((f) => { var n0 = at[0][f.l]; f.y0 = n0 ? n0.y + n0.used : 0; if (n0) n0.used += f.a * k; });
    sort.slice().sort((a, b) => rights.indexOf(a.r) - rights.indexOf(b.r) || lefts.indexOf(a.l) - lefts.indexOf(b.l)).forEach((f) => { var m = at[1][f.r]; f.h1 = (f.r ? f.b : f.a) * k; f.y1 = m.y + m.used; m.used += f.h1; });
    var X0 = T, X1 = w - T, c = (X1 - X0) * 0.42, nm = (i, id) => i ? id ? D.pipeline.stages[id].label : S.mv.state() ? "Not in HubSpot" : "Would not arrive" : id || "Only in HubSpot";
    var rib = (f) => { var h0 = Math.max(f.a * k, 1.5), h1 = Math.max(f.h1, 1.5), on = P.pick && P.pick.l === f.l && P.pick.r === f.r, say = `${nm(0, f.l)} to ${nm(1, f.r)}: ${n(f.k, "deal")}, ${euro(f.a / 100)}${f.r && f.a !== f.b ? " becomes " + euro(f.b / 100) : ""}`;
      return `<path class="rib ${f.tone}${on ? " on" : P.pick ? " dim" : ""}" role="button" tabindex="0" aria-pressed="${!!on}" aria-label="${esc(say)}" data-tip="${esc(say)}" data-act="valflow" data-l="${esc(f.l)}" data-r="${esc(f.r)}" d="M${X0} ${f.y0}C${X0 + c} ${f.y0} ${X1 - c} ${f.y1} ${X1} ${f.y1}V${f.y1 + h1}C${X1 - c} ${f.y1 + h1} ${X0 + c} ${f.y0 + h0} ${X0} ${f.y0 + h0}Z"/>`; };
    var fit = (t) => U.cut(t, slim ? 19 : 40);
    var node = (i) => cols[i].map((x) => { var p = at[i][x.id], tx = i ? X1 - 10 : X0 + 10; return `<rect class="${i ? x.id ? "to" : "gone" : "from"}" x="${i ? X1 : 0}" y="${p.y}" width="${T}" height="${p.h}" rx="${Math.min(5, p.h / 2)}"/><text class="${i ? "r" : ""}" x="${tx}" y="${p.mid - 3}"><tspan class="nm">${esc(fit(nm(i, x.id)))}</tspan><tspan x="${tx}" dy="15">${U.euro((x.v || x.left) / 100)}</tspan></text>`; }).join("");
    box.innerHTML = `<svg width="${w}" height="${H}" role="group" aria-label="Deal value by stage, Zoho to HubSpot"><defs><linearGradient id="vg" gradientUnits="userSpaceOnUse" x1="0" x2="${w}" y1="0" y2="0"><stop stop-color="#f59e0b" stop-opacity=".42"/><stop offset=".5" stop-color="#a78bca" stop-opacity=".3"/><stop offset="1" stop-color="#3b4cca" stop-opacity=".42"/></linearGradient></defs>${sort.map(rib).join("")}${node(0)}${node(1)}</svg>`;
  }
  U.after.push(draw); addEventListener("resize", draw);

  /* ---- from one total to the other */
  function bridge() {
    var b = U.value(P.side), run = b.source, top = Math.max(b.source, b.hubspot, 1), rows = b.steps.map((s) => { var a = run; run += s.amount; top = Math.max(top, run); return [s, Math.min(a, run), Math.abs(s.amount)]; });
    var bar = (cls, x, w) => `<span class="trk"><i class="${cls}" style="left:min(${Math.max(0, 100 * x / top)}%, 100% - 4px);width:max(4px,${100 * w / top}%)"></i></span>`;
    return `<section class="card flush"><div class="card-head">${U.chip("scale", "Why the totals differ")}${b.unread.length ? U.badge(n(b.unread.length, "amount") + " can’t be read", "bad") : ""}<div class="end"><div class="seg" role="group" aria-label="Deals to count">${["all"].concat(V.SIDES).map((s) => `<button type="button" id="vs-${s}" data-act="valside" data-s="${s}" aria-pressed="${P.side === s}">${s === "all" ? "All" : NAME[s]}</button>`).join("")}</div></div></div>
      <div class="bridge"><div class="stp"><b>Zoho</b>${bar("from", 0, b.source)}<span class="amt">${euro(b.source)}</span></div>
      ${rows.map((r) => `<button type="button" class="stp" id="vk-${r[0].kind}" data-act="valstep" data-k="${r[0].kind}" aria-pressed="${!!(P.pick && P.pick.kind === r[0].kind)}"><b>${esc(kind(r[0].kind))}<small>${n(r[0].deals.length, "deal")}</small></b>${bar(TONE[r[0].kind] || "grey", r[1], r[2])}<span class="amt">${r[0].amount ? diff(r[0].amount) : "€0"}</span></button>`).join("") || `<div class="stp same">${U.tile("check", "good")}<span>Nothing added, lost or changed on the way</span></div>`}
      ${b.unexplained ? `<div class="stp"><b>Not accounted for</b>${bar("bad", 0, Math.abs(b.unexplained))}<span class="amt">${diff(b.unexplained)}</span></div>` : ""}
      <div class="stp"><b>HubSpot</b>${bar("to", 0, b.hubspot)}<span class="amt">${euro(b.hubspot)}</span></div></div></section>`;
  }
  function owners() {
    return `<section class="card flush"><div class="card-head">${U.chip("users", "By owner")}</div><div class="owners">${V.owners(lines()).map((o) => { var to = Object.keys(o.to);
      return `<div><div class="grow"><b>${esc(U.person(D.zohoOwners[o.owner] || o.owner))}</b><span class="muted small">${n(o.deals, "deal")}${to.length ? ", now " + esc(to.map((h) => (h ? U.hubUser(h) : "nobody")).join(", ")) : ""}</span></div><div class="money"><b>${U.euro(to.reduce((t, h) => t + o.to[h], 0))}</b><span class="muted small">of ${U.euro(o.source)}</span></div></div>`; }).join("")}</div></section>`;
  }
  function chosen() {
    var p = P.pick, on = (w) => P.side === "all" || w.side === P.side, L = lines();
    if (p && p.kind) return L.filter((x) => x.why.some((w) => w.kind === p.kind && on(w)));
    if (p) return L.filter((x) => (x.from ? x.from.stage : "") === p.l && (x.to ? x.to.stage : "") === p.r);
    return L.filter((x) => x.why.some(on) || (x.unread && on(x.from)));
  }
  var gap = (x) => (x.to ? x.to.cents : 0) - (x.from ? x.from.cents : 0);
  var label = (x) => !x ? "" : D.pipeline.stages[x.stage] ? D.pipeline.stages[x.stage].label : x.stage;
  function why(x) { var s = {}; x.why.forEach((w) => (s[kind(w.kind) + (w.note ? ": " + w.note : "")] = 1)); return Object.keys(s).join(". ") || (x.unread ? "The amount can’t be read" : "As it was"); }
  function deals() {
    var list = chosen().slice().sort((a, b) => Math.abs(gap(b)) - Math.abs(gap(a)) || (a.id < b.id ? -1 : 1)), p = P.pick;
    var title = !p ? "Deals that differ" : p.kind ? kind(p.kind) : (p.l || "Only in HubSpot") + " to " + (p.r ? D.pipeline.stages[p.r].label : "nowhere");
    return `<section class="card flush pane" id="valdeals"><div class="card-head">${U.chip("handshake", title)}<span class="muted small">${list.length || ""}</span><div class="end">${p ? U.btn("Clear", "valclear", { cls: "ghost sm", icon: "x" }) : ""}${U.btn("Download", "valcsv", { perm: "export", cls: "sm", icon: "download" })}</div></div>
      ${list.length ? `<div class="scrollx"><table class="data"><thead><tr><th>Deal</th><th>Name</th><th>Zoho</th><th class="num">Amount</th><th>HubSpot</th><th class="num">Amount</th><th>Why</th></tr></thead><tbody>${list.map((x) => `<tr><td>${x.from ? U.rec("deals", x.id) : esc(x.id)}</td><td class="wide">${esc(U.cut(x.name, 48))}</td><td>${esc(label(x.from))}</td><td class="num">${x.from ? x.unread ? "?" : euro(x.from.cents / 100) : ""}</td><td>${x.to ? esc(label(x.to)) : `<span class="none nowrap">Not there</span>`}</td><td class="num">${x.to ? euro(x.to.cents / 100) : ""}</td><td class="wide">${esc(U.cut(why(x), 90))}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">${U.tile("check", "good")}<h2>Every deal arrives as it was</h2></div>`}</section>`;
  }
  U.views.value = () => U.head("Value", n(lines().length, "deal") + (S.mv.state() ? ", Zoho against HubSpot" : ", if this version is loaded")) + cards() +
    `<section class="card"><div class="card-head"><b>Zoho stages</b><div class="end"><b>HubSpot stages</b></div></div><div id="sankey"></div><div class="legend" style="margin-top:16px"><span><i class="dot" style="--c:#9b7bb5"></i>Same meaning</span><span><i class="dot" style="--c:#e11d48"></i>Won, lost or open mixed up, or amount misread</span><span><i class="dot" style="--c:var(--a2)"></i>Changed since the export</span><span><i class="dot" style="--c:#b7bbd0"></i>Doesn’t arrive</span></div></section>
     ${bridge()}${owners()}${deals()}`;
  var show = (same, p) => { P.pick = same ? null : p; U.render(); if (!same) U.$("#valdeals").scrollIntoView({ block: "nearest" }); };
  Object.assign(U.acts, {
    valside: (d) => { P.side = d.s; P.pick = null; U.render(); },
    valstep: (d) => show(P.pick && P.pick.kind === d.k, { kind: d.k }),
    valflow: (d) => show(P.pick && !P.pick.kind && P.pick.l === d.l && P.pick.r === d.r, { l: d.l, r: d.r }),
    valclear: () => show(true),
    valcsv: () => U.download("ferry-deal-value.csv", ["deal", "name", "source_stage", "source_amount", "hubspot_stage", "hubspot_amount", "difference", "why"], lines().map((x) => [x.id, x.name, x.from ? x.from.stage : "", x.from ? x.from.cents / 100 : "", x.to ? x.to.stage : "", x.to ? x.to.cents / 100 : "", gap(x) / 100, x.why.length || x.unread ? why(x) : ""])),
  });
  document.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && e.target.closest && e.target.closest(".rib")) { e.preventDefault(); e.target.dispatchEvent(new MouseEvent("click", { bubbles: true })); } });
})();
