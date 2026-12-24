// node tests/parity.js in.json out.json: the page's own code (web/*.js) on the cases the tests write.
const fs = require("fs");
const F = require("../web/formula.js"), E = require("../web/engine.js"), MV = require("../web/move.js"), V = require("../web/value.js");
const [cin, cout] = process.argv.slice(2);
const { D, mappings = [], formulas = [], edits = [], scenario, export: odd, values = [] } = JSON.parse(fs.readFileSync(cin, "utf8"));
E.init(D);
MV.init(D);
V.init(D);

const trial = (c) => {
  try { return F.trial(c.src, c.fields, c.spec, c.records); } catch (e) { if (!e.formula) throw e; return { error: e.text, at: e.at }; }
};
const edited = (list) => {
  const m = JSON.parse(JSON.stringify(D.sample));
  const refused = list.map((c) => { try { E.edit(m, c); return null; } catch (e) { if (!e.edit) throw e; return e.message; } });
  return { m, refused, version: E.version(m) };
};
const play = ({ mapping, decisions, size, clock, steps }) => {
  const mv = new MV.Move(() => clock), out = [];
  for (const [what, ...a] of steps) {
    let r = null;
    try {
      if (what === "load") { mv.start(a[0], mapping, D.export, decisions, size); while (mv.run.state === "running") mv.step(); }
      else if (what === "begin") { mv.start("nina", mapping, D.export, decisions, size); while (mv.batches.length < a[0]) mv.step(); }
      else if (what === "restore") { r = mv.restorePlan(a[1], a[2], a[3], a[4]); mv.restore(a[0], r); }
      else if (what === "plan") r = mv.restorePlan(...a);
      else if (what === "lineage") r = mv.lineage(D.export, [], ...a);
      else if (what === "reconcile") r = mv.reconcile();
      else mv[what](...a);
    } catch (e) { if (!e.refused) throw e; r = "refused"; }
    out.push(r);
  }
  return { out, events: mv.events, hub: mv.hub, delta: mv.delta, drifts: mv.drifts, state: mv.state(), rolled: mv.batches.filter((b) => b.rolled_back).map((b) => b.n) };
};
fs.writeFileSync(cout, JSON.stringify({
  mappings: mappings.map((m) => ({ issues: E.checkMapping(m), rehearsal: E.rehearse(m, odd), version: E.version(m), matches: MV.match(E.rehearse(m, odd), odd || D.export, {}) })),
  formulas: formulas.map(trial), edits: edits.map(edited), scenario: scenario ? play(scenario) : null,
  values: values.map((c) => { const lines = V.ledger(c.m, c.ex, c.hub, c.events, c.refused); return { lines, bridges: ["all", ...V.SIDES].map((s) => V.bridge(lines, s)), owners: V.owners(lines) }; }),
}));
