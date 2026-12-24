/* Browser copy of ferry/formula.py: the same language, messages and results. tests/test_formula.py
   runs both on the same formulas and records. */
var FerryFormula = (function () {
  "use strict";
  var MAX_CHARS = 1000, MAX_DEPTH = 24, MAX_TEXT = 65536;
  var TOKEN = /\s*(?:([0-9]+(?:\.[0-9]+)?)|"((?:[^"]|"")*)"|([A-Za-z_][A-Za-z0-9_]*)|(<=|>=|<>|[=<>&+\-*/(),]))/y;
  var NAMES = { text: "text", number: "a number", date: "a date", bool: "yes or no", empty: "nothing" };
  var FUNCTIONS = {
    IF: ["bool same same", 3, "same", "IF(test, then, else)"], COALESCE: ["same*", 1, "same", "COALESCE(a, b, …)"],
    EMPTY: ["any", 1, "bool", "EMPTY(value)"], AND: ["bool*", 2, "bool", "AND(a, b, …)"], OR: ["bool*", 2, "bool", "OR(a, b, …)"],
    NOT: ["bool", 1, "bool", "NOT(test)"], TRIM: ["text", 1, "text", "TRIM(text)"], LOWER: ["text", 1, "text", "LOWER(text)"],
    UPPER: ["text", 1, "text", "UPPER(text)"], PROPER: ["text", 1, "text", "PROPER(text)"], LEFT: ["text number", 2, "text", "LEFT(text, count)"],
    RIGHT: ["text number", 2, "text", "RIGHT(text, count)"], LEN: ["text", 1, "number", "LEN(text)"],
    REPLACE: ["text text text", 3, "text", "REPLACE(text, find, with)"], SPLIT: ["text text number", 3, "text", "SPLIT(text, separator, part)"],
    CONTAINS: ["text text", 2, "bool", "CONTAINS(text, find)"], JOIN: ["text*", 2, "text", "JOIN(separator, a, b, …)"],
    MAP: ["text*", 3, "text", "MAP(value, from, to, …, otherwise)"], NUMBER: ["text text", 1, "number", 'NUMBER(text, "de")'],
    ROUND: ["number number", 1, "number", "ROUND(number, decimals)"], DATE: ["text text", 2, "date", 'DATE(text, "DD/MM/YYYY")'],
    DOMAIN: ["text", 1, "text", "DOMAIN(url)"], E164: ["text text", 1, "text", 'E164(phone, "31")']
  };
  var FITS = { text: ["string", "text", "phone", "email", "enum"], number: ["number"], date: ["date"] };
  var NEEDS = { number: "a number", date: "a date" };
  var H = null;                                             // money, realDate, domainFromUrl and EMAIL, from engine.js
  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function fail(text, at) { var e = new Error(text); e.formula = true; e.text = text; e.at = at || 0; throw e; }
  function chars(s) { return Array.from(s); }
  function size(s) { var n = 0; for (var i = 0; i < s.length; i++) { var c = s.charCodeAt(i); if (c < 0xdc00 || c > 0xdfff) n++; } return n; }

  /* reading */
  function tokens(src) {
    if (size(src) > MAX_CHARS) fail("A formula can have " + MAX_CHARS + " characters at most.", MAX_CHARS);
    var out = [], i = 0, m, at;
    while (src.slice(i).trim()) {
      TOKEN.lastIndex = i; m = TOKEN.exec(src);
      if (!m) { at = i + src.slice(i).length - src.slice(i).trimStart().length; fail(src[at] === '"' ? "This text has no closing quote." : "“" + String.fromCodePoint(src.codePointAt(at)) + "” isn't part of a formula.", at); }
      at = i + m[0].length - m[0].trimStart().length;
      out.push(m[1] !== undefined ? ["num", parseFloat(m[1]), at] : m[2] !== undefined ? ["text", m[2].replace(/""/g, '"'), at] : m[3] ? ["name", m[3], at] : ["op", m[4], at]);
      i += m[0].length;
    }
    out.push(["end", "", src.length]);
    return out;
  }
  function parse(src) {
    var toks = tokens(src), pos = 0;
    function peek(ops) { return toks[pos][0] === "op" && ops.indexOf(toks[pos][1]) >= 0; }
    function take() { return toks[pos++]; }
    function need(op, what) { if (!peek([op])) fail(what, toks[pos][2]); take(); }
    function binary(ops, below) {
      return function (d) {
        var left = below(d), t;
        while (peek(ops)) { t = take(); left = { k: "op", op: t[1], a: left, b: below(d), at: t[2] }; }
        return left;
      };
    }
    function unary(d) {
      if (d > MAX_DEPTH) fail("Too many levels of brackets.", toks[pos][2]);
      var t, e, args;
      if (peek(["-"])) { t = take(); return { k: "neg", a: unary(d + 1), at: t[2] }; }
      t = take();
      if (t[0] === "num" || t[0] === "text") return { k: t[0], v: t[1], at: t[2] };
      if (t[0] === "op" && t[1] === "(") { e = expr(d + 1); need(")", "A closing bracket is missing."); return e; }
      if (t[0] !== "name") fail(t[0] === "end" ? "The formula ends too early." : "“" + t[1] + "” can't stand here.", t[2]);
      if (!peek(["("])) return { k: "field", v: t[1], at: t[2] };
      take(); args = [];
      if (!peek([")"])) { args.push(expr(d + 1)); while (peek([","])) { take(); args.push(expr(d + 1)); } }
      need(")", "A closing bracket is missing.");
      return { k: "call", v: t[1].toUpperCase(), args: args, at: t[2] };
    }
    var expr = binary(["=", "<>", "<", ">", "<=", ">="], binary(["&"], binary(["+", "-"], binary(["*", "/"], unary))));
    if (toks[0][0] === "end") fail("Write a formula.", 0);
    var tree = expr(0);
    if (toks[pos][0] !== "end") fail("“" + text(toks[pos][1]) + "” can't stand here.", toks[pos][2]);
    return tree;
  }
  function fieldsOf(t) {
    if (t.k === "field") return [t.v];
    var kids = t.args || [t.a, t.b].filter(Boolean), out = [];
    kids.forEach(function (k) { fieldsOf(k).forEach(function (f) { if (out.indexOf(f) < 0) out.push(f); }); });
    return out;
  }

  /* types */
  function typeOf(t, fields) {
    var k = t.k, a, b;
    if (k === "num") return "number";
    if (k === "text") return "text";
    if (k === "field") { if (!has(fields, t.v)) fail("There is no field called " + t.v + ".", t.at); return "text"; }
    if (k === "neg") { want(t.a, "number", fields, "-"); return "number"; }
    if (k === "op") {
      if (t.op === "&") {
        [t.a, t.b].forEach(function (s) { if (typeOf(s, fields) === "bool") fail("Yes or no can't be joined to text. Use IF to choose a text.", s.at); });
        return "text";
      }
      if ("+-*/".indexOf(t.op) >= 0) { want(t.a, "number", fields, t.op); want(t.b, "number", fields, t.op); return "number"; }
      a = typeOf(t.a, fields); b = typeOf(t.b, fields);
      if (a !== b) fail("This compares " + NAMES[a] + " with " + NAMES[b] + ".", t.at);
      if (a === "bool") fail("Compare values here, not yes or no.", t.at);
      return "bool";
    }
    if (!has(FUNCTIONS, t.v)) fail("There is no function called " + t.v + ".", t.at);
    var f = FUNCTIONS[t.v], spec = f[0].split(" "), many = spec[0].slice(-1) === "*", same = null;
    if (t.args.length < f[1] || (!many && t.args.length > spec.length)) fail("Write it as " + f[3] + ".", t.at);
    t.args.forEach(function (x, i) {
      var w = many ? spec[0].slice(0, -1) : spec[i], ty;
      if (w === "any") typeOf(x, fields);
      else if (w === "same") {
        ty = typeOf(x, fields);
        if (ty === "bool") fail(t.v + " needs a value here, not yes or no.", x.at);
        if (same && ty !== same) fail(t.v + " gives " + NAMES[same] + " in one case and " + NAMES[ty] + " in another.", x.at);
        same = same || ty;
      } else want(x, w, fields, t.v);
    });
    literals(t.v, t.args);
    return f[2] === "same" ? same : f[2];
  }
  function want(node, w, fields, name) {
    var t = typeOf(node, fields);
    if (t !== w) fail(name + " needs " + NAMES[w] + " here, and this is " + NAMES[t] + "." + (w === "number" && t === "text" ? " Wrap it in NUMBER()." : ""), node.at);
  }
  function literals(name, a) {
    var x = a[1];
    if (name === "NUMBER" && x && (x.k !== "text" || (x.v !== "de" && x.v !== "en"))) fail('Write "de" for 1.234,50 or "en" for 1,234.50.', x.at);
    if (name === "DATE" && (x.k !== "text" || !dateFormat(x.v))) fail('Write the format with DD, MM and YYYY, like "DD/MM/YYYY".', x.at);
    if (name === "E164" && x && (x.k !== "text" || !/^[1-9][0-9]{0,2}$/.test(x.v))) fail('Write the country code in digits, like "31".', x.at);
    if (name === "ROUND" && x && (x.k !== "num" || [0, 1, 2, 3, 4, 5, 6].indexOf(x.v) < 0)) fail("Decimals are a whole number from 0 to 6.", x.at);
  }
  function dateFormat(f) {
    var m = /^(DD|MM|YYYY)([/.\- ])(DD|MM|YYYY)\2(DD|MM|YYYY)$/.exec(f);
    return m && m[1] !== m[3] && m[3] !== m[4] && m[1] !== m[4] ? [[m[1], m[3], m[4]], m[2]] : null;
  }

  /* running */
  function cut(v) { if (size(v) > MAX_TEXT) fail("The text gets too long."); return v; }
  function finite(n) { if (!isFinite(n) || Math.abs(n) >= 1e15) fail("The number is too large."); return n; }
  function round(n, d) { var p = Math.pow(10, d), x = Math.floor(Math.abs(n) * p + 0.5) / p; return n < 0 && x ? -x : x; }
  function text(v) {
    if (v == null) return "";
    if (typeof v !== "number") return v;
    v = round(finite(v), 6);
    return Number.isInteger(v) ? String(v) : v.toFixed(6).replace(/0+$/, "");
  }
  function number(s, locale) {
    s = s.replace(/\s/g, "");
    if (!s) return null;
    if (locale) {
      var sign = s[0] === "-" ? "-" : "", body = (sign ? s.slice(1) : s).replace(/€/g, "");
      if (locale === "de" ? /^([0-9]{1,3}(\.[0-9]{3})+(,[0-9]+)?|[0-9]+(,[0-9]+)?)$/.test(body) : /^([0-9]{1,3}(,[0-9]{3})+(\.[0-9]+)?|[0-9]+(\.[0-9]+)?)$/.test(body))
        return finite(parseFloat(sign + (locale === "de" ? body.replace(/\./g, "").replace(",", ".") : body.replace(/,/g, ""))));
    } else { var n = H.money(s); if (n !== null) return finite(n); }
    fail("Can't read “" + chars(s).slice(0, 40).join("") + "” as a number.");
  }
  function date(s, fmt) {
    s = s.trim(); if (!s) return null;
    var f = dateFormat(fmt), parts = s.split(f[1]), v = {};
    if (parts.length === 3 && parts.every(function (p, i) { v[f[0][i]] = p; return (f[0][i] === "YYYY" ? /^[0-9]{4}$/ : /^[0-9]{1,2}$/).test(p); }) && H.realDate(+v.YYYY, +v.MM, +v.DD))
      return v.YYYY + "-" + ("0" + v.MM).slice(-2) + "-" + ("0" + v.DD).slice(-2);
    fail("Can't read “" + chars(s).slice(0, 40).join("") + "” as " + fmt + ".");
  }
  function e164(s, country) {
    s = s.trim(); if (!s) return "";
    var d = s.split("(0)").join("").replace(/[\s\-().]/g, "");
    if (d.slice(0, 2) === "00") d = "+" + d.slice(2);
    if (d[0] !== "+" && country) d = "+" + country + (d[0] === "0" ? d.slice(1) : d);
    if (!/^\+[1-9][0-9]{7,14}$/.test(d)) fail("Can't read “" + chars(s).slice(0, 40).join("") + "” as a phone number" + (d[0] === "+" ? "." : " without a country code."));
    return d;
  }
  function none(v) { return v == null || v === ""; }
  function run(t, rec) {
    var k = t.k, a, i, v;
    if (k === "num" || k === "text") return t.v;
    if (k === "field") return String(rec[t.v] || "");
    if (k === "neg") { a = run(t.a, rec); return a === null ? null : a ? -a : a; }
    if (k === "op") return op(t.op, run(t.a, rec), run(t.b, rec));
    if (t.v === "IF") return run(t.args[run(t.args[0], rec) ? 1 : 2], rec);
    if (t.v === "COALESCE") { v = null; for (i = 0; i < t.args.length; i++) { v = run(t.args[i], rec); if (!none(v)) break; } return v; }
    if (t.v === "AND") return t.args.every(function (x) { return run(x, rec); });
    if (t.v === "OR") return t.args.some(function (x) { return run(x, rec); });
    return call(t.v, t.args.map(function (x) { return run(x, rec); }));
  }
  function cmp(a, b) {                                      // by code point, as Python compares
    if (typeof a === "number") return a - b;
    var x = chars(a), y = chars(b), i = 0;
    while (i < x.length && i < y.length && x[i] === y[i]) i++;
    return i === x.length || i === y.length ? x.length - y.length : x[i].codePointAt(0) - y[i].codePointAt(0);
  }
  function op(o, a, b) {
    if (o === "&") return cut(text(a) + text(b));
    if (o === "=" || o === "<>") return (none(a) || none(b) ? none(a) && none(b) : a === b) === (o === "=");
    if (none(a) || none(b)) return "+-*/".indexOf(o) >= 0 ? null : false;
    if (o === "<") return cmp(a, b) < 0; if (o === ">") return cmp(a, b) > 0;
    if (o === "<=") return cmp(a, b) <= 0; if (o === ">=") return cmp(a, b) >= 0;
    if (o === "/" && b === 0) fail("This divides by zero.");
    return finite(o === "+" ? a + b : o === "-" ? a - b : o === "*" ? a * b : a / b);
  }
  function count(n) { return n == null ? 0 : Math.max(0, Math.trunc(n)); }
  function call(name, a) {
    var v = a[0], parts, n, i;
    switch (name) {
      case "EMPTY": return none(v);
      case "NOT": return !v;
      case "TRIM": return v.replace(/\s+/g, " ").trim();
      case "LOWER": return v.toLowerCase();
      case "UPPER": return v.toUpperCase();
      case "PROPER": return v.replace(/\p{L}+/gu, function (w) { var c = chars(w); return c[0].toUpperCase() + c.slice(1).join("").toLowerCase(); });
      case "LEFT": return chars(v).slice(0, count(a[1])).join("");
      case "RIGHT": return count(a[1]) ? chars(v).slice(-count(a[1])).join("") : "";
      case "LEN": return size(v);
      case "REPLACE":
        if (!a[1]) return v;
        parts = v.split(a[1]);
        if (size(v) + (parts.length - 1) * (size(a[2]) - size(a[1])) > MAX_TEXT) fail("The text gets too long.");
        return parts.join(a[2]);
      case "SPLIT":
        parts = a[1] ? v.split(a[1]) : [v]; n = Math.trunc(a[2] || 0); i = n > 0 ? n - 1 : parts.length + n;
        return n && i >= 0 && i < parts.length ? parts[i].trim() : "";
      case "CONTAINS": return v.toLowerCase().indexOf(a[1].toLowerCase()) >= 0;
      case "JOIN": return cut(a.slice(1).filter(Boolean).join(v));
      case "MAP":
        parts = a.slice(1);
        for (i = 0; i < parts.length - 1; i += 2) if (parts[i] === v) return parts[i + 1];
        return parts.length % 2 ? parts[parts.length - 1] : "";
      case "NUMBER": return number(v, a[1]);
      case "ROUND": return v === null ? null : finite(round(v, a.length > 1 ? a[1] : 0));
      case "DATE": return date(v, a[1]);
      case "DOMAIN": return H.domainFromUrl(v) || "";
    }
    return e164(v, a[1]);
  }

  /* against a target */
  function check(src, fields, spec) {
    var tree = parse(src), t, m, near;
    try { t = typeOf(tree, fields); } catch (e) {
      m = e.formula && /^There is no (field|function) called (\w+)\.$/.exec(e.text);
      near = m && closest(m[2], Object.keys(m[1] === "field" ? fields : FUNCTIONS));
      if (!e.formula) throw e;
      fail(e.text + (near ? " Did you mean " + near + "?" : ""), e.at);
    }
    if (!Object.keys(FITS).some(function (k) { return FITS[k].indexOf(spec.type) >= 0; })) fail("A formula can't set " + ("aeiou".indexOf(spec.type[0]) >= 0 ? "an " : "a ") + spec.type + ".", 0);
    if ((FITS[t] || []).indexOf(spec.type) < 0) fail("The property needs " + (NEEDS[spec.type] || "text") + ", and this gives " + NAMES[t] + ".", 0);
    return [tree, t];
  }
  function refusal(spec, v) {
    if (spec.type === "enum" && spec.options.indexOf(v) < 0) return "not an option";
    if (spec.type === "email" && !H.EMAIL.test(v)) return "not a valid email";
    if (spec.max && size(v) > spec.max) return "longer than " + spec.max;
    return null;
  }
  function trial(src, fields, spec, records) {
    var c = check(src, fields, spec), reads = fieldsOf(c[0]), totals = { ok: 0, empty: 0, refused: 0, failed: 0 };
    var rows = records.map(function (rec) {
      var row = { id: rec.id, reads: {}, value: null, note: null }, v;
      reads.forEach(function (f) { row.reads[f] = rec[f] == null ? "" : rec[f]; });
      try {
        v = run(c[0], rec); row.value = v === "" ? null : v;
        row.note = none(v) ? null : refusal(spec, v);
        row.state = none(v) ? "empty" : row.note ? "refused" : "ok";
      } catch (e) { if (!e.formula) throw e; row.state = "failed"; row.note = e.text; }
      totals[row.state]++; return row;
    });
    return { type: c[1], reads: reads, totals: totals, rows: rows };
  }
  /* the nearest name, by the same measure as Python's difflib: matching blocks */
  function matching(a, b) {
    if (!a || !b) return 0;
    var best = 0, ai = 0, bi = 0, i, j, k;
    for (i = 0; i < a.length; i++) for (j = 0; j < b.length; j++) { for (k = 0; a[i + k] && a[i + k] === b[j + k]; k++); if (k > best) { best = k; ai = i; bi = j; } }
    return best ? best + matching(a.slice(0, ai), b.slice(0, bi)) + matching(a.slice(ai + best), b.slice(bi + best)) : 0;
  }
  function closest(word, options) {
    var best = null, score = 0.6, w = word.toLowerCase();
    options.forEach(function (o) { var s = 2 * matching(o.toLowerCase(), w) / (o.length + w.length); if (s > score || (s === score && (!best || o.toLowerCase() > best.toLowerCase()))) { score = s; best = o; } });
    return best;
  }
  return { use: function (h) { H = h; }, parse: parse, check: check, trial: trial, run: run, fieldsOf: fieldsOf, refusal: refusal, FUNCTIONS: FUNCTIONS };
})();
if (typeof module !== "undefined") module.exports = FerryFormula;
