/* Map: the two systems side by side, a line for everything that moves, and an inspector for one line.
   Companies, contacts, deals, stages and owners are the same canvas. */
(function () {
  "use strict";
  var U = UI, S = U.S, D = U.D, E = U.E, F = U.F, esc = U.esc;
  var TABS = [["companies", "Companies"], ["contacts", "Contacts"], ["deals", "Deals"], ["stages", "Stages"], ["owners", "Owners"]];
  var isObj = (o) => E.ORDER.includes(o);
  var tab = () => S.path[0] || "companies";
  var rowTo = (obj, to) => S.m.fields[obj].find((r) => r.to === to);
  /* two fields can point at one property until someone fixes it, so a line is known by both ends */
  var rowAt = (obj, l, to) => S.m.fields[obj].find((r) => r.to === to && (r.from === l || E.reads(r).includes(l))) || rowTo(obj, to);
  var fixed = (obj, t) => ((S.m.constants || {})[obj] || {})[t];
  var filled = (obj, t) => ((S.m.fill_empty || {})[obj] || {})[t];
  var worst = (l) => l.some((i) => i.level === "block") ? "block" : l.some((i) => i.level === "warn") ? "warn" : "ok";

  var TYPE = { text: "type", string: "type", textarea: "file-text", url: "globe", email: "mail", phone: "phone", currency: "euro", number: "euro", date: "calendar-days", picklist: "list", enum: "list", owner: "user-round", lookup: "building-2", association: "building-2", stage: "flag", pipeline: "workflow" };
  var NOUN = { string: "Text", text: "Long text", phone: "Phone", email: "Email", number: "Number", date: "Date", enum: "List of options", owner: "Owner", stage: "Deal stage", pipeline: "Pipeline", association: "Link to a company" };
  /* ---- what the canvas shows, for any tab */
  function model(t) {
    if (t === "stages") {
      var P = D.pipeline.stages;
      return { left: Object.keys(D.zohoStages).map((z) => ({ id: z, name: z, note: D.zohoStages[z] + "% likely", icon: "flag" })), right: Object.keys(P).map((h) => ({ id: h, name: P[h].label, note: Math.round(P[h].p * 100) + "% likely", icon: "flag" })),
               wires: Object.keys(D.zohoStages).filter((z) => P[S.m.stages[z]]).map((z) => ({ l: z, r: S.m.stages[z], key: z, state: worst(S.iss.stages.filter((i) => i.field === z)) })), leftName: "Zoho stages", rightName: "HubSpot stages" };
    }
    if (t === "owners") return { left: Object.keys(D.zohoOwners).map((z) => ({ id: z, name: U.person(D.zohoOwners[z]), note: D.zohoOwners[z], icon: "user-round" })), right: Object.keys(D.hubOwners).map((h) => ({ id: h, name: U.person(D.hubOwners[h]), note: D.hubOwners[h], icon: "user-round" })),
      wires: Object.keys(D.zohoOwners).filter((z) => S.m.owners[z]).map((z) => ({ l: z, r: S.m.owners[z], key: z, state: worst(S.iss.owners.filter((i) => i.field === z)) })), leftName: "Zoho owners", rightName: "HubSpot users" };
    var src = D.zohoFields[E.OBJECTS[t]], dst = D.hubspot[t], recs = S.ex[E.OBJECTS[t]], wires = [];
    S.m.fields[t].forEach((r) => {
      var st = worst(S.iss[t].filter((i) => i.to === r.to && i.field === r.from)), from = E.reads(r); if (!from.length) from = [r.from];
      from.forEach((f) => wires.push({ l: f, r: r.to, key: r.to + "|" + r.from, state: st, formula: r.transform === "formula" }));
    });
    return { left: Object.keys(src).map((f) => { var x = recs.find((r) => r[f]); return { id: f, name: f, icon: TYPE[src[f]], note: !x ? "Always empty" : f === "Owner" ? U.person(D.zohoOwners[x[f]]) : x[f] }; }),
             right: Object.keys(dst).filter((p) => p !== "zoho_id").map((p) => ({ id: p, name: p, req: dst[p].required, icon: TYPE[dst[p].type], note: fixed(t, p) != null ? "Always " + fixed(t, p) : filled(t, p) != null ? "If empty: " + filled(t, p) : NOUN[dst[p].type],
               state: worst(S.iss[t].filter((i) => i.to === p && !rowTo(t, p))) })),
             wires: wires, leftName: "Zoho " + E.OBJECTS[t], rightName: "HubSpot " + t };
  }
  /* The selection is a line: {l, r}. Either end may be missing. */
  function sel(M) {
    var s = S.sel; if (!s || s.tab !== tab()) return null;
    if (s.r && !M.right.some((x) => x.id === s.r) || s.l && !M.left.some((x) => x.id === s.l)) return null;
    return s;
  }
  function pick(t, l, r) {
    var M = model(t), w = l ? M.wires.find((x) => x.l === l && (!r || x.r === r)) : M.wires.find((x) => x.r === r);
    S.sel = { tab: t, l: w ? w.l : l, r: w ? w.r : r }; S.draft = {}; U.render();
  }

  /* ---- changes, in the words of ferry/edits.py */
  function connect(t, l, r, was) {
    S.sel = { tab: t, l: l, r: r }; S.draft = {};
    if (t === "stages") return U.edit(l + " goes to " + D.pipeline.stages[r].label, { do: "stage", stage: l, to: r });
    if (t === "owners") return U.edit(U.person(D.zohoOwners[l]) + "’s records go to " + U.hubUser(r), { do: "owner", owner: l, to: r });
    U.edit(l + " goes to " + r, { do: "field", obj: t, from: l, to: r, was: was });
  }
  function fixes(where, i) {
    var f = i.fix, o = [];
    if (!f) return o;
    var row = isObj(where) && S.m.fields[where].find((r) => r.from === i.field && r.to === i.to);
    if (f.transform) o.push([U.CONV[f.transform], [{ do: "field", obj: where, from: i.field, to: i.to, transform: f.transform }]]);
    if (f.suggest || f.to) { var to = f.suggest || f.to; o.push(["Send to " + to, [{ do: "field", obj: where, from: i.field, to: to, was: row ? i.to : undefined }].concat(to === "lead_source" ? LEAD.map((v) => ({ do: "value", obj: where, to: to, value: v[0], option: v[1] })) : [])]); }
    if (f.constant) Object.keys(f.constant).forEach((k) => o.push(["Use " + f.constant[k] + " for all", [{ do: "constant", obj: where, to: k, value: f.constant[k] }]]));
    if (f.stage) o.push(["Send to " + D.pipeline.stages[f.stage].label, [{ do: "stage", stage: i.field, to: f.stage }]]);
    if (f.owner) o.push(["Send to " + U.hubUser(f.owner), [{ do: "owner", owner: i.field, to: f.owner }]]);
    return o;
  }
  var LEAD = [["Web Download", "Website"], ["Chat", "Website"]];
  function problem(where, i, k) {
    var fx = fixes(where, i).map((f, j) => U.btn(f[0], "fix", { perm: "mapping.edit", data: { where: where, i: k, j: j }, cls: "sm", key: "fix-" + where + k + j })).join("");
    if (i.fix && i.fix.approve_owner) fx = U.btn("Approve " + U.hubUser(i.fix.approve_owner), "approve", { perm: "owners.approve", data: { owner: i.field, to: i.fix.approve_owner }, cls: "sm", key: "approve-" + i.field });
    if (!fx && isObj(where) && S.m.fields[where].some((r) => r.to === i.to) && !(S.sel && S.sel.r === i.to)) fx = U.btn("Open", "open", { data: { obj: where, to: i.to }, cls: "sm", key: "open-" + where + k });
    var text = isObj(where) || where === "stages" ? i.text : i.text.replace(/[a-z.]+@brightwater\.example/g, (e) => U.person(e));
    return `<li class="${i.level}">${U.icon(U.LEVEL[i.level])}<p>${esc(text)}</p>${fx ? `<div class="row">${fx}</div>` : ""}</li>`;
  }
  var problems = (where, list) => list.length ? `<ul class="probs">${list.map((i) => problem(where, i, S.iss[where].indexOf(i))).join("")}</ul>` : "";

  /* ---- inspector */
  function allProblems(t) {
    var here = S.iss[t].filter((i) => i.level !== "info"), auto = E.ORDER.concat("stages").reduce((a, w) => a + S.iss[w].filter((i) => i.level === "block" && fixes(w, i).length).length, 0);
    var elsewhere = TABS.filter((x) => x[0] !== t && S.iss[x[0]].some((i) => i.level === "block"));
    return `<div class="card-head">${here.length ? U.chip("list-checks", "To check") + `<span class="muted small">${here.length}</span>` : U.chip("check", "Nothing to fix")}</div>${problems(t, here)}${t === "owners" && here.some((i) => i.fix && i.fix.approve_owner) && !U.may("owners.approve") ? U.btn("Continue as Omar", "as", { data: { user: "omar" }, cls: "ghost sm", icon: "user-check" }) : ""}
      ${auto > 1 ? `<div class="row">${U.btn("Apply " + auto + " suggested fixes", "fixall", { perm: "mapping.edit", cls: "primary wide", key: "fixall", icon: "sparkles" })}</div>` : ""}
      ${elsewhere.length ? `<p class="more">Also: ${elsewhere.map((x) => `<a href="#map/${x[0]}">${x[1]} (${S.iss[x[0]].filter((i) => i.level === "block").length})</a>`).join(", ")}</p>` : !S.blocks.length ? `<div class="row"><a class="btn primary wide" href="#rehearse">Rehearse${U.icon("arrow-right")}</a></div>` : ""}`;
  }
  function samples(t, r) {
    var spec = D.hubspot[t][r.to], got = S.reh.objects[t], reads = E.reads(r), out = [];
    S.ex[E.OBJECTS[t]].some((x) => {
      var v = reads.map((f) => x[f]).filter(Boolean); if (!v.length) return false;
      var cp = E.convert(t, x, S.m), p = cp[1].find((q) => q.field === r.from && q.level !== "info");
      out.push(`<tr><td>${U.rec(t, x.id)}</td><td class="from">${esc(U.cut(v.join(", "), 42))}</td><td class="to">${cp[0][r.to] == null ? `<span class="${p ? "bad-t" : "none"}">${esc(p ? p.text : "empty")}</span>` : U.val(r.to, cp[0][r.to])}</td></tr>`);
      return out.length >= 6;
    });
    return spec && got ? `<table class="samp"><thead><tr><th>Record</th><th>Zoho</th><th>HubSpot</th></tr></thead><tbody>${out.join("")}</tbody></table>` : "";
  }
  function defaults(t, to, has) {
    var spec = D.hubspot[t][to], kind = has ? "fill" : "constant", cur = has ? filled(t, to) : fixed(t, to), id = kind + "-" + to;
    var list = spec.type === "enum" ? spec.options : spec.type === "owner" ? Object.keys(D.hubOwners).map((k) => [k, U.hubUser(k)]) : spec.type === "stage" ? Object.keys(D.pipeline.stages).map((k) => [k, D.pipeline.stages[k].label]) : spec.type === "pipeline" ? [[D.pipeline.id, D.pipeline.label]] : null;
    if (!list && !["string", "text", "phone", "date"].includes(spec.type)) return "";
    var common = `id="${id}" data-in="default" data-kind="${kind}" data-obj="${t}" data-to="${to}"${U.may("mapping.edit") ? "" : " disabled"}`;
    return `<label class="f"><span>${has ? "If empty" : "Same for all"}</span>${list ? `<select ${common}>${U.options(list, cur, has ? "Leave empty" : "Not set")}</select>` : `<input type="${spec.type === "date" ? "date" : "text"}" ${common} value="${esc(cur || "")}" maxlength="255">`}</label>`;
  }
  var route = (a, b) => `<h2 class="route"><span class="badge src">${esc(a)}</span>${U.icon("arrow-right")}<span class="badge dst">${esc(b)}</span></h2>`;
  function inspectField(t, s) {
    var src = D.zohoFields[E.OBJECTS[t]], dst = D.hubspot[t], r = s.r && rowAt(t, s.l, s.r), dis = U.may("mapping.edit") ? "" : " disabled";
    var props = Object.keys(dst).filter((p) => p !== "zoho_id").map((p) => [p, p + (dst[p].required ? " (required)" : "") + (rowTo(t, p) && p !== s.r ? ", taken" : "")]);
    var h = route(r ? r.from : s.l || "Nothing", s.r || "nothing");
    if (!r) {
      h += problems(t, S.iss[t].filter((i) => i.to === s.r));
      if (s.r) return h + `<label class="f"><span>From</span><select id="source" data-in="source" data-obj="${t}" data-to="${s.r}"${dis}>${U.options(Object.keys(src), "", "No field")}</select></label>${defaults(t, s.r, false)}`;
      return h + `<label class="f"><span>Property</span><select id="target" data-in="target" data-obj="${t}" data-from="${s.l}"${dis}>${U.options(props, "", "Not moved")}</select></label>`;
    }
    var fit = E.fitting(t, r.from, r.to), formula = ["string", "text", "phone", "email", "enum", "number", "date"].includes(dst[r.to].type), cur = S.draft.on ? "formula" : r.transform || "none";
    var conv = [fit].concat(formula ? ["formula"] : [], cur).filter((x, i, a) => a.indexOf(x) === i).map((x) => [x, U.CONV[x]]);
    h += problems(t, S.iss[t].filter((i) => i.to === r.to && i.field === r.from));
    h += `<label class="f"><span>Property</span><select id="target" data-in="target" data-obj="${t}" data-from="${r.from}" data-was="${r.to}"${dis}>${U.options(props, r.to)}</select></label>
      <label class="f"><span>Conversion</span><select id="conv" data-in="conv" data-obj="${t}" data-from="${r.from}" data-to="${r.to}"${dis}>${U.options(conv, cur)}</select></label>`;
    if (cur === "formula") h += editor(t, r);
    if (cur === "picklist") {
      var used = E.usedValues(t, r.from, S.ex);
      h += `<table class="vals"><thead><tr><th>Zoho value</th><th class="num">Records</th><th>HubSpot option</th></tr></thead><tbody>${Object.keys(used).sort().map((v, i) => { var c = (r.values || {})[v], ok = (dst[r.to].options || []).includes(c);
        return `<tr><td>${esc(v)}</td><td class="num">${used[v]}</td><td><select id="v-${i}" class="${ok ? "" : "bad"}" aria-label="Option for ${esc(v)}" data-in="value" data-obj="${t}" data-to="${r.to}" data-value="${esc(v)}"${dis}>${U.options(dst[r.to].options || [], c, "No option")}</select></td></tr>`; }).join("")}</tbody></table>`;
    }
    if (cur !== "formula") h += samples(t, r);
    return h + defaults(t, r.to, true) + `<div class="row">${U.btn("Don’t move this field", "unmap", { perm: "mapping.edit", data: { obj: t, to: r.to }, cls: "ghost sm", icon: "x" })}</div>`;
  }

  /* ---- the formula editor */
  var draftOf = (r) => S.draft.text != null ? S.draft.text : r.transform === "formula" ? r.formula : r.from;
  function attempt(t, to, text) {
    try { return F.trial(text, D.zohoFields[E.OBJECTS[t]], D.hubspot[t][to], S.ex[E.OBJECTS[t]]); }
    catch (e) { if (!e.formula) throw e; return { error: e.text, at: e.at }; }
  }
  function editor(t, r) {
    return `<div class="fx"><label for="fx">Formula</label><div class="fxb"><textarea id="fx" data-in="fx" data-obj="${t}" data-from="${r.from}" data-to="${r.to}" rows="3" spellcheck="false" autocapitalize="off" maxlength="1000" aria-describedby="fxr" role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="fxl"${U.may("mapping.edit") ? "" : " readonly"}>${esc(draftOf(r))}</textarea><ul id="fxl" role="listbox" hidden></ul></div><div id="fxr" aria-live="polite">${result(t, r, draftOf(r))}</div></div>`;
  }
  function result(t, r, text) {
    var g = attempt(t, r.to, text), saved = r.transform === "formula" && r.formula === text, save = U.btn(saved ? "Saved" : "Use formula", "usefx", { perm: "mapping.edit", cls: "primary", key: "usefx", off: g.error ? "Fix the formula first" : saved ? "Nothing to save" : "" });
    if (g.error) return `<p class="err">${esc(g.error)}</p><pre class="caret">${esc(text.slice(Math.max(0, g.at - 24), g.at).replace(/\n/g, " "))}<mark>${esc((text[g.at] || " ").replace(/\n/g, " "))}</mark>${esc(text.slice(g.at + 1, g.at + 20).replace(/\n/g, " "))}</pre><div class="row">${save}</div>`;
    var T = g.totals, bad = g.rows.filter((x) => x.state === "failed" || x.state === "refused"), rows = bad.slice(0, 4).concat(g.rows.filter((x) => x.state === "ok").slice(0, 6 - Math.min(4, bad.length)));
    return `<p class="tally">${U.badge(T.ok + " filled", "good")}${T.empty ? U.badge(T.empty + " empty") : ""}${T.refused ? U.badge(T.refused + " refused by HubSpot", "bad") : ""}${T.failed ? U.badge(T.failed + " can’t be read", "bad") : ""}</p><div class="row">${save}</div>
      <table class="samp"><thead><tr><th>Record</th><th>Zoho</th><th>HubSpot</th></tr></thead><tbody>${rows.map((x) => `<tr><td>${U.rec(t, x.id)}</td><td class="from">${g.reads.map((f) => esc(U.cut(x.reads[f] || "empty", 28))).join("<br>")}</td><td class="to">${x.note ? `<span class="bad-t">${esc(x.value == null ? x.note : U.cut(x.value, 30) + ": " + x.note)}</span>` : U.val(r.to, x.value)}</td></tr>`).join("")}</tbody></table>`;
  }
  /* completion for the word at the caret */
  function complete(ta) {
    var ul = U.$("#fxl"), at = ta.selectionStart, w = /[A-Za-z_][A-Za-z0-9_]*$/.exec(ta.value.slice(0, at)), t = ta.dataset.obj, list = [];
    var quoted = (ta.value.slice(0, at).match(/"/g) || []).length % 2;
    if (w && !quoted) { var q = w[0].toLowerCase(); list = Object.keys(D.zohoFields[E.OBJECTS[t]]).map((f) => [f, "field"]).concat(Object.keys(F.FUNCTIONS).map((f) => [f, F.FUNCTIONS[f][3]])).filter((x) => x[0].toLowerCase().startsWith(q) && x[0] !== w[0]).slice(0, 7); }
    complete.on = list.length ? 0 : -1; complete.list = list; complete.word = w ? w[0] : "";
    ul.hidden = !list.length; ta.setAttribute("aria-expanded", String(!!list.length)); draw(ta);
  }
  function draw(ta) {
    U.$("#fxl").innerHTML = (complete.list || []).map((x, i) => `<li role="option" id="fx-${i}" aria-selected="${i === complete.on}" data-act="complete" data-i="${i}"><b>${esc(x[0])}</b> <span>${esc(x[1])}</span></li>`).join("");
    if (complete.on >= 0) ta.setAttribute("aria-activedescendant", "fx-" + complete.on); else ta.removeAttribute("aria-activedescendant");
  }
  function insert(i) {
    var ta = U.$("#fx"), x = complete.list[i], at = ta.selectionStart, a = at - complete.word.length, call = x[1] !== "field";
    ta.setRangeText(x[0] + (call ? "()" : ""), a, at, "end"); if (call) ta.selectionStart = ta.selectionEnd = ta.selectionEnd - 1;
    ta.focus(); typed(ta); U.$("#fxl").hidden = true; complete.list = []; ta.setAttribute("aria-expanded", "false");
  }
  function typed(ta) { S.draft = { on: true, text: ta.value }; U.$("#fxr").innerHTML = result(ta.dataset.obj, rowAt(ta.dataset.obj, ta.dataset.from, ta.dataset.to), ta.value); }

  function inspectPair(t, s) {
    var stage = t === "stages", dis = U.may("mapping.edit") ? "" : " disabled";
    if (!s.l) return allProblems(t);
    var cur = stage ? S.m.stages[s.l] : S.m.owners[s.l], list = stage ? Object.keys(D.pipeline.stages).map((k) => [k, D.pipeline.stages[k].label + ", " + Math.round(D.pipeline.stages[k].p * 100) + "%"]) : Object.keys(D.hubOwners).map((k) => [k, U.hubUser(k)]);
    var recs = [].concat(...(stage ? ["Deals"] : ["Accounts", "Contacts", "Deals"]).map((o) => S.ex[o].filter((r) => r[stage ? "Stage" : "Owner"] === s.l)));
    return `${route(stage ? s.l : U.person(D.zohoOwners[s.l]), cur ? (stage ? D.pipeline.stages[cur].label : U.hubUser(cur)) : "nobody")}
      ${problems(t, S.iss[t].filter((i) => i.field === s.l))}
      <label class="f"><span>${stage ? "HubSpot stage" : "HubSpot user"}</span><select id="pair" data-in="pair" data-tab="${t}" data-l="${esc(s.l)}"${dis}>${U.options(list, cur, stage ? null : "Nobody")}</select></label><p class="tally">${U.badge(recs.length + (stage ? " deals" : " records"), "accent")}</p>`;
  }

  /* ---- the canvas */
  function shore(M, side, s) {
    var hit = {}; M.wires.forEach((w) => { var k = side === "left" ? w.l : w.r; hit[k] = hit[k] === "block" ? "block" : w.state === "ok" && hit[k] ? hit[k] : w.state; });
    return `<div class="shore ${side}"><h2>${U.tile("database", side === "left" ? "from" : "to")}${esc(side === "left" ? M.leftName : M.rightName)}</h2><ul>${M[side].map((x) => {
      var on = s && (side === "left" ? s.l === x.id : s.r === x.id), st = hit[x.id] || (x.state && x.state !== "ok" ? x.state : "idle");
      return `<li class="${st}${on ? " on" : ""}" data-side="${side}" data-id="${esc(x.id)}"><button type="button" id="${side[0]}-${esc(x.id)}" data-act="pick" data-side="${side}" data-id="${esc(x.id)}" aria-pressed="${!!on}">${U.tile(x.icon, side === "left" ? "from" : "to")}<span class="tx"><b title="${esc(x.name)}">${esc(x.name)}${x.req ? '<i title="Required">*</i>' : ""}</b><small>${esc(U.cut(x.note, 60))}</small></span></button><span class="port"${side === "left" && U.may("mapping.edit") ? ` data-drag="${esc(x.id)}" title="Drag to connect"` : ""}></span></li>`;
    }).join("")}</ul></div>`;
  }
  U.views.map = function () {
    var t = tab(), M = model(t), s = sel(M);
    var tools = (label, act, icon, list) => `<button type="button" class="icon" id="${act}" data-act="${act}" aria-label="${label}" title="${esc(list.length ? label + ": " + list[list.length - 1].what : "Nothing to " + act)}"${list.length ? "" : ' aria-disabled="true"'}>${U.icon(icon)}</button>`;
    return U.head("Map", S.blocks.length ? U.n(S.blocks.length, "problem") + " to fix before the load" : "Version " + S.version + ", nothing to fix", `<nav class="seg" aria-label="What to map">${TABS.map((x) => { var b = S.iss[x[0]].filter((i) => i.level === "block").length; return `<a href="#map/${x[0]}"${x[0] === t ? ' aria-current="page"' : ""}>${x[1]}${b ? `<span class="count bad" title="${b} to fix">${b}</span>` : ""}</a>`; }).join("")}</nav>${tools("Undo", "undo", "undo-2", S.undo)}${tools("Redo", "redo", "redo-2", S.redo)}`) + `<div class="chart"><div class="sound card" id="sound">${shore(M, "left", s)}<div class="water"></div>${shore(M, "right", s)}<svg id="wires" aria-hidden="true"></svg></div>
      <aside class="insp card${s ? " open" : ""}" aria-label="Details" data-scroll="insp">${s ? `<div class="up">${U.btn("All problems", "unpick", { cls: "ghost sm", icon: "arrow-left" })}</div>` + (isObj(t) ? inspectField(t, s) : inspectPair(t, s)) : allProblems(t)}</aside></div>`;
  };
  function wires(temp) {
    var box = U.$("#sound"), svg = U.$("#wires"); if (!box || S.view !== "map") return;
    var b = box.getBoundingClientRect(), M = model(tab()), s = sel(M), port = (side, id) => { var p = box.querySelector(`li[data-side="${side}"][data-id="${CSS.escape(id)}"] .port`); if (!p) return null; var r = p.getBoundingClientRect(); return [r.left + r.width / 2 - b.left, r.top + r.height / 2 - b.top]; };
    var path = (a, c) => { var k = Math.max(24, (c[0] - a[0]) * 0.45); return `M${a[0]} ${a[1]}C${a[0] + k} ${a[1]} ${c[0] - k} ${c[1]} ${c[0]} ${c[1]}`; };
    var top = box.clientTop, left = box.clientLeft, p0 = port; port = (side, id) => { var q = p0(side, id); return q && [q[0] - left, q[1] - top]; };
    svg.setAttribute("width", b.width); svg.setAttribute("height", b.height);
    var d = M.wires.map((w) => { var a = port("left", w.l), c = port("right", w.r); if (!a || !c) return ""; var on = s && s.r === w.r && (s.l === w.l || w.formula); return [on, `<path class="${w.state}${on ? " on" : s ? " dim" : ""}" d="${path(a, c)}"/>${w.state === "block" ? `<g class="knot${s && !on ? " dim" : ""}" transform="translate(${(a[0] + c[0]) / 2} ${(a[1] + c[1]) / 2})"><circle r="10"/><path d="M0 -4.5V1M0 4.6V4.7"/></g>` : ""}`]; }).filter(Boolean).sort((a, c) => a[0] - c[0]).map((x) => x[1]).join("");
    svg.innerHTML = `<defs><linearGradient id="wg" gradientUnits="userSpaceOnUse" x1="${b.width * 0.34}" x2="${b.width * 0.66}" y1="0" y2="0"><stop stop-color="#f59e0b"/><stop offset=".45" stop-color="#c477a0"/><stop offset="1" stop-color="#3b4cca"/></linearGradient></defs>` + d + (temp ? `<path class="drag" d="${path(port("left", temp.id), [temp.x - b.left, temp.y - b.top])}"/>` : "");
  }
  U.after.push(() => wires());
  addEventListener("resize", () => wires());
  document.addEventListener("pointerdown", (e) => {
    var p = e.target.closest && e.target.closest("[data-drag]"); if (!p) return;
    e.preventDefault(); var id = p.dataset.drag, t = tab(), over = null, box = U.$("#sound"); box.classList.add("dragging");
    if (isObj(t)) box.querySelectorAll('li[data-side="right"]').forEach((li) => li.classList.toggle("nofit", !E.fits(t, id, li.dataset.id)));
    var move = (ev) => { var el = document.elementFromPoint(ev.clientX, ev.clientY), li = el && el.closest('li[data-side="right"]'); if (over !== li) { if (over) over.classList.remove("over"); if (li) li.classList.add("over"); over = li; } wires({ id: id, x: ev.clientX, y: ev.clientY }); };
    var up = (ev) => {
      removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up); box.classList.remove("dragging");
      if (ev.type === "pointerup" && over) { var row = isObj(t) && S.m.fields[t].find((r) => r.from === id); connect(t, id, over.dataset.id, row ? row.to : undefined); } else U.render();
    };
    addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
  });

  /* ---- actions */
  Object.assign(U.acts, {
    pick: (d) => pick(tab(), d.side === "left" ? d.id : null, d.side === "right" ? d.id : null),
    open: (d) => pick(d.obj, null, d.to),
    unpick: () => { S.sel = null; S.draft = {}; U.render(); },
    fix: (d) => { var f = fixes(d.where, S.iss[d.where][+d.i])[+d.j]; S.sel = null; U.edit(f[0], f[1]); },
    fixall: () => { var all = []; E.ORDER.concat("stages").forEach((w) => S.iss[w].forEach((i) => { var f = i.level === "block" && fixes(w, i)[0]; if (f && !all.some((x) => x.from && x.from === f[1][0].from && x.obj === f[1][0].obj)) all = all.concat(f[1]); })); S.sel = null; U.edit("Suggested fixes applied", all); },
    approve: (d) => U.change("owners.approve", U.person(D.zohoOwners[d.owner]) + "’s records go to " + U.hubUser(d.to), () => { S.m.owners[d.owner] = d.to; (S.m.approved_owners = S.m.approved_owners || {})[d.owner] = d.to; }),
    unmap: (d) => { S.sel = null; S.draft = {}; U.edit(d.to + " gets nothing", { do: "remove", obj: d.obj, to: d.to }); },
    usefx: () => { var ta = U.$("#fx"), r = rowAt(ta.dataset.obj, ta.dataset.from, ta.dataset.to), text = ta.value; S.draft = {}; U.edit("Formula for " + r.to, { do: "field", obj: ta.dataset.obj, from: r.from, to: r.to, transform: "formula", formula: text }); },
    complete: (d) => insert(+d.i),
  });
  Object.assign(U.inputs, {
    source: (el) => el.value && connect(el.dataset.obj, el.value, el.dataset.to),
    target: (el) => el.value && connect(el.dataset.obj, el.dataset.from, el.value, el.dataset.was),
    pair: (el) => el.dataset.tab === "owners" && !el.value ? U.edit("Nobody chosen", { do: "owner", owner: el.dataset.l, to: "" }) : connect(el.dataset.tab, el.dataset.l, el.value),
    conv: (el) => { var r = rowAt(el.dataset.obj, el.dataset.from, el.dataset.to); if (el.value === "formula") { S.draft = { on: true }; U.render(); U.$("#fx").focus(); } else { S.draft = {}; if (r.transform === el.value) return U.render(); U.edit("Conversion: " + U.CONV[el.value], { do: "field", obj: el.dataset.obj, from: r.from, to: r.to, transform: el.value }); } },
    value: (el) => U.edit(el.dataset.value + (el.value ? " becomes " + el.value : " has no option"), { do: "value", obj: el.dataset.obj, to: el.dataset.to, value: el.dataset.value, option: el.value }, true),
    default: (el) => U.edit(el.value ? el.dataset.to + ": " + el.value : el.dataset.to + " has no default", { do: el.dataset.kind, obj: el.dataset.obj, to: el.dataset.to, value: el.value }),
  });
  document.addEventListener("input", (e) => { if (e.target.id === "fx") { typed(e.target); complete(e.target); } });
  document.addEventListener("keydown", (e) => {
    if (e.target.id !== "fx") return;
    var k = complete.list || [], open = k.length && !U.$("#fxl").hidden;
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); var b = U.$("#usefx"); if (b.getAttribute("aria-disabled") !== "true") b.click(); return; }
    if (!open) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); complete.on = (complete.on + (e.key === "ArrowDown" ? 1 : k.length - 1)) % k.length; draw(e.target); }
    else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); insert(complete.on); }
    else if (e.key === "Escape") { e.stopPropagation(); U.$("#fxl").hidden = true; complete.list = []; e.target.setAttribute("aria-expanded", "false"); }
  });
  U.pickField = (t, f) => { S.sel = { tab: t, l: f, r: (model(t).wires.find((w) => w.l === f) || {}).r }; };
})();
