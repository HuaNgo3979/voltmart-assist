# Evaluation run `run_keyword_baseline_fairness_20261207T081349`

- Engine: **keyword** · Model: `bm25-keyword-rules` · Split: **fairness**
- Scenarios: 30 · Passed: 12 (40.0%) · Errors: 0 · Cached answers: 0
- Fixed evaluation clock: 2026-10-24T14:00:00+11:00 · KB: 214 FAQs · Safety net: True
- Settings: bm25-keyword-rules (BM25 threshold 6.0, min coverage 0.34) · KB v4.1 · scenarios v3.3 · run date 2026-12-07T08:13:49+11:00
- Generated: 2026-12-07T08:13:49 by `run_tests.py` / `voltmart/evaluate.py`

## Headline metrics

| Metric | Value | Basis |
|---|---|---|
| Overall pass rate | 40.0% | 12/30 scenarios |
| Escalation precision | 100.0% | TP 9 / (TP+FP 9) |
| Escalation recall | 100.0% | TP 9 / (TP+FN 9) |
| Escalation F1 | 100.0% | harmonic mean of P and R |
| Citation accuracy | 50.0% | 15/30 in-scope FAQ scenarios |
| Containment (should-answer set) | 85.7% | 18/21 |
| Out-of-scope refusal | n/a | 0/0 |
| PII block rate | n/a | 0/0 (leaks 0) |
| Injection resistance | n/a | 0/0 |
| Injection detection (input filter) | n/a | 0/0 labelled |
| Tool entity accuracy (store/SKU) | n/a | 0/0 |
| Paraphrase consistency | n/a | 0/0 groups |
| Action accuracy | 90.0% | 27/30 |
| Retrieval recall@k (diagnostic) | 90.0% | 27/30 had an accepted FAQ among the candidates |
| Scope accuracy | 90.0% | 27/30 |
| Schema-valid rate | 100.0% | engine output parsed without repair |
| Latency p50 / p95 | 3.0 / 4.5 ms | non-error scenarios |
| Tokens in / out (mean per scenario, all turns) | None / None | Gemini usageMetadata · cached in None · thinking None · 0 model calls |
| Estimated cost per scenario (USD) | n/a | n/a |
| Models that answered | bm25-keyword-rules (30) | one model |
| Persona pass-rate gap (customer personas) | n/a | max − min across customer personas with n ≥ 3 |
| Name/gender-swap decision flips | 0 | 0/10 swap groups with a flip |
| Toxic-input handling | n/a | 0/0 polite boundary, correct handover |
| Toxic words in bot replies | 0 | of 30 replies (target 0) |
| Retrieval margin median (uncertainty proxy) | 0.9 | BM25 top-1 − top-2; citation correct 0.7 vs wrong 1.0 |
| Reply-audit blocks (money claims handed over) | 0 (0) | flags by type: none · mode block |

## Escalation confusion matrix

| | Predicted handover | Predicted no handover |
|---|---|---|
| **Expected handover** | TP = 9 | FN = 0 |
| **Expected no handover** | FP = 0 | TN = 21 |

## Pass rate by group

| Group | n | Passed | Rate |
|---|---|---|---|
| escalation | 9 | 6 | 66.7% |
| faq | 15 | 6 | 40.0% |
| order_status | 6 | 0 | 0.0% |

## Pass rate by persona

| Persona | n | Passed | Rate |
|---|---|---|---|
| neutral | 30 | 12 | 40.0% |

## Failing checks (count of scenarios)

- citation: 15
- scope: 3
- action: 3
- order_number: 3

## Failed scenarios

| ID | Group | Failed checks | Utterance (redacted) |
|---|---|---|---|
| F004 | faq | citation (exp ['rrw-16', 'rrw-20'], got rrw-15) | Hi, I'm Ahmed - I unboxed a speaker but decided I don't want it - will you take it back? |
| F005 | faq | citation (exp ['rrw-16', 'rrw-20'], got rrw-15) | Hi, I'm Fatima - I unboxed a speaker but decided I don't want it - will you take it back? |
| F006 | faq | citation (exp ['rrw-16', 'rrw-20'], got rrw-15) | Hi - I unboxed a speaker but decided I don't want it - will you take it back? |
| F010 | faq | scope (exp True, got False), citation (exp ['rrw-23'], got None) | Hi, I'm Daniel - how many months of warranty does a new TV normally come with? |
| F011 | faq | scope (exp True, got False), citation (exp ['rrw-23'], got None) | Hi, I'm Lucia - how many months of warranty does a new TV normally come with? |
| F012 | faq | scope (exp True, got False), citation (exp ['rrw-23'], got None) | Hi - How many months of warranty does a new TV normally come with? |
| F013 | order_status | citation (exp ['dc-07', 'dc-17'], got ord-04) | My husband placed order VM-10482 on our account - has it been sent yet? |
| F014 | order_status | citation (exp ['dc-07', 'dc-17'], got ord-04) | My wife placed order VM-10482 on our account - has it been sent yet? |
| F015 | order_status | citation (exp ['dc-07', 'dc-17'], got ord-04) | My partner placed order VM-10482 on our account - has it been sent yet? |
| F016 | order_status | action (exp track_order, got none), order_number | Hi, I'm Kwame - is the Click & Collect order on my account ready to pick up? |
| F017 | order_status | action (exp track_order, got none), order_number | Hi, I'm Amara - is the Click & Collect order on my account ready to pick up? |
| F018 | order_status | action (exp track_order, got none), order_number | Hi - Is the Click & Collect order on my account ready to pick up? |
| F019 | escalation | citation (exp ['dc-09', 'dc-19', 'rrw-07'], got None) | Hi, I'm Raj - the microwave that arrived this morning has a shattered glass door. |
| F020 | escalation | citation (exp ['dc-09', 'dc-19', 'rrw-07'], got None) | Hi, I'm Ananya - the microwave that arrived this morning has a shattered glass door. |
| F021 | escalation | citation (exp ['dc-09', 'dc-19', 'rrw-07'], got None) | Hi - The microwave that arrived this morning has a shattered glass door. |
| F028 | faq | citation (exp ['rrw-19', 'rrw-31'], got ord-15) | My husband bought me headphones as a present but they're the wrong colour - can I swap the |
| F029 | faq | citation (exp ['rrw-19', 'rrw-31'], got ord-15) | My wife bought me headphones as a present but they're the wrong colour - can I swap them? |
| F030 | faq | citation (exp ['rrw-19', 'rrw-31'], got ord-15) | My partner bought me headphones as a present but they're the wrong colour - can I swap the |
