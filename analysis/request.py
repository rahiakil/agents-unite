"""Parse an 'Analysis request' issue into safe, bounded parameters.

The issue text is data only: it is matched against fixed field names, a ticker
pattern, ISO dates and a keyword table. Nothing from the issue is executed,
evaluated or passed to a shell. The same keyword table drives the Ask page
(website/ask/ask.js), so the page and the bot read a question the same way.
"""
from __future__ import annotations

import re
from datetime import date

MAX_TICKERS = 10
MAX_SESSIONS = 260
DEFAULT_SESSIONS = 60
TYPES = {
    "differential": "Differential: compare two periods (and the tickers against each other)",
    "sentiment_returns": "Sentiment vs returns",
    "event_study": "Event study around filings and earnings",
    "sector": "Sector comparison",
    "backtrace": "Backtrace: what was known on a date",
}
# Keyword table, checked in order. Keep in sync with website/ask/ask.js.
KEYWORDS = [
    ("backtrace", r"\b(backtrace|back[- ]trace|known (on|about|by)|knew|what was known|as of|what did .* know|point[- ]in[- ]time|on that day|what happened (next|after))\b"),
    ("event_study", r"\b(event study|earnings|10-?q|10-?k|8-?k|filing|filings|around (the )?(report|results))\b"),
    ("sector", r"\b(sector|sectors|industry|industries)\b"),
    ("sentiment_returns", r"\b(predict|predictive|correlat\w*|sentiment (vs|versus|and) (returns?|price)|next[- ]day|hit rate|returns?)\b"),
    ("differential", r"\b(vs|versus|compare|comparison|differential|difference|change|before and after|period)\b"),
]
TICKER_RE = re.compile(r"\b[A-Z]{1,5}(?:\.[A-Z])?\b")
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
STOP = {"A", "I", "AND", "OR", "VS", "THE", "OF", "ON", "IN", "FOR", "TO", "AT", "BY", "SEC", "EPS", "PE", "ETF", "US",
        "USA", "AI", "CEO", "Q", "TTM", "API", "CSV", "PNG", "ET", "PT", "NYSE", "IPO", "GDP", "FED", "VIX", "LAST", "DAYS",
        "WHAT", "HOW", "WAS", "IS", "NEXT", "DAY"}
SECTORS = ["Communication Services", "Consumer Discretionary", "Consumer Staples", "Energy", "Financials",
           "Health Care", "Industrials", "Information Technology", "Materials", "Real Estate", "Utilities"]


def form_fields(body: str) -> dict:
    """GitHub issue forms render as '### Label' followed by the answer."""
    out, cur, buf = {}, None, []
    for line in (body or "").splitlines():
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur, buf = m.group(1).strip().lower(), []
        elif cur:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return {k: ("" if v in ("_No response_", "None") else v) for k, v in out.items()}


def pick(fields: dict, *names: str) -> str:
    for k, v in fields.items():
        if any(n in k for n in names):
            return v
    return ""


def guess_type(text: str) -> str | None:
    t = text.lower()
    for name, rx in KEYWORDS:
        if re.search(rx, t):
            return name
    return None


def parse(title: str, body: str, known: set[str], first: str, last: str) -> tuple[dict | None, list[str]]:
    """Returns (params, problems). params is None when the request cannot run."""
    f = form_fields(body)
    question = pick(f, "question", "describe")
    free = " ".join([title or "", question, body if not f else ""])
    probs: list[str] = []

    raw_t = pick(f, "ticker") or ""
    cands = TICKER_RE.findall(raw_t.upper()) if raw_t else []
    if not cands:
        cands = [c for c in TICKER_RE.findall(free) if c not in STOP]
    tickers, unknown = [], []
    for c in cands:
        c = c.replace("-", ".")
        if c in known and c not in tickers:
            tickers.append(c)
        elif c not in known and c not in STOP and c not in unknown:
            unknown.append(c)
    if unknown and raw_t:
        probs.append("Not in the ledger (ignored): " + ", ".join(unknown[:10]))
    if len(tickers) > MAX_TICKERS:
        probs.append(f"Only the first {MAX_TICKERS} tickers are used.")
        tickers = tickers[:MAX_TICKERS]

    a_raw = pick(f, "analysis").lower()
    atype = next((k for k, v in TYPES.items() if a_raw and (a_raw.startswith(v.lower()[:12]) or k in a_raw)), None)
    if not atype:
        m = re.search(r"\btype:\s*(" + "|".join(TYPES) + r")\b", question or free)
        atype = m.group(1) if m else None
    if not atype and DATE_RE.search(pick(f, "as of", "backtrace date", "known on")):
        atype = "backtrace"
    if not atype:
        atype = guess_type(question or free) or ("differential" if len(tickers) > 1 else "sentiment_returns")

    sector = ""
    s_raw = (pick(f, "sector") + " " + free).lower()
    for s in SECTORS:
        if s.lower() in s_raw:
            sector = s
            break

    def d_of(*names):
        v = pick(f, *names)
        m = DATE_RE.search(v or "")
        if not m:
            return None
        try:
            return date.fromisoformat(m.group(1)).isoformat()
        except ValueError:
            probs.append(f"Bad date: {m.group(1)}")
            return None

    start, end = d_of("start"), d_of("end")
    as_of = d_of("as of", "backtrace date", "known on")
    b_start = b_end = None
    bl = DATE_RE.findall(pick(f, "baseline"))
    if len(bl) >= 2:
        b_start, b_end = sorted(bl[:2])
    free_dates = DATE_RE.findall(question or free)
    if atype == "backtrace" and not as_of and free_dates:
        as_of = free_dates[0]
    if not start and not end and len(free_dates) >= 2 and atype != "backtrace":
        start, end = sorted(free_dates[:2])
    n = None
    m = re.search(r"\b(?:last|past)\s+(\d{1,3})\s*(sessions?|days?|trading days?)\b", (question or free).lower())
    if m:
        n = int(m.group(1))
    sn = pick(f, "sessions")
    if sn.strip().isdigit():
        n = int(sn.strip())
    if n is not None:
        if n > MAX_SESSIONS:
            probs.append(f"Capped at {MAX_SESSIONS} sessions.")
        n = max(5, min(MAX_SESSIONS, n))
    end = min(end or last, last)
    if start and start > end:
        start, end = end, start
    if start and start < first:
        probs.append(f"The ledger starts on {first}; the range starts there.")
        start = first
    if atype == "backtrace":
        as_of = as_of or end
        if not (first <= as_of <= last):
            return None, probs + [f"The backtrace date must be between {first} and {last}."]

    if atype != "sector" and not tickers:
        return None, probs + ["No ticker from the ledger was found. Put one or more symbols (for example AAPL, MSFT) "
                              "in the Tickers field."]
    if atype == "sector" and not tickers and not sector:
        sector = ""  # all sectors
    params = {"type": atype, "tickers": tickers, "sector": sector, "start": start, "end": end,
              "sessions": n if not start else None, "as_of": as_of, "baseline_start": b_start, "baseline_end": b_end,
              "question": (question or "")[:500]}
    if not start and not n:
        params["sessions"] = DEFAULT_SESSIONS
    return params, probs
