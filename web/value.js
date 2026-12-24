/* Browser copy of ferry/value.py: where every euro went, deal by deal. tests/test_value.py requires the same answers. */
var FerryValue = (function () {
  "use strict";
  var E = typeof FerryEngine !== "undefined" ? FerryEngine : require("./engine.js"), D;
  var SIDES = ["open", "won", "lost"], ORDER = ["failed", "refused", "waiting", "stage", "amount", "source", "person", "back", "added"];
  var CAUSE = { hubspot: "person", restore: "back", rollback: "back", delta: "source", notification: "source", conflict: "source", drift: "source" };
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function cents(v) { return Math.floor((v || 0) * 100 + 0.5); }
  function sideFrom(s) { var p = D.zohoStages[s]; return p === 100 ? "won" : p === 0 ? "lost" : "open"; }
  function stage(s) { return has(D.pipeline.stages, s) ? D.pipeline.stages[s] : {}; }
  function sideTo(s) { var p = stage(s).p; return p === 1 ? "won" : p === 0 ? "lost" : "open"; }
  function to(p) { return { cents: cents(p.amount), stage: p.dealstage || "", side: sideTo(p.dealstage), owner: p.hubspot_owner_id || "" }; }
  function ledger(m, ex, hub, events, refused) {
    var out = [], seen = {}, last = {}, rows = {};
    (events || []).forEach(function (e) { if (e.obj !== "deals") return; last[e.record] = e; Object.keys(e.changes).forEach(function (p) { last[e.record + "|" + p] = e; }); });
    E.rehearse(m, ex).objects.deals.forEach(function (r) { rows[r.id] = r; });
    ex.Deals.forEach(function (rec) {
      var id = rec.id, row = rows[id], amount = E.money(rec.Amount), a = { cents: cents(amount), stage: rec.Stage, side: sideFrom(rec.Stage), owner: rec.Owner };
      var planned = row.status === "error" ? null : to(row.props), fin = !hub ? planned : has(hub, id) ? to(hub[id]) : null, why = [], e; seen[id] = 1;
      function move(x, y, kind, note) {
        if (x.side === y.side) { if (x.cents !== y.cents) why.push({ kind: kind, side: x.side, cents: y.cents - x.cents, note: note }); return; }
        [[x.side, -x.cents], [y.side, y.cents]].forEach(function (s) { if (s[1]) why.push({ kind: kind, side: s[0], cents: s[1], note: note }); });
      }
      var gone = { cents: 0, side: a.side };
      if (!fin) {
        e = last[id];
        if (refused && refused[id]) move(a, gone, "refused", refused[id]);
        else if (!planned) move(a, gone, "failed", row.problems.filter(function (p) { return p.level === "error"; })[0].text);
        else if (e) move(a, gone, CAUSE[e.cause] || "back", "Not in HubSpot any more");
        else move(a, gone, "waiting", "");
      } else {
        var start = planned || a, mid = { cents: a.cents, side: start.side }, here = start;
        move(a, mid, "stage", a.stage + " became " + (stage(start.stage).label || "no stage")); move(mid, start, "amount", "“" + rec.Amount + "”");
        [["dealstage", { cents: start.cents, side: fin.side }], ["amount", fin]].forEach(function (s) { e = last[id + "|" + s[0]]; if (e && CAUSE[e.cause]) move(here, s[1], CAUSE[e.cause], ""); here = s[1]; });
      }
      out.push({ id: id, name: rec.Deal_Name, unread: amount == null && !!rec.Amount.trim(), from: a, to: fin, why: why });
    });
    Object.keys(hub || {}).filter(function (i) { return !seen[i]; }).sort().forEach(function (i) { var t = to(hub[i]); out.push({ id: i, name: hub[i].dealname || "", unread: false, from: null, to: t, why: t.cents ? [{ kind: "added", side: t.side, cents: t.cents, note: "" }] : [] }); });
    return out;
  }
  function bridge(lines, side) {
    side = side || "all"; var steps = [], told = 0, on = function (s) { return side === "all" || side === s; };
    var sum = function (k) { return lines.reduce(function (t, x) { return t + (x[k] && on(x[k].side) ? x[k].cents : 0); }, 0); }, start = sum("from"), end = sum("to");
    ORDER.forEach(function (kind) {
      var deals = [], all = 0;
      lines.forEach(function (x) { var mine = x.why.filter(function (w) { return w.kind === kind && on(w.side); }), c = mine.reduce(function (t, w) { return t + w.cents; }, 0); if (c) { deals.push({ id: x.id, name: x.name, amount: c / 100, note: mine[0].note }); all += c; } });
      if (deals.length) steps.push({ kind: kind, amount: all / 100, deals: deals }); told += all;
    });
    return { side: side, source: start / 100, hubspot: end / 100, steps: steps, unexplained: (end - start - told) / 100, unread: lines.filter(function (x) { return x.unread; }).map(function (x) { return x.id; }) };
  }
  function owners(lines) {
    var out = {};
    lines.forEach(function (x) { if (!x.from) return; var k = x.from.owner, o = out[k] = out[k] || { owner: k, deals: 0, source: 0, to: {} }; o.deals++; o.source += x.from.cents; if (x.to) o.to[x.to.owner] = (o.to[x.to.owner] || 0) + x.to.cents; });
    return Object.keys(out).sort().map(function (k) { var o = out[k]; o.source /= 100; Object.keys(o.to).forEach(function (h) { o.to[h] /= 100; }); return o; });
  }
  return { init: function (d) { D = d; }, SIDES: SIDES, ledger: ledger, bridge: bridge, owners: owners, sideTo: sideTo };
})();
if (typeof module !== "undefined") module.exports = FerryValue;
