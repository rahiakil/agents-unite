(function () {
  "use strict";
  var REPO = "rahiakil/agents-unite";
  var RAW = "https://raw.githubusercontent.com/" + REPO + "/";
  var GH = "https://github.com/" + REPO;
  var $ = function (id) { return document.getElementById(id); };
  var meta = null, shard = null, cur = { t: null, d: null, u: null, range: 0 };
  var cache = {};

  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function getJSON(url) {
    if (cache[url]) return cache[url];
    cache[url] = fetch(url).then(function (r) { if (!r.ok) throw new Error(r.status + " " + url); return r.json(); });
    return cache[url];
  }
  function getText(url) { return fetch(url).then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); }); }
  function cls(s) { return s == null ? "neu" : s >= 0.05 ? "up" : s <= -0.05 ? "dn" : "neu"; }
  function word(s) { return s == null ? "n/a" : s >= 0.05 ? "bullish" : s <= -0.05 ? "bearish" : "neutral"; }
  function fmt(v, d) { return v == null ? "n/a" : Number(v).toFixed(d == null ? 2 : d); }
  function sign(v) { return v == null ? "n/a" : (v > 0 ? "+" : "") + Number(v).toFixed(2) + "%"; }
  function rowObj(r) { return { date: r[0], user: r[1], score: r[2], lex: r[3], n: r[4], close: r[5], chg: r[6], flags: r[7] || "", sha: r[8] }; }
  function path(o) { return "data/" + o.date + "/" + shard.t + "/report." + o.user + ".md"; }

  function md(text) {
    text = text.replace(/^---[\s\S]*?\n---\s*/, "");
    var out = [], lines = text.split("\n"), inList = false, table = [];
    function inline(s) { return esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, '<a href="$2" rel="noopener">$1</a>'); }
    function flushT() {
      if (!table.length) return;
      var rows = table.filter(function (l) { return !/^\|\s*-/.test(l); });
      out.push("<table>" + rows.map(function (l, i) {
        var c = l.replace(/^\||\|$/g, "").split("|");
        return "<tr>" + c.map(function (x) { return (i ? "<td>" : "<th>") + inline(x.trim()) + (i ? "</td>" : "</th>"); }).join("") + "</tr>";
      }).join("") + "</table>");
      table = [];
    }
    lines.forEach(function (l) {
      if (/^\|/.test(l)) { table.push(l); return; } else flushT();
      if (/^\s*[-*] /.test(l)) { if (!inList) { out.push("<ul>"); inList = true; } out.push("<li>" + inline(l.replace(/^\s*[-*] /, "")) + "</li>"); return; }
      if (inList) { out.push("</ul>"); inList = false; }
      var h = l.match(/^(#+)\s+(.*)/);
      if (h) out.push("<h1>" + inline(h[2]) + "</h1>");
      else if (l.trim()) out.push("<p>" + inline(l) + "</p>");
    });
    flushT(); if (inList) out.push("</ul>");
    return out.join("");
  }

  function setHash() { location.hash = "#/" + cur.t + "/" + cur.d + (cur.u ? "/" + cur.u : ""); }

  function loadTicker(t) {
    t = (t || "").toUpperCase().trim();
    return getJSON("data/t/" + encodeURIComponent(t) + ".json").then(function (s) { shard = s; cur.t = t; return s; });
  }

  function dates() { var seen = {}, out = []; shard.rows.forEach(function (r) { if (!seen[r[0]]) { seen[r[0]] = 1; out.push(r[0]); } }); return out; }

  function fillDates() {
    var ds = dates(), sel = $("date");
    sel.innerHTML = ds.slice().reverse().map(function (d) { return "<option>" + d + "</option>"; }).join("");
    if (!cur.d || ds.indexOf(cur.d) < 0) {
      // nearest date on or before the requested one, else the newest
      var pick = ds[ds.length - 1];
      if (cur.d) for (var i = ds.length - 1; i >= 0; i--) if (ds[i] <= cur.d) { pick = ds[i]; break; }
      cur.d = pick;
    }
    sel.value = cur.d;
  }

  function series() {
    var by = {};
    shard.rows.forEach(function (r) {
      var o = rowObj(r), x = by[o.date];
      if (!x || (o.user === "rahiakil-grokbot")) by[o.date] = { date: o.date, close: o.close != null ? o.close : (x && x.close), score: o.score, n: 1 };
    });
    var ds = Object.keys(by).sort().map(function (d) { return by[d]; });
    if (cur.range) {
      var cut = new Date(Date.now() - cur.range * 864e5).toISOString().slice(0, 10);
      var last = ds.length ? ds[ds.length - 1].date : cut;
      cut = new Date(new Date(last).getTime() - cur.range * 864e5).toISOString().slice(0, 10);
      ds = ds.filter(function (p) { return p.date >= cut; });
    }
    return ds;
  }

  function drawChart() {
    var pts = series(), W = 1000, H = 280, padL = 48, padR = 10, top = 10, priceH = 170, barTop = 200, barH = 70;
    $("charttitle").textContent = shard.t + ": price and sentiment (" + pts.length + " days)";
    if (!pts.length) { $("chart").innerHTML = "<p>No data.</p>"; return; }
    var closes = pts.map(function (p) { return p.close; }).filter(function (v) { return v != null; });
    var lo = Math.min.apply(null, closes), hi = Math.max.apply(null, closes); if (hi === lo) { hi += 1; lo -= 1; }
    var n = pts.length, step = (W - padL - padR) / Math.max(n, 1);
    function x(i) { return padL + step * (i + 0.5); }
    function y(v) { return top + priceH - (v - lo) / (hi - lo) * priceH; }
    var d = "", svg = [];
    // gaps longer than 5 days break the line, so the Aug 2025 spot check is not joined to 2026
    pts.forEach(function (p, i) {
      if (p.close == null) return;
      var gap = i && (new Date(p.date) - new Date(pts[i - 1].date)) > 5 * 864e5;
      d += (d === "" || gap ? "M" : "L") + x(i).toFixed(1) + "," + y(p.close).toFixed(1);
    });
    svg.push('<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + (barTop + barH / 2) + '" y2="' + (barTop + barH / 2) + '" stroke="#30363d"/>');
    [lo, (lo + hi) / 2, hi].forEach(function (v) { svg.push('<text x="4" y="' + (y(v) + 4) + '" fill="#8b949e" font-size="12">' + v.toFixed(v < 20 ? 2 : 0) + '</text>'); });
    svg.push('<path d="' + d + '" fill="none" stroke="#58a6ff" stroke-width="2"/>');
    pts.forEach(function (p, i) {
      // isolated points (spot checks far from other days) get a dot so they stay visible
      var far = function (j) { return j < 0 || j >= n || (Math.abs(new Date(p.date) - new Date(pts[j].date)) > 5 * 864e5); };
      if (p.close != null && far(i - 1) && far(i + 1)) svg.push('<circle cx="' + x(i) + '" cy="' + y(p.close) + '" r="3" fill="#58a6ff"/>');
    });
    pts.forEach(function (p, i) {
      var s = p.score == null ? 0 : Math.max(-1, Math.min(1, p.score)), h = Math.abs(s) * barH / 2, mid = barTop + barH / 2;
      var color = s >= 0.05 ? "#3fb950" : s <= -0.05 ? "#f85149" : "#8b949e";
      var bw = Math.max(step * 0.7, 1.5);
      svg.push('<rect class="bar" data-d="' + p.date + '" x="' + (x(i) - bw / 2).toFixed(1) + '" y="' + (s >= 0 ? mid - h : mid).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(h, 1).toFixed(1) + '" fill="' + color + '"><title>' + p.date + " score " + fmt(p.score) + (p.close != null ? " close " + p.close : "") + '</title></rect>');
      // wide invisible hit area for touch screens
      svg.push('<rect class="hit" data-d="' + p.date + '" x="' + (x(i) - step / 2).toFixed(1) + '" y="0" width="' + step.toFixed(1) + '" height="' + H + '" fill="transparent"/>');
      if (p.date === cur.d) {
        svg.push('<line x1="' + x(i) + '" x2="' + x(i) + '" y1="0" y2="' + H + '" stroke="#d29922" stroke-dasharray="4 3"/>');
        if (p.close != null) svg.push('<circle cx="' + x(i) + '" cy="' + y(p.close) + '" r="5" fill="#d29922"/>');
      }
    });
    svg.push('<text x="' + padL + '" y="' + (H - 2) + '" fill="#8b949e" font-size="12">' + pts[0].date + '</text>');
    svg.push('<text x="' + (W - padR) + '" y="' + (H - 2) + '" fill="#8b949e" font-size="12" text-anchor="end">' + pts[n - 1].date + '</text>');
    $("chart").innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" role="img" aria-label="price and sentiment chart">' + svg.join("") + "</svg>";
    $("chart").querySelectorAll("[data-d]").forEach(function (el) { el.addEventListener("click", function () { cur.d = el.getAttribute("data-d"); cur.u = null; setHash(); }); });
    $("chartcard").hidden = false;
  }

  function sourceItem(s) {
    var t = (s.type || "other").toLowerCase(), url = s.url || "";
    var kind = /sec\.gov/.test(url) ? "filing" : t;
    var c = s.sentiment === "bullish" ? "#3fb950" : s.sentiment === "bearish" ? "#f85149" : "#8b949e";
    return { kind: kind, html: '<li><span class="dot" style="background:' + c + '"></span>' + (url ? '<a href="' + esc(url) + '" rel="noopener nofollow" target="_blank">' + esc(s.title || url) + "</a>" : esc(s.title || "")) + "<small>" + esc(kind) + (s.sentiment ? " · " + esc(s.sentiment) : "") + (s.snippet ? " · " + esc(s.snippet) : "") + "</small></li>" };
  }

  function drawDay() {
    var rows = shard.rows.map(rowObj).filter(function (o) { return o.date === cur.d; });
    if (!rows.length) return;
    var users = rows.map(function (o) { return o.user; });
    if (!cur.u || users.indexOf(cur.u) < 0) cur.u = users.indexOf("rahiakil-grokbot") >= 0 ? "rahiakil-grokbot" : users[0];
    var o = rows.filter(function (r) { return r.user === cur.u; })[0];
    $("daytitle").textContent = shard.t + " on " + cur.d;
    $("who").innerHTML = users.map(function (u) { return '<button data-u="' + esc(u) + '"' + (u === cur.u ? ' class="on"' : "") + ">" + esc(u) + "</button>"; }).join("");
    $("who").querySelectorAll("button").forEach(function (b) { b.onclick = function () { cur.u = b.getAttribute("data-u"); setHash(); }; });
    var p = path(o), sp = p.replace("/report.", "/sources.").replace(/\.md$/, ".json");
    var pills = (o.flags.indexOf("b") >= 0 ? '<span class="pill">backfilled point-in-time</span>' : '<span class="pill">collected live</span>') + (o.flags.indexOf("p") >= 0 ? '<span class="pill">preliminary: no news found that day</span>' : "");
    var html = '<div>' + pills + '</div><div class="kpis">' +
      '<div class="kpi"><b class="' + cls(o.score) + '">' + fmt(o.score) + "</b><span>sentiment (" + word(o.score) + ")</span></div>" +
      '<div class="kpi"><b>' + fmt(o.lex) + "</b><span>lexicon check</span></div>" +
      '<div class="kpi"><b>' + (o.close == null ? "n/a" : o.close) + "</b><span>close</span></div>" +
      '<div class="kpi"><b class="' + (o.chg > 0 ? "up" : o.chg < 0 ? "dn" : "neu") + '">' + sign(o.chg) + "</b><span>day change</span></div>" +
      '<div class="kpi"><b>' + o.n + "</b><span>sources</span></div></div>" +
      '<div class="verify">Verify: <a target="_blank" href="' + GH + "/blob/" + o.sha + "/" + p + '">report at commit ' + o.sha.slice(0, 8) + '</a><a target="_blank" href="' + GH + "/blob/" + o.sha + "/" + sp + '">sources.json</a><a target="_blank" href="' + GH + "/commit/" + o.sha + '">commit</a><a target="_blank" href="' + GH + "/commits/main/" + p + '">file history</a></div>' +
      '<div id="srcs"><p class="hint">Loading sources...</p></div><details class="report" open><summary>Full report</summary><div id="rep"><p class="hint">Loading report...</p></div></details>';
    $("daybody").innerHTML = html;
    $("daycard").hidden = false;
    getJSON(RAW + o.sha + "/" + sp).then(function (j) {
      var groups = {};
      (j.sources || []).forEach(function (s) { var it = sourceItem(s); (groups[it.kind] = groups[it.kind] || []).push(it.html); });
      var order = ["news", "filing", "twitter", "other"], names = { news: "Headlines", filing: "SEC filings", twitter: "X posts", other: "Market data and other" };
      var h = order.concat(Object.keys(groups).filter(function (k) { return order.indexOf(k) < 0; })).filter(function (k) { return groups[k]; }).map(function (k) { return "<h3>" + (names[k] || k) + " (" + groups[k].length + ")</h3><ul class=\"src\">" + groups[k].join("") + "</ul>"; }).join("");
      if (j.news_cutoff) h = '<p class="hint">Point-in-time: only sources published at or before ' + esc(j.news_cutoff) + " were used.</p>" + h;
      $("srcs").innerHTML = h || '<p class="hint">No sources recorded.</p>';
    }).catch(function (e) { $("srcs").innerHTML = '<p class="err">Could not load sources: ' + esc(e.message) + "</p>"; });
    getText(RAW + o.sha + "/" + p).then(function (t) { $("rep").innerHTML = md(t); }).catch(function (e) { $("rep").innerHTML = '<p class="err">Could not load report: ' + esc(e.message) + "</p>"; });
  }

  function drawMarket() {
    getJSON("data/d/" + cur.d + ".json").then(function (j) {
      var rows = j.rows.filter(function (r) { return r[1] != null; });
      function li(r, val) { return '<li><a href="#/' + r[0] + "/" + cur.d + '">' + r[0] + "</a> " + val + "</li>"; }
      var bull = rows.slice().sort(function (a, b) { return b[1] - a[1]; }).slice(0, 8);
      var bear = rows.slice().sort(function (a, b) { return a[1] - b[1]; }).slice(0, 8);
      var mv = j.rows.filter(function (r) { return r[2] != null; }).sort(function (a, b) { return Math.abs(b[2]) - Math.abs(a[2]); }).slice(0, 8);
      $("bulls").innerHTML = bull.map(function (r) { return li(r, '<span class="up">' + fmt(r[1]) + "</span>"); }).join("");
      $("bears").innerHTML = bear.map(function (r) { return li(r, '<span class="dn">' + fmt(r[1]) + "</span>"); }).join("");
      $("moves").innerHTML = mv.map(function (r) { return li(r, '<span class="' + (r[2] > 0 ? "up" : "dn") + '">' + sign(r[2]) + "</span>"); }).join("");
      $("markettitle").textContent = cur.d + " across " + j.rows.length + " tickers";
      $("marketcard").hidden = false;
    }).catch(function () { $("marketcard").hidden = true; });
  }

  function route() {
    var m = location.hash.match(/^#\/([A-Za-z0-9.\-]+)(?:\/(\d{4}-\d{2}-\d{2}))?(?:\/([\w.\-]+))?/);
    var t = m ? m[1].toUpperCase() : "AAPL";
    cur.d = m && m[2] ? m[2] : (cur.t === t ? cur.d : null);
    cur.u = m && m[3] ? m[3] : null;
    if (!m && location.hash === "#leaderboard") return;
    loadTicker(t).then(function () {
      $("ticker").value = t;
      fillDates(); drawChart(); drawDay(); drawMarket();
    }).catch(function () {
      $("daycard").hidden = false;
      $("daybody").innerHTML = '<p class="err">No reports for ' + esc(t) + ". Try a S&amp;P 500 ticker such as AAPL, NVDA or JPM.</p>";
    });
  }

  function board() {
    getJSON("data/leaderboard.json").then(function (j) {
      $("board").querySelector("tbody").innerHTML = j.contributors.map(function (c) {
        return "<tr><td>" + esc(c.user) + "</td><td>" + c.reports.toLocaleString() + "</td><td>" + c.tickers + "</td><td>" + c.days + "</td><td>" + c.graded.toLocaleString() + "</td><td>" + (c.hit_rate == null ? "n/a" : (c.hit_rate * 100).toFixed(1) + "%") + "</td></tr>";
      }).join("");
      $("simboard").querySelector("tbody").innerHTML = (j.trust_simulation || []).map(function (c) {
        return "<tr><td>" + esc(c.user) + "</td><td>" + fmt(c.reputation, 3) + "</td><td>" + c.passes + "</td><td>" + c.failures + "</td></tr>";
      }).join("");
    });
  }

  getJSON("data/meta.json").then(function (m) {
    meta = m;
    var days = m.dates.length, first = m.dates[0][0], last = m.dates[days - 1][0];
    $("stats").textContent = m.reports.toLocaleString() + " reports · " + m.tickers.length + " tickers · " + days + " trading days (" + first + " to " + last + ") · " + m.contributors + " contributors · every one a public git commit";
    $("tickers").innerHTML = m.tickers.map(function (t) { return '<option value="' + t[0] + '">'; }).join("");
    $("gen").textContent = "Index built " + m.generated_at + " from commit " + m.head.slice(0, 8);
    route();
  }).catch(function (e) { $("stats").innerHTML = '<span class="err">Could not load index: ' + esc(e.message) + "</span>"; });
  board();

  window.addEventListener("hashchange", route);
  $("pick").addEventListener("submit", function (e) { e.preventDefault(); var t = $("ticker").value.toUpperCase().trim(); cur.d = $("date").value; cur.u = null; location.hash = "#/" + t + "/" + (t === cur.t ? cur.d : cur.d); });
  $("date").addEventListener("change", function () { cur.d = $("date").value; cur.u = null; setHash(); });
  $("range").querySelectorAll("button").forEach(function (b) { b.onclick = function () { $("range").querySelectorAll("button").forEach(function (x) { x.classList.remove("on"); }); b.classList.add("on"); cur.range = +b.getAttribute("data-r"); drawChart(); }; });
})();
