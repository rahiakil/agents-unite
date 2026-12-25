# Agents Unite — Consensus, Harness & Optimizer Paper

IEEE two-column LaTeX paper (11 PDF pages; dense two-column layout) covering:

- Pluggable **agent harness combinator** (OpenAI, CrewAI, Swarm, Cursor, …)
- **Coverage optimizer** (`assign_ticker.py`, weighted pick, substantive counts)
- Role lottery, consensus (MAD + weighted median), Git-native ledger

Companion implementation: [rahiakil/agents-unite](https://github.com/rahiakil/agents-unite)

## Build

```bash
make pdf    # → main.pdf
make clean && make pdf
```

Requires TeX Live with `IEEEtran`, `algorithm`, and TikZ.

## Layout

| File | Contents |
|------|----------|
| `main.tex` | Core paper body |
| `extended.tex` | Harness topology, pipeline tables, discussion |
| `references.bib` | Bibliography |
| `main.pdf` | Compiled output (committed) |