// Ask page: deterministic keyword parser (same table as analysis/request.py) that
// fills the form and builds a prefilled GitHub issue URL. No backend, no token.
(function () {
  const REPO = "rahiakil/agents-unite";
  const MAX_T = 10, MAX_S = 260;
  const KEYWORDS = [
    ["backtrace", /\b(backtrace|back[- ]trace|known (on|about|by)|knew|what was known|as of|what did .* know|point[- ]in[- ]time|on that day|what happened (next|after))\b/i],
    ["event_study", /\b(event study|earnings|10-?q|10-?k|8-?k|filing|filings|around (the )?(report|results))\b/i],
    ["sector", /\b(sector|sectors|industry|industries)\b/i],
    ["sentiment_returns", /\b(predict|predictive|correlat\w*|sentiment (vs|versus|and) (returns?|price)|next[- ]day|hit rate|returns?)\b/i],
    ["differential", /\b(vs|versus|compare|comparison|differential|difference|change|before and after|period)\b/i],
  ];
  const STOP = new Set("A I AND OR VS THE OF ON IN FOR TO AT BY SEC EPS PE ETF US USA AI CEO Q TTM API CSV PNG ET PT NYSE IPO GDP FED VIX LAST DAYS WHAT HOW WAS IS NEXT DAY".split(" "));
  const $ = (id) => document.getElementById(id);
  let known = new Map(), last = "", first = "";

  fetch("../api/v1/tickers.json").then((r) => r.json()).then((j) => {
    const dl = $("tickerlist");
    for (const row of j.rows) {
      known.set(row[0], row);
      const o = document.createElement("option");
      o.value = row[0]; o.label = row[1] + (row[2] ? " · " + row[2] : "");
      dl.appendChild(o);
      if (!last || row[6] > last) last = row[6];
      if (!first || row[5] < first) first = row[5];
    }
    $("tickerinfo").textContent = known.size + " tickers, " + first + " to " + last + ".";
    update();
  }).catch(() => { $("tickerinfo").textContent = "Ticker list unavailable; any symbol will be sent as typed."; });

  function tickersIn(text) {
    const out = [];
    for (const m of text.toUpperCase().matchAll(/\b[A-Z]{1,5}(?:\.[A-Z])?\b/g)) {
      const t = m[0];
      if (STOP.has(t) || out.includes(t)) continue;
      if (known.size && !known.has(t)) continue;
      out.push(t);
    }
    return out;
  }

  function parseQuestion() {
    const q = $("q").value;
    if (!q.trim()) return;
    // Tickers: only words written in capitals in the question count.
    const caps = [];
    for (const m of q.matchAll(/\b[A-Z]{1,5}(?:\.[A-Z])?\b/g)) if (!STOP.has(m[0]) && !caps.includes(m[0]) && (!known.size || known.has(m[0]))) caps.push(m[0]);
    if (caps.length) $("tickers").value = caps.slice(0, MAX_T).join(", ");
    for (const [name, rx] of KEYWORDS) if (rx.test(q)) { $("type").value = name; break; }
    const dates = [...q.matchAll(/\b(\d{4}-\d{2}-\d{2})\b/g)].map((m) => m[1]);
    if ($("type").value === "backtrace" && dates.length) $("asof").value = dates[0];
    else if (dates.length >= 2) { const s = dates.slice(0, 2).sort(); $("start").value = s[0]; $("end").value = s[1]; }
    const n = q.toLowerCase().match(/\b(?:last|past)\s+(\d{1,3})\s*(sessions?|days?|trading days?)\b/);
    if (n) { $("sessions").value = Math.max(5, Math.min(MAX_S, +n[1])); $("start").value = ""; }
  }

  function update() {
    const type = $("type").value;
    const tk = tickersIn($("tickers").value).slice(0, MAX_T);
    const unknown = $("tickers").value.toUpperCase().split(/[\s,]+/).filter((t) => t && known.size && !known.has(t));
    const q = $("q").value.trim();
    const p = new URLSearchParams();
    p.set("template", "analysis_request.yml");
    const what = { differential: "Differential", sentiment_returns: "Sentiment vs returns", event_study: "Event study",
      sector: "Sector comparison", backtrace: "Backtrace" }[type];
    let title = "Analysis: " + what + (tk.length ? " " + tk.join(", ") : "");
    if (type === "backtrace" && $("asof").value) title += " as of " + $("asof").value;
    p.set("title", title.slice(0, 120));
    p.set("tickers", tk.join(", "));
    if ($("start").value) p.set("start", $("start").value);
    if ($("end").value) p.set("end", $("end").value);
    if (!$("start").value && $("sessions").value) p.set("sessions", String(Math.max(5, Math.min(MAX_S, +$("sessions").value || 60))));
    if (type === "backtrace" && $("asof").value) p.set("as_of", $("asof").value);
    if (type === "differential" && $("baseline").value.trim()) p.set("baseline", $("baseline").value.trim());
    p.set("question", (q ? q + "\n\n" : "") + "[type: " + type + "]");
    const url = "https://github.com/" + REPO + "/issues/new?" + p.toString();
    const go = $("go");
    let ok = true, msg = what + (tk.length ? " for " + tk.join(", ") : "");
    if (type !== "sector" && !tk.length) { ok = false; msg = "Add at least one ticker from the ledger."; }
    if (type === "backtrace" && !$("asof").value) { ok = false; msg = "Pick the 'As of' date for a backtrace."; }
    if (ok) msg += $("start").value ? ", " + $("start").value + " to " + ($("end").value || "latest") :
      (type === "backtrace" ? ", as of " + $("asof").value : ", last " + ($("sessions").value || 60) + " sessions");
    if (unknown.length) msg += "\nNot in the ledger: " + unknown.join(", ");
    $("preview").textContent = msg;
    $("preview").className = "preview" + (ok ? "" : " warn");
    go.href = ok ? url : "#";
    go.classList.toggle("disabled", !ok);
  }

  $("q").addEventListener("input", () => { parseQuestion(); update(); });
  for (const id of ["tickers", "type", "start", "end", "sessions", "asof", "baseline"]) $(id).addEventListener("input", update);
  $("type").addEventListener("change", update);
  for (const b of document.querySelectorAll(".examples button")) b.addEventListener("click", () => { $("q").value = b.dataset.q; parseQuestion(); update(); });
  const qs = new URLSearchParams(location.search);
  if (qs.get("q")) { $("q").value = qs.get("q"); }
  if (qs.get("tickers")) { $("tickers").value = qs.get("tickers"); }
  parseQuestion(); update();
})();
