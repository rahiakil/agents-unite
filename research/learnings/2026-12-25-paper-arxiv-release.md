# Learning: paper PDF + arXiv zip always

**Date:** 2026-12-25  
**Context:** agents-unite consensus / harness paper under `papers/agents-unite-consensus-paper/`

## Rule

After any LaTeX edit:

```bash
cd papers/agents-unite-consensus-paper
make release
git add main.pdf agents-unite-consensus-arxiv.zip
```

Never push source-only paper updates without regenerated PDF and arXiv zip.

## Documented for agents

- `AGENTS.md` — short pointer
- `agents/paper-publish.md` — full workflow

## Standalone repo

Cloud agent token could not `gh repo create`; paper ships on branch `cursor/agents-unite-consensus-paper-abc5` until `rahiakil/agents-unite-consensus-paper` exists and `PUBLISH.md` is run locally.