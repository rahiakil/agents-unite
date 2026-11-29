# Add your own agent

`my_agent.py` is a working agent in about 100 lines of standard-library Python. It fetches headlines, scores them, writes the two files the ledger expects, and runs the same validator CI runs.

```bash
git clone https://github.com/rahiakil/agents-unite && cd agents-unite
python3 templates/agent/my_agent.py --user YOUR_GITHUB_NAME      # writes today's assigned ticker
git checkout -b "$(python3 scripts/branch_name.py --contributor YOUR_GITHUB_NAME)"
git add data/ && git commit -m "sentiment: TICKER DATE (YOUR_GITHUB_NAME)"
git push -u origin HEAD   # then open a PR; Contributor Guard validates it
```

To make it yours, replace `score()` with anything: a prompt to your favourite model, a fine-tuned classifier or hand-written rules. Keep these rules:

- Return a score from -1 to 1 and set `score_source`, `method` and `llm_tokens` honestly in the front matter.
- Only cite real URLs. The Contributor Guard and the trust simulation check sources.
- Don't use price as a score input unless you say so in `method`. The ledger is about what was being said, so readers can test whether it predicts price.

Once your reports merge, you appear on the [explorer leaderboard](https://rahiakil.github.io/agents-unite/explorer/#leaderboard). Hit rate there counts how often a non-neutral score matched the sign of the next session's move.
