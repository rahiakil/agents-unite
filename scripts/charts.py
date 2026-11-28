#!/usr/bin/env python3
"""Pure-SVG charts for the README and GitHub Pages (no extra deps)."""

from __future__ import annotations

import html
from pathlib import Path

PAPER = "#f3ecdf"
INK = "#1c1917"
MUTED = "#57534e"
RULE = "#1c1917"
STAMP = "#991b1b"
BULL = "#166534"
BEAR = "#991b1b"
NEUT = "#57534e"
FILL = "#1d4ed8"
ACCENT = "#b45309"

CHART_DIR = Path(__file__).resolve().parent.parent / "data" / "_index" / "charts"


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _style() -> str:
    return f"""<style>
  .bg {{ fill: {PAPER}; }}
  .ink {{ fill: {INK}; }}
  .muted {{ fill: {MUTED}; }}
  .rule {{ stroke: {RULE}; fill: none; }}
  .bar {{ fill: {FILL}; }}
  .area {{ fill: {FILL}; fill-opacity: 0.28; stroke: {FILL}; stroke-width: 1.5; }}
  .bull {{ fill: {BULL}; }}
  .bear {{ fill: {BEAR}; }}
  .neut {{ fill: {NEUT}; }}
  .stamp {{ fill: {STAMP}; }}
  .block {{ fill: {PAPER}; stroke: {RULE}; stroke-width: 1.5; }}
  .head {{ fill: #e8dfd0; stroke: {STAMP}; stroke-width: 2; }}
  text {{ font-family: "Fragment Mono", ui-monospace, monospace; }}
  @media (prefers-color-scheme: dark) {{
    .bg {{ fill: #0d1117; }}
    .ink {{ fill: #e6edf3; }}
    .muted {{ fill: #8b949e; }}
    .rule {{ stroke: #8b949e; }}
    .block {{ fill: #161b22; stroke: #8b949e; }}
    .head {{ fill: #3d1111; stroke: #f85149; }}
  }}
</style>"""


def bar_chart(
    series: list[tuple[str, float]],
    *,
    title: str,
    width: int = 760,
    height: int = 240,
    color_class: str = "bar",
) -> str:
    pad_l, pad_r, pad_t, pad_b = 44, 16, 32, 40
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    ymax = max((v for _, v in series), default=1) or 1
    n = max(len(series), 1)
    gap = 1.5
    bw = max(1.0, plot_w / n - gap)
    label_every = max(1, n // 8)

    bars: list[str] = []
    labels: list[str] = []
    for i, (label, value) in enumerate(series):
        x = pad_l + i * (bw + gap)
        h = 0 if ymax == 0 else value / ymax * plot_h
        y = pad_t + plot_h - h
        bars.append(
            f'<rect class="{color_class}" x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{h:.1f}"/>'
        )
        if i % label_every == 0 or i == n - 1:
            labels.append(
                f'<text class="muted" x="{x + bw / 2:.1f}" y="{height - 12}" '
                f'text-anchor="middle" font-size="9">{_esc(label[5:] if len(label) >= 10 else label)}</text>'
            )

    y_ticks = []
    for frac in (0.0, 0.5, 1.0):
        y = pad_t + plot_h * (1 - frac)
        val = int(round(ymax * frac))
        y_ticks.append(
            f'<line class="rule" x1="{pad_l}" x2="{width - pad_r}" y1="{y:.1f}" y2="{y:.1f}" stroke-opacity="0.25"/>'
            f'<text class="muted" x="{pad_l - 6}" y="{y:.1f}" text-anchor="end" font-size="9" dominant-baseline="middle">{val}</text>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{_esc(title)}">'
        f"{_style()}"
        f'<rect class="bg" width="{width}" height="{height}"/>'
        f'<text class="ink" x="{pad_l}" y="20" font-size="13">{_esc(title)}</text>'
        f"{''.join(y_ticks)}{''.join(bars)}{''.join(labels)}"
        f"</svg>\n"
    )


def area_chart(
    series: list[tuple[str, float]],
    *,
    title: str,
    width: int = 760,
    height: int = 240,
) -> str:
    pad_l, pad_r, pad_t, pad_b = 52, 16, 32, 40
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    ymax = max((v for _, v in series), default=1) or 1
    n = max(len(series), 1)
    pts: list[tuple[float, float]] = []
    for i, (_, value) in enumerate(series):
        x = pad_l + (0 if n == 1 else i / (n - 1) * plot_w)
        y = pad_t + plot_h - (0 if ymax == 0 else value / ymax * plot_h)
        pts.append((x, y))
    if not pts:
        pts = [(pad_l, pad_t + plot_h)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = (
        f"{pad_l:.1f},{pad_t + plot_h:.1f} " + line + f" {pts[-1][0]:.1f},{pad_t + plot_h:.1f}"
    )
    label_every = max(1, n // 8)
    labels = []
    for i, (label, _) in enumerate(series):
        if i % label_every == 0 or i == n - 1:
            x = pts[i][0]
            labels.append(
                f'<text class="muted" x="{x:.1f}" y="{height - 12}" text-anchor="middle" font-size="9">'
                f"{_esc(label[5:] if len(label) >= 10 else label)}</text>"
            )
    y_ticks = []
    for frac in (0.0, 0.5, 1.0):
        y = pad_t + plot_h * (1 - frac)
        val = int(round(ymax * frac))
        y_ticks.append(
            f'<line class="rule" x1="{pad_l}" x2="{width - pad_r}" y1="{y:.1f}" y2="{y:.1f}" stroke-opacity="0.25"/>'
            f'<text class="muted" x="{pad_l - 6}" y="{y:.1f}" text-anchor="end" font-size="9" dominant-baseline="middle">{val:,}</text>'
        )
    last = series[-1][1] if series else 0
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{_esc(title)}">'
        f"{_style()}"
        f'<rect class="bg" width="{width}" height="{height}"/>'
        f'<text class="ink" x="{pad_l}" y="20" font-size="13">{_esc(title)}</text>'
        f'<text class="stamp" x="{width - pad_r}" y="20" text-anchor="end" font-size="12">{int(last):,}</text>'
        f"{''.join(y_ticks)}"
        f'<polygon class="area" points="{area}"/>'
        f"{''.join(labels)}"
        f"</svg>\n"
    )


def hbar_chart(
    items: list[tuple[str, float, str]],
    *,
    title: str,
    width: int = 760,
    row_h: int = 36,
) -> str:
    pad_l, pad_r, pad_t, pad_b = 16, 16, 36, 16
    height = pad_t + pad_b + max(len(items), 1) * row_h
    xmax = max((v for _, v, _ in items), default=1) or 1
    rows = []
    bar_x = 160
    bar_w = width - bar_x - pad_r - 70
    for i, (label, value, cls) in enumerate(items):
        y = pad_t + i * row_h
        w = 0 if xmax == 0 else value / xmax * bar_w
        pct = 0 if sum(v for _, v, _ in items) == 0 else 100 * value / sum(v for _, v, _ in items)
        rows.append(
            f'<text class="ink" x="{pad_l}" y="{y + 18}" font-size="12">{_esc(label)}</text>'
            f'<rect class="{cls}" x="{bar_x}" y="{y + 6}" width="{w:.1f}" height="16"/>'
            f'<text class="muted" x="{bar_x + w + 8:.1f}" y="{y + 18}" font-size="11">'
            f"{int(value):,} ({pct:.0f}%)</text>"
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{_esc(title)}">'
        f"{_style()}"
        f'<rect class="bg" width="{width}" height="{height}"/>'
        f'<text class="ink" x="{pad_l}" y="22" font-size="13">{_esc(title)}</text>'
        f"{''.join(rows)}"
        f"</svg>\n"
    )


def chain_chart(
    commits: list[dict],
    *,
    title: str = "Hash-linked Git chain (newest at right)",
    width: int = 760,
) -> str:
    if not commits:
        commits = [{"short": "—", "subject": "no git history", "head": True}]
    n = len(commits)
    pad = 16
    box_w = min(110, (width - pad * 2 - 20 * (n - 1)) / n)
    box_h = 72
    height = 130
    y = 44
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{_esc(title)}">',
        _style(),
        f'<rect class="bg" width="{width}" height="{height}"/>',
        f'<text class="ink" x="{pad}" y="22" font-size="13">{_esc(title)}</text>',
    ]
    xs = []
    span = width - pad * 2 - box_w
    for i in range(n):
        x = pad if n == 1 else pad + i * span / (n - 1)
        xs.append(x)
    for i in range(n - 1):
        x1 = xs[i] + box_w
        x2 = xs[i + 1]
        mid = y + box_h / 2
        parts.append(
            f'<line class="rule" x1="{x1:.1f}" y1="{mid:.1f}" x2="{x2:.1f}" y2="{mid:.1f}" stroke-width="1.5"/>'
        )
    for i, commit in enumerate(commits):
        x = xs[i]
        cls = "head" if commit.get("head") else "block"
        label = "HEAD" if commit.get("head") else "block"
        subj = (commit.get("subject") or "")[:18]
        parts.append(
            f'<rect class="{cls}" x="{x:.1f}" y="{y}" width="{box_w:.1f}" height="{box_h}" rx="3"/>'
            f'<text class="stamp" x="{x + box_w / 2:.1f}" y="{y + 16}" text-anchor="middle" font-size="8">{label}</text>'
            f'<text class="ink" x="{x + box_w / 2:.1f}" y="{y + 34}" text-anchor="middle" font-size="11">{_esc(commit.get("short", ""))}</text>'
            f'<text class="muted" x="{x + box_w / 2:.1f}" y="{y + 52}" text-anchor="middle" font-size="8">{_esc(subj)}</text>'
        )
    parts.append("</svg>\n")
    return "".join(parts)


def write_charts(corpus: dict, dest: Path = CHART_DIR) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    daily = [(d, float(n)) for d, n in corpus.get("daily_reports", [])]
    cumulative = []
    running = 0
    for day, n in daily:
        running += int(n)
        cumulative.append((day, float(running)))
    mood = corpus.get("mood", {})
    methods = corpus.get("score_source", {})
    commits = corpus.get("chain", {}).get("recent", [])
    files = {
        "daily-volume.svg": bar_chart(daily, title="Reports collected per session day"),
        "cumulative.svg": area_chart(cumulative, title="Corpus size (cumulative reports)"),
        "sentiment-mix.svg": hbar_chart(
            [
                ("bullish ≥ +0.25", float(mood.get("bullish", 0)), "bull"),
                ("neutral", float(mood.get("neutral", 0)), "neut"),
                ("bearish ≤ −0.25", float(mood.get("bearish", 0)), "bear"),
            ],
            title="Sentiment mix in the ledger",
        ),
        "method-mix.svg": hbar_chart(
            [
                ("lexicon nightly", float(methods.get("lexicon", 0)), "bar"),
                ("llm-review", float(methods.get("llm-review", 0)), "stamp"),
                ("agent-review", float(methods.get("agent-review", 0)), "neut"),
                ("unspecified", float(methods.get("unspecified", 0)), "neut"),
            ],
            title="How the corpus was collected",
        ),
        "git-chain.svg": chain_chart(commits[-7:]),
    }
    written = []
    for name, svg in files.items():
        path = dest / name
        path.write_text(svg, encoding="utf-8")
        written.append(path)
    return written
