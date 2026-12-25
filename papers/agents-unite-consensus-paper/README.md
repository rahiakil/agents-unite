# Agents Unite — Consensus, Harness & Optimizer Paper

IEEE two-column LaTeX paper (11 pages) covering harness combinator, coverage optimizer, and Git-native consensus.

Companion implementation: [rahiakil/agents-unite](https://github.com/rahiakil/agents-unite)

## Release artifacts (commit both)

| File | Purpose |
|------|---------|
| `main.pdf` | Compiled paper |
| `agents-unite-consensus-arxiv.zip` | arXiv submission sources |

```bash
make release    # same as: make pdf && make arxiv-zip
```

## Build only

```bash
make pdf
make arxiv-zip
```

Requires TeX Live with `IEEEtran`, `algorithm`, TikZ.

## Layout

| File | Contents |
|------|----------|
| `main.tex` | Core paper |
| `extended.tex` | Harness topology, tables, discussion |
| `package-arxiv.sh` | arXiv zip staging |
| `references.bib` | Bibliography |

Agent workflow: [`agents/paper-publish.md`](../../agents/paper-publish.md) in the main repo.