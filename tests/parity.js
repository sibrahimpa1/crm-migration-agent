// node tests/parity.js in.json out.json: web/engine.js on the mappings tests/test_parity.py writes.
const fs = require("fs");
const E = require("../web/engine.js");
const [cin, cout] = process.argv.slice(2);
const { D, mappings } = JSON.parse(fs.readFileSync(cin, "utf8"));
E.init(D);
fs.writeFileSync(cout, JSON.stringify(mappings.map((m) => ({ issues: E.checkMapping(m), rehearsal: E.rehearse(m) }))));
