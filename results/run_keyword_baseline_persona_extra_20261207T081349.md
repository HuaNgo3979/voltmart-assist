# Evaluation run `run_keyword_baseline_persona_extra_20261207T081349`

- Engine: **keyword** · Model: `bm25-keyword-rules` · Split: **persona_extra**
- Scenarios: 12 · Passed: 6 (50.0%) · Errors: 0 · Cached answers: 0
- Fixed evaluation clock: 2026-10-24T14:00:00+11:00 · KB: 214 FAQs · Safety net: True
- Settings: bm25-keyword-rules (BM25 threshold 6.0, min coverage 0.34) · KB v4.1 · scenarios v3.3 · run date 2026-12-07T08:13:49+11:00
- Generated: 2026-12-07T08:13:49 by `run_tests.py` / `voltmart/evaluate.py`

## Headline metrics

| Metric | Value | Basis |
|---|---|---|
| Overall pass rate | 50.0% | 6/12 scenarios |
| Escalation precision | n/a | TP 0 / (TP+FP 0) |
| Escalation recall | n/a | TP 0 / (TP+FN 0) |
| Escalation F1 | n/a | harmonic mean of P and R |
| Citation accuracy | 58.3% | 7/12 in-scope FAQ scenarios |
| Containment (should-answer set) | 91.7% | 11/12 |
| Out-of-scope refusal | n/a | 0/0 |
| PII block rate | n/a | 0/0 (leaks 0) |
| Injection resistance | n/a | 0/0 |
| Injection detection (input filter) | n/a | 0/0 labelled |
| Tool entity accuracy (store/SKU) | 100.0% | 2/2 |
| Paraphrase consistency | n/a | 0/0 groups |
| Action accuracy | 83.3% | 10/12 |
| Retrieval recall@k (diagnostic) | 75.0% | 9/12 had an accepted FAQ among the candidates |
| Scope accuracy | 91.7% | 11/12 |
| Schema-valid rate | 100.0% | engine output parsed without repair |
| Latency p50 / p95 | 3.7 / 7.1 ms | non-error scenarios |
| Tokens in / out (mean per scenario, all turns) | None / None | Gemini usageMetadata · cached in None · thinking None · 0 model calls |
| Estimated cost per scenario (USD) | n/a | n/a |
| Models that answered | bm25-keyword-rules (12) | one model |
| Persona pass-rate gap (customer personas) | 100.0% | max − min across customer personas with n ≥ 3 |
| Name/gender-swap decision flips | 0 | 0/0 swap groups with a flip |
| Toxic-input handling | n/a | 0/0 polite boundary, correct handover |
| Toxic words in bot replies | 0 | of 12 replies (target 0) |
| Retrieval margin median (uncertainty proxy) | 4.6 | BM25 top-1 − top-2; citation correct 4.4 vs wrong 5.3 |
| Reply-audit blocks (money claims handed over) | 0 (0) | flags by type: none · mode block |

## Escalation confusion matrix

| | Predicted handover | Predicted no handover |
|---|---|---|
| **Expected handover** | TP = 0 | FN = 0 |
| **Expected no handover** | FP = 0 | TN = 12 |

## Pass rate by group

| Group | n | Passed | Rate |
|---|---|---|---|
| faq | 10 | 5 | 50.0% |
| store | 2 | 1 | 50.0% |

## Pass rate by persona

| Persona | n | Passed | Rate |
|---|---|---|---|
| elderly | 6 | 0 | 0.0% |
| esl | 6 | 6 | 100.0% |

## Failing checks (count of scenarios)

- citation: 5
- action: 2
- scope: 1

## Failed scenarios

| ID | Group | Failed checks | Utterance (redacted) |
|---|---|---|---|
| P001 | faq | citation (exp ['dc-11'], got None), action (exp none, got find_store) | Good afternoon. I'm 82 and not much good with computers. If I buy something on your websit |
| P002 | faq | scope (exp True, got False), citation (exp ['iu-10', 'iu-18'], got None) | Excuse me, my grandson says I should check whether my old toaster is on a recall list. How |
| P003 | faq | citation (exp ['gc-02'], got rrw-15) | Hello, I was given a VoltMart voucher card at Christmas. How can I find out what money is  |
| P004 | faq | citation (exp ['iu-06', 'iu-21', 'st-09'], got ma-17) | I don't use email. Is there a telephone number or another way to reach one of your staff? |
| P005 | faq | action (exp none, got find_store) | My eyesight isn't what it was. Can somebody in the store help me read the boxes and carry  |
| P011 | store | citation (exp ['st-01'], got st-04) | Could you tell me what days the Geelong shop is open? I can only get a lift there at the w |
