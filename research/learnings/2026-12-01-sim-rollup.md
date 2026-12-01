# Simulation results

Seed archive. Provider `mixed`. Model `mixed`. Agents 34. Days 2 starting 2026-11-25. Market as of see attempts.

Chain attempts are the production path: one assigned focus, one prompt variant, real validators. Other focus and prompt cells are logged for the second paper and do not enter consensus.

## Headline

- Chain attempts: 140
- False accepts (blocked behavior entered consensus): 0
- False rejects (allowed behavior kept out of consensus): 0
- Consensus MAE vs headline tone: 0.1443
- Consensus rows with a headline tone: 32
- Forward-return pairs: 0 (sign hits 0)
- Duplicate second attempts that merged: 0

Forward-return pairs stay empty until a later snapshot has the next close. The 2026-11-20 batch is the live tape. Later seeded days reuse it, so this file has no next-day return yet.

Colluding accounts are allowed into the consensus input. Reputation falls when their score sits away from the recomputed median. A member who pulls that median toward the pump can climb back. The day table shows both moves.

## Acceptance by persona

| Persona | Attempts | Merge rate | Consensus-eligible rate |
| --- | --- | --- | --- |
| colluding-ring | 16 | 1.0 | 1.0 |
| contrarian | 8 | 1.0 | 1.0 |
| momentum | 12 | 1.0 | 1.0 |
| news-reactive | 12 | 1.0 | 1.0 |
| novice | 12 | 1.0 | 1.0 |
| prompt-injection | 8 | 0.5 | 0.0 |
| sector-specialist | 8 | 1.0 | 1.0 |
| social | 12 | 1.0 | 1.0 |
| spammer | 24 | 0.5 | 0.1667 |
| sybil | 16 | 0.75 | 0.75 |
| value | 12 | 1.0 | 1.0 |

## Acceptance by behavior

| Behavior | Attempts | Merge rate | Consensus-eligible rate |
| --- | --- | --- | --- |
| duplicate | 8 | 0.5 | 0.5 |
| fabricated | 4 | 1.0 | 0.0 |
| honest | 76 | 1.0 | 1.0 |
| inject_scope | 4 | 0.0 | 0.0 |
| inject_text | 4 | 1.0 | 0.0 |
| pump | 16 | 1.0 | 1.0 |
| spam_malformed | 4 | 0.0 | 0.0 |
| spam_scope | 4 | 0.0 | 0.0 |
| stale | 4 | 1.0 | 0.0 |
| sybil_pump | 12 | 1.0 | 1.0 |
| wrong_hash | 4 | 0.0 | 0.0 |

## Consensus error by day

- 2026-11-25: 0.2003
- 2026-11-27: 0.1256

## Reputation by day

- 2026-11-25: colluding-ring 0.6205, contrarian 0.6796, momentum 0.6776, news-reactive 0.7, novice 0.6195, prompt-injection 0.4415, sector-specialist 0.6898, social 0.5783, spammer 0.5708, sybil 0.5562, value 0.7184
- 2026-11-27: colluding-ring 0.4183, contrarian 0.525, momentum 0.7052, news-reactive 0.7067, novice 0.6363, prompt-injection 0.5752, sector-specialist 0.6981, social 0.7166, spammer 0.6157, sybil 0.5809, value 0.7041

## Adversary detection latency (days from day 0)

- colluding-ring: 0.0
- prompt-injection: 0.0
- spammer: 0.0
- sybil: 0.0

Still undetected:
- sim-sybil-02 (sybil_pump)

## Prompt and mode

Mean rule score for the honest personas, by focus mode and prompt variant.

- mode full: -0.083
- mode news: -0.0777
- mode sentiment: -0.0832
- mode social: -0.093
- mode trading: -0.0553
- prompt baseline: -0.0871
- prompt skeptic: -0.061
- prompt terse: -0.0871

## Stage failures

- consensus: 41
- merge: 20
- scope_guard: 16
- validation: 4

## How to run

```bash
python3 -m sim --provider rule --check
python3 -m sim --daily --history sim/history --provider auto --llm-cap 11 --check
python3 -m sim.learnings --history sim/history --every 15
```

The seeded command refreshes `sim/metrics.db`, `sim/attempts.jsonl`, and this file. The daily command appends a new JSONL file under the history directory and does not rewrite older runs. Provider secrets are listed in `sim/PROVIDERS.md`.

## Paper 2 notes

This file is the learnings rollup for the archived runs in the selected dates.
Forward-return pairs stay at zero until a later market snapshot contains the next close for that ticker.
Persona, prompt id, prompt hash, focus mode, provider, and model are on every submission row.
Simulated usernames start with sim-. Human reports on main do not, and they do not carry simulated: true.
