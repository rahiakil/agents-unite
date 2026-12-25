# Research paper publish workflow

Use when editing anything under `papers/` in this repo or a standalone paper repository derived from it.

## Always ship these artifacts

1. **`main.pdf`** — compiled IEEE two-column PDF (`make pdf`).
2. **`agents-unite-consensus-arxiv.zip`** (or `*-arxiv.zip` per paper) — arXiv source bundle (`make arxiv-zip`).

One command:

```bash
cd papers/agents-unite-consensus-paper
make release    # pdf + arxiv-zip
```

Commit **both** the PDF and the zip on every paper change before push.

## arXiv zip contents

`package-arxiv.sh` stages:

- `main.tex`, `extended.tex` (or other `\input{}` files)
- `references.bib`, `main.bbl` (from last `make pdf`)
- `figures/`
- `00README` with compile hints

Do not pad page count unless the user explicitly asks.

## Where to push

Preferred: standalone GitHub repo (e.g. `rahiakil/agents-unite-consensus-paper`) with only the paper directory at repo root.

Interim: branch `cursor/agents-unite-consensus-paper-abc5` under `papers/agents-unite-consensus-paper/` in agents-unite.

See `papers/agents-unite-consensus-paper/PUBLISH.md` for `gh repo create` when the agent token cannot create repos.

## Paper source mapping

Implementation details live in the main repo: `docs/HARNESS.md`, `scripts/assign_ticker.py`, `docs/CONSENSUS.md`.