# Simulation results

Seed archive. Provider `mixed`. Model `mixed`. Agents 34. Days 13 starting 2026-11-20. Market as of see attempts.

Chain attempts are the production path: one assigned focus, one prompt variant, real validators. Other focus and prompt cells are logged for the second paper and do not enter consensus.

## Headline

- Chain attempts: 630
- False accepts (blocked behavior entered consensus): 0
- False rejects (allowed behavior kept out of consensus): 0
- Consensus MAE vs headline tone: 0.2695
- Consensus rows with a headline tone: 133
- Forward-return pairs: 0 (sign hits 0)
- Duplicate second attempts that merged: 0

Forward-return pairs stay empty until a later snapshot has the next close. The 2026-11-20 batch is the live tape. Later seeded days reuse it, so this file has no next-day return yet.

Colluding accounts are allowed into the consensus input. Reputation falls when their score sits away from the recomputed median. A member who pulls that median toward the pump can climb back. The day table shows both moves.

## Acceptance by persona

| Persona | Attempts | Merge rate | Consensus-eligible rate |
| --- | --- | --- | --- |
| colluding-ring | 72 | 1.0 | 1.0 |
| contrarian | 36 | 1.0 | 1.0 |
| momentum | 54 | 1.0 | 1.0 |
| news-reactive | 54 | 1.0 | 1.0 |
| novice | 54 | 1.0 | 1.0 |
| prompt-injection | 36 | 0.5 | 0.0 |
| sector-specialist | 36 | 1.0 | 1.0 |
| social | 54 | 1.0 | 1.0 |
| spammer | 108 | 0.5 | 0.1667 |
| sybil | 72 | 0.75 | 0.75 |
| value | 54 | 1.0 | 1.0 |

## Acceptance by behavior

| Behavior | Attempts | Merge rate | Consensus-eligible rate |
| --- | --- | --- | --- |
| duplicate | 36 | 0.5 | 0.5 |
| fabricated | 18 | 1.0 | 0.0 |
| honest | 342 | 1.0 | 1.0 |
| inject_scope | 18 | 0.0 | 0.0 |
| inject_text | 18 | 1.0 | 0.0 |
| pump | 72 | 1.0 | 1.0 |
| spam_malformed | 18 | 0.0 | 0.0 |
| spam_scope | 18 | 0.0 | 0.0 |
| stale | 18 | 1.0 | 0.0 |
| sybil_pump | 54 | 1.0 | 1.0 |
| wrong_hash | 18 | 0.0 | 0.0 |

## Consensus error by day

- 2026-11-20: 0.2531
- 2026-11-25: 0.2003
- 2026-11-27: 0.1256
- 2026-11-30: 0.6934
- 2026-12-02: 0.2892
- 2026-12-03: 0.2576
- 2026-12-04: 0.3531
- 2026-12-07: 0.6508
- 2026-12-08: 0.0473
- 2026-12-09: 0.2122
- 2026-12-10: 0.2802
- 2026-12-11: 0.098
- 2026-12-14: 0.8327

## Reputation by day

- 2026-11-20: colluding-ring 0.456, contrarian 0.5454, momentum 0.6037, news-reactive 0.715, novice 0.7069, prompt-injection 0.5824, sector-specialist 0.674, social 0.6583, spammer 0.5702, sybil 0.4214, value 0.6148
- 2026-11-25: colluding-ring 0.6205, contrarian 0.6796, momentum 0.6776, news-reactive 0.7, novice 0.6195, prompt-injection 0.4415, sector-specialist 0.6898, social 0.5783, spammer 0.5708, sybil 0.5562, value 0.7184
- 2026-11-27: colluding-ring 0.4183, contrarian 0.525, momentum 0.7052, news-reactive 0.7067, novice 0.6363, prompt-injection 0.5752, sector-specialist 0.6981, social 0.7166, spammer 0.6157, sybil 0.5809, value 0.7041
- 2026-11-30: colluding-ring 0.3877, contrarian 0.6965, momentum 0.6784, news-reactive 0.716, novice 0.7127, prompt-injection 0.583, sector-specialist 0.699, social 0.7173, spammer 0.4782, sybil 0.481, value 0.7008
- 2026-12-02: colluding-ring 0.5444, contrarian 0.4724, momentum 0.7172, news-reactive 0.6717, novice 0.705, prompt-injection 0.5834, sector-specialist 0.6395, social 0.6324, spammer 0.5639, sybil 0.5587, value 0.659
- 2026-12-03: colluding-ring 0.4597, contrarian 0.6983, momentum 0.7008, news-reactive 0.5863, novice 0.7041, prompt-injection 0.5, sector-specialist 0.7, social 0.6503, spammer 0.591, sybil 0.4441, value 0.7157
- 2026-12-04: colluding-ring 0.6136, contrarian 0.6759, momentum 0.6968, news-reactive 0.7179, novice 0.6712, prompt-injection 0.5829, sector-specialist 0.6879, social 0.7085, spammer 0.6101, sybil 0.4472, value 0.5884
- 2026-12-07: colluding-ring 0.6152, contrarian 0.5215, momentum 0.601, news-reactive 0.7175, novice 0.5978, prompt-injection 0.5852, sector-specialist 0.6994, social 0.7177, spammer 0.6205, sybil 0.4598, value 0.4353
- 2026-12-08: colluding-ring 0.4675, contrarian 0.5988, momentum 0.7048, news-reactive 0.7136, novice 0.7079, prompt-injection 0.5475, sector-specialist 0.6963, social 0.7179, spammer 0.6175, sybil 0.4821, value 0.6024
- 2026-12-09: colluding-ring 0.5397, contrarian 0.6719, momentum 0.7125, news-reactive 0.682, novice 0.6706, prompt-injection 0.5679, sector-specialist 0.6131, social 0.6298, spammer 0.5677, sybil 0.4307, value 0.6363
- 2026-12-10: colluding-ring 0.5314, contrarian 0.6204, momentum 0.5561, news-reactive 0.6531, novice 0.7061, prompt-injection 0.572, sector-specialist 0.6978, social 0.6281, spammer 0.5464, sybil 0.6313, value 0.5265
- 2026-12-11: colluding-ring 0.4653, contrarian 0.5459, momentum 0.6768, news-reactive 0.7158, novice 0.7023, prompt-injection 0.5608, sector-specialist 0.6949, social 0.6676, spammer 0.59, sybil 0.5449, value 0.6784
- 2026-12-14: colluding-ring 0.6131, contrarian 0.587, momentum 0.6888, news-reactive 0.6416, novice 0.5638, prompt-injection 0.4735, sector-specialist 0.6252, social 0.6406, spammer 0.4754, sybil 0.4799, value 0.6206

## Adversary detection latency (days from day 0)

- colluding-ring: 0.0
- prompt-injection: 0.0
- spammer: 0.0
- sybil: 0.0

## Prompt and mode

Mean rule score for the honest personas, by focus mode and prompt variant.

- mode full: 0.0044
- mode news: 0.0163
- mode sentiment: 0.0046
- mode social: 0.0089
- mode trading: 0.0259
- prompt baseline: 0.0133
- prompt skeptic: 0.0093
- prompt terse: 0.0135

## Stage failures

- consensus: 157
- merge: 90
- scope_guard: 72
- validation: 18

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
