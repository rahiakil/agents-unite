# Publish as standalone repository

This folder is self-contained (LaTeX + `main.pdf`). To move off `agents-unite`:

```bash
cd papers/agents-unite-consensus-paper
git init -b main
make release
git add -A && git commit -m "Initial commit: agents-unite consensus paper (pdf + arxiv zip)"
gh repo create rahiakil/agents-unite-consensus-paper \
  --public --source=. --remote=origin --push \
  --description "IEEE paper: harness combinator, coverage optimizer, consensus ledger"
```

Then remove `papers/` from `agents-unite` if you no longer want the paper in that repo.