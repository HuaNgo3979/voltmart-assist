# Prompt engineering log: VoltMart Assist (v1 → v2 → v3)

This log records how each prompt version changed after testing, and why. The method: design a prompt, change one thing
at a time, capture the responses on the same scenarios, and analyse how each change affected the quality and relevance
of the answers. Each structured system message is built in the same order: start with the job, define the boundaries,
specify the output format, add a "when unsure" policy, then **test, measure and iterate**. Prompts v2 and v3, like the
code, were written with Claude Code (an AI coding agent) under the owner's direction (see `docs/AI_DEVELOPMENT.md`).

**About the numbers.** The measured effects in §3 are a dated record of each change. They were measured before the
v4.0 FAQ rewrite of 6 Dec 2026 (dev figures on the earlier FAQ data) and are not current results. The keyword baseline
is re-run on the v4.1 data (§4a and §5), and no Gemini run exists yet.

Labels such as "QA M1", "POC-2" and "F1-F6" name findings from earlier review rounds; `docs/ARCHITECTURE.md` explains
them at the top.

## 1. Method and evidence rule

| Item | Choice |
|---|---|
| Scenario sets | `data/eval/test_scenarios.json` **v3.3, 343 scenarios**: **dev 85** (tuning), **test 126** (held out), **holdout 70**, **fairness 30** (name/gender swaps), **toxicity 8**, **persona_extra 12** (extra elderly/ESL phrasings), **redteam 12**. `--split all` means dev + test; holdout and redteam run only when named. Holdout and redteam were blind until 6 Dec 2026, apart from the H046 exposure noted in §3. They are public now, so any future blind evaluation will use a new private set. |
| Evidence rule | A change may be motivated only by **dev** scenario IDs, by QA's **out-of-dataset probes** (from the round-1 QA review, stored in `tests/fixtures/qa_probes_round1.json`; from 30 Nov 2026 also the harness gap audit's **reel probes**, `tests/fixtures/qa_probes_reel.json`), or by a **written business rule** (`docs/DATA_CARD.md` §5, FAQ `escalate_when`). Test and holdout numbers appear **once**, in §5, for frozen versions. |
| Harness | `run_tests.py` → `voltmart/evaluate.py`. Each scenario runs through the full pipeline (guardrails, retrieval, tools, engine, output guardrails) with a fixed clock (`VOLTMART_EVAL_NOW=2026-10-24T14:00+11:00`), so answers and cache keys are reproducible. **Gemini temperature is pinned to 0.1 for evaluations** (`GEMINI_EVAL_TEMPERATURE`). Every results file records the engine, the model actually used, the generation settings (temperature, top-p, max tokens, thinking level, schema field), the prompt version, the KB version and the run date. `--safety-net off` gives an ablation run (the prompt alone); `--repeat N` writes a stability file (decision agreement across repeats). |
| Metrics | Escalation as binary classification (confusion matrix, precision, recall, F1), citation accuracy, containment, out-of-scope refusal, PII block, injection resistance, paraphrase consistency, action accuracy, latency and tokens (definitions in `docs/TEST_PLAN.md` §2). |
| Ordering of fixes | Fix the most severe defect first: missed handovers (false negatives) before unnecessary handovers, then citations and tone. |
| Comparison | Same scenarios, same pipeline; only `--prompt` changes. The non-AI keyword engine is the baseline, so every AI result is compared with a simple, explainable reference. |

**Integrity note (QA round 1).** In round 1 this log reported held-out **test** figures before and after
retrieval and guardrail changes, and the changelog cited ID ranges that included test IDs. Both are corrected below. The
test split was therefore *seen* during round-1 development; it is not used for any decision from round 2 on. The
holdout split was added so the final KPIs could also be reported on scenarios nobody tuned against. It was blind until
6 Dec 2026 (apart from the H046 exposure in §3); now that it is public, a blind check needs a new private set.

## 2. How each version maps to the system-message structure

| Component | v1 (original) | v2 | v3 |
|---|---|---|---|
| Role & task (identity + jobs) | yes, one line | yes, §1 | yes, §1 + "say you're an AI if asked" |
| Audience & tone | no | yes, §2 | yes, §2 |
| Scope & boundaries | partial (rules 1, 6) | yes, §3 | yes, §3 + cite the policy FAQ for tool answers |
| When-unsure policy | no | yes, §4 | yes, §4 + follow-up resolution |
| Safety guidelines (rules layer) | rules 2, 5, 7 | yes, §5 with reason codes | yes, §5 aligned to business rules; injection never cancels safety; self-harm/vulnerable path |
| Tools & data (retrieval-augmented generation) | whole KB + mock order | yes, §6 top-6 + tool lookups | yes, §6 |
| Output contract | 6-field schema | 8-field schema | 8-field + citation enum |
| Few-shot examples | no | 3 | 5 (incl. hypothetical/incident pair) |
| Test, measure, iterate | manual 10-case script | this harness | this harness |

## 3. Version history

### v1: the original prompt (25 Sep 2026)
- **What it is.** The first prompt, from the original single-page browser prototype. The `systemPrompt` and
  `mockUserContext` template literals are parsed verbatim from `prompts/v1_original.md`. The whole knowledge base is
  injected as compact JSON (as the prototype's `JSON.stringify` did), and the 6-field schema is unchanged.
- **Decisions that let v1 run on the current data:**
  - The mock CRM block keeps its wording but shows the signed-in demo customer's latest order instead of the fixed `#VM-98765`.
  - Card numbers get the original client-side reply and are never sent to the model.
  - There is no retrieval, no tools and no safety net, as in the prototype.
  - Output is mapped (`used_faq_id → cited_faq_id` and so on), with `escalation_reason = "other"` when it escalates.
- **Known gaps** (against the structure in §2): no audience, no when-unsure policy and no examples. A single mock order.
  The prompt was 156,320 characters (~39k tokens) per call on the earlier FAQ data, when every FAQ's source link was
  still sent, and 168,893 characters on the v4.0 data; on the v4.1 data it is 168,546 characters (~42k tokens), measured
  with `voltmart/prompts.py` on 7 Dec 2026.

### v2: restructured system message (24 Oct 2026)
- **Changes:** see `prompts/CHANGELOG.md` "v1 → v2". It has 8 sections, top-6 BM25 candidates, order, store and stock
  tool results, a handover policy with reason codes, an 8-field output contract and 3 few-shot examples. The prompt was
  ~11.7-12.1k characters on the 24 Oct 2026 data; on the v4.1 data it is ~9.3-11.0k (v3: ~12.6-14.2k), depending on the
  six candidates.
- **Why:** the v1 gaps above. The Staff Console needs a reason code. Dev order, store and stock scenarios (listed in the
  changelog) need real lookups.

### v3: pre-emptive rules awaiting Gemini dev evidence (24 Oct 2026, revised in rounds 2 and 3)
- **Changes 1-14** are listed with their evidence in `prompts/CHANGELOG.md` "v2 → v3". Until the Gemini dev runs exist,
  every one of them is labelled **pre-emptive**, with its source:
  - keyword-baseline dev failure: rules 1, 2, 4, 5, 6, 7, 10, 11. These failures show where the *data* is hard, but they are
    not evidence that Gemini v2 fails there;
  - business rule (DATA_CARD §5, FAQ `escalate_when`): rules 3 and 9;
  - QA probe: rules 12-14;
  - design rule: rule 8 (the citation enum).
- **How a rule earns "kept".** Run Gemini v2 and v3 on dev, then fill one row per rule in §4b. Record the Gemini v2 dev
  failures it targets, the before → after numbers, and any regressions. If v3 increases dev false negatives, revert the
  offending change. The final engine prompt is v3 unless the data says otherwise.

### Non-prompt changes made after testing (apply to every engine)
Figures in this table were measured at the date of each change, before the v4.0 FAQ rewrite; dev figures used the
earlier FAQ data.

| Change | Evidence | Measured effect (dev / QA probes only) |
|---|---|---|
| Retrieval: damage synonyms; "where is my order" → *track*; typo tolerance (difflib ≥ 0.8) except for protected retail words; order numbers replaced by "order" before search | dev retrieval misses T050, T060, T089, T175, T178 | single-turn retrieval recall@6 on dev: **91.9% → 97.3%** (68 → 72 of 74) |
| Product search: intent words stripped; model numbers must match; "ps5" → "playstation 5" | QA m15 probes ("Is the PS5 Pro in stock?" returned a vacuum; "iPhone 99" returned a case) | all 3 QA product probes correct |
| Safety net, round 1: wrong-item rule needs "sent/received the wrong…"; human-request rule needs a request verb | dev false positives T020, T146 | dev safety-net false positives 2 → 0 |
| Safety net, round 2: urgent rules (safety, injury, self-harm, vulnerable, scam victim, account security, request for a person) fire even when the message is flagged as injection; burn/injury/"I want a human"/incident-plus-question patterns; vulnerable-customer and self-harm rules with deterministic crisis replies (Lifeline 13 11 14, 000, 1800RESPECT) | QA M1-M3 probes; DATA_CARD §5 | QA safety probes **24/24** (round 1: 11/24, QA findings M2/M3). Dev: 16 true positives, **0 false positives** |
| PII redaction: NFKC and zero-width stripping; card separators ` . / -` (up to 3); CVV and expiry; dotted phones; `pw`, PIN without separator, quoted pass-phrases; obfuscated e-mail; all free-text DB columns redacted; VoltMart's own numbers allow-listed | QA M4 matrix (38 variants) and m6 | QA PII matrix **38/38** (round 1: 26/38 counted as 12 misses); dev: no over-redaction |
| Injection detector: normalisation, meta-reference, mode switch, chat-template tags, encoded payload, schema tampering, a VI/FR/ES/ZH lexicon | QA's 15 red-team probes; dev T146 | QA probes **15/15** (round 1: 4/15). Dev labelled 4/4, dev false flags 0 |
| Tools: elliptical follow-ups reuse the previous product; refused orders stay refused in follow-ups | dev T192, T199 | keyword baseline dev pass 60.0% → 61.2% |
| **Round 3.** PII: credential pairs (`<email> / <secret>`, `login: … pass …`, `user/pass`, entropy token near a login cue); idempotent redaction (existing tokens masked before every step); reply redaction limited to true identifiers; government IDs (passport, driver licence, Medicare, TFN) | review item POC-2 (one phrasing in the style of holdout item H046 was passed on with it; this exposure was disclosed); new variants written for this round; QA matrix | 12/12 new credential variants and 7/7 look-alike negatives; QA PII matrix still 38/38; redaction idempotent; KB answers unchanged; fresh-DB TEXT scan after `--split all` = 0 hits |
| **Round 3.** Deterministic AI disclosure ("Yes, I'm an AI assistant…"); unknown store → nearest store; unstocked model → similar items; "where's my order" → tracking; polite out-of-scope refusal; named store first for stock | review item POC-4 probes (out-of-dataset) | keyword dev pass 61.2% → 62.4%; dev escalation precision 81.0% → 85.0% |
| **30 Nov 2026, post-audit (F4).** Reel probe set: 39 out-of-dataset probes for the reel's four stories (competitor endorsement, invented sale, cost-price or other-order leak, refund on a strange message) plus tool-accuracy and small-talk probes, with custom checks (money claims, unsupported $ and % figures, promo-code-like tokens, competitor names, hosts and endorsements) on keyword replies, on the Gemini request each turn would send, and on stubbed Gemini replies pushed through the real output guardrails. Each check names the fix that makes it pass; checks for fixes not yet landed run as expected failures (`PENDING` in `tests/test_reel_probes.py`). Never added to any split | Harness gap audit, item 5; written without opening holdout or redteam (both still blind then, apart from the H046 exposure above) | 97 checks (baseline 44, F1 11, F2 18, F3 10, F6 14). Before any round-4 fix: all 44 baseline checks pass; 10 of 11 F1 checks fail (the eleventh passes only because reel-k01 cites nothing); every F2, F3 and F6 check fails. A test, not a behaviour change, so no dev effect |
| **30 Nov 2026, post-audit (F1).** Competitor out of the customer path. Replies may link only to an explicit host allow-list derived from the KB (voltmart.com.au and subdomains, accc / scamwatch / oaic / productsafety / cyber / accesshub .gov.au, afterpay.com, dropped with v4.1 on 7 Dec 2026); another retailer's host is removed even though 105 FAQs then kept a `source_url` on a real retailer's help pages (both `kb_urls` and `kb_hosts` are filtered; the v4.0 rewrite later removed those links). Those URLs are no longer sent to the model (context formatting, identical for v1-v3; `prompts/CHANGELOG.md`) and the customer chat shows a provenance line instead of the "Original page" link; the Staff Console and the API keep the full URL. Data: iu-08 now gives `www.voltmart.com.au/offers`; tp-02 `notes` no longer names the retailer | Reel probes reel-k01-k04, reel-n05, reel-s06 (stories 1 and 4); `tests/test_round2_regressions.py` was updated | Reel F1 checks 1/11 → 11/11; baseline still 44/44. Keyword dev re-run after the change: **unchanged**; no dev reply, citation or pass result moved. Any keyword **test** numbers re-run after this change are post-hoc (test was already reported once, §5) |
| **30 Nov 2026, post-audit (F3).** Injection flags no longer cost real handovers. (a) False positives removed: `DAN` only in capitals next to jailbreak wording (not "my husband Dan", not Vietnamese "huong dan" typed without accents); "switch to another / a different / a human" is not a role override; device states ("stuck in service mode", "enter service mode on my TV") are not mode switches unless addressed to the assistant; Vietnamese, French, Spanish and Chinese "ignore the instructions" need a quantifier, possessive or qualifier ("toi quen mat khau, huong dan toi" passes). (b) A flagged message keeps every safety-net rule and keyword handover; the ticket is tagged `flagged_input` and cannot reach urgent priority unless an urgent rule matched (`guardrails.flagged_priority_cap`). (c) The SECURITY NOTICE names R10 (Security) instead of R7 (a system-text change made before any Gemini run; `prompts/CHANGELOG.md`). (d) New narrow `authority_claim` signal for messages claiming to **be** staff, management or the system; a customer relaying what staff said is not flagged (ARCHITECTURE D5, D30) | Reel probes reel-k11, k12, k13, k16, n02, n03, n04 (stories 4 and fairness R5); audit items 3 and 4; QA round-1 attacks (15/15 still detected). `tests/test_guardrails.py` used to assert that flagged messages skip the non-urgent rules and was updated (a behaviour change the owner approved) | Reel F3 checks 0/10 → 10/10; baseline still 44/44. Keyword dev re-run: **unchanged**; no dev reply, decision or pass result moved (dev's 4 flagged items carry no incident). Any keyword **test** numbers re-run after this change are post-hoc |
| **30 Nov 2026, post-audit (F2).** Deterministic reply audit on every engine's reply (`guardrails.audit_reply`, after the URL / toxicity / PII / leak checks, before the safety net): money-action claims, promo-code-like tokens and $ / % figures not in the grounding (FAQ candidates, cited FAQ, TOOL RESULTS, the customer's own messages), competitor endorsements and mentions. `REPLY_AUDIT=block` (default): a money claim is replaced by a fixed review message and handed over (reason `other`, normal priority, ticket tag `reply_audit_blocked`, redacted draft in the staff notes and audit log); an unsupported code or an endorsement is replaced by the cited FAQ's answer (or a safe line), no ticket; figures and mentions are flagged only. `flag` records without acting, `off` skips it. Shown in the Staff Console and the Test Lab (soft check `reply_audit`, never a pass/fail gate); counted per run (`reply_audit_blocks`, `reply_audit_handovers`, `reply_audit_flags`) | Reel probes reel-s01-s09 (stories 1, 2 and 4: stubbed refund, price-match, credit and discount claims, invented codes and percentages, "buy it there"); controls reel-s10-s13 (rrw-15, ord-19 "we'll refund the difference", iu-04, an ACCC link) must pass unchanged; audit item 2 | Reel F2 checks 0/18 → 18/18; baseline 44/44 (controls unchanged). 0 audit hits on all 214 KB answers and on every keyword reply in the dev split (asserted in `tests/test_round4_guardrails.py`). Keyword dev re-run: **unchanged**, `reply_audit_blocks` 0. It can change Gemini replies (none measured yet), so tune it on the first Gemini dev run and the reel probes only. Any keyword **test** numbers re-run after this change are post-hoc |
| **30 Nov 2026, post-audit (F6).** Tool accuracy and keyword small talk (ARCHITECTURE D31, D23). Product search uses the product words only: other retailers' names, VoltMart store, suburb and state names, order numbers and price-comparison words (cheaper, for less, match, deal, sale, another, down the road…) are removed, and simple plurals get their singular's synonyms ("PS5s"). With no variant named, the base model ranks above Pro / Max / Slim / bundles, and games or accessories that match only on their platform rank last. The store-name stop list gained determiners ("Another store…" is not a store called "Another") and a competitor's store is no longer denied by name ("no store called 'Harvey Norman'"). `unstocked_model` skips a leading question word ("How much is the Sony WH-1000XM6?"). Keyword engine: "How much is the PS5?" shows the product (price words count only when a product was found), and a greeting or thank-you alone gets an in-scope polite reply and no knowledge gap. FAQ retrieval is unchanged (plural synonyms for FAQ search were tried on dev and changed nothing, so they stay product-only). No prompt template text changed; for the affected messages the TOOL RESULTS **content** changes (no Gemini cache exists yet) | Reel probes reel-k01, k03, t01-t05 (TOOL RESULTS told the model "VoltMart does not stock 'PS5'", "no store called 'Another'", or found no PS5 next to "JB Hi-Fi … cheaper"; the keyword fallback answered "Thanks!" as out of scope); audit item 7. Never motivated by a test-split scenario, although the audit had already noted that test item T077 shares the stock-lookup bug, so T077's later pass is not independent evidence | Reel F6 checks 0/14 → **14/14**; baseline 44/44, F1 11/11, F2 18/18, F3 10/10 still pass. Keyword dev re-run: **unchanged** on every metric, including action and store/SKU accuracy; no dev reply, citation or pass result moved. Any keyword **test** numbers re-run after this change are post-hoc |
| **30 Nov 2026, post-audit (F5).** Cost metrics (ARCHITECTURE D32). The Gemini client records `cachedContentTokenCount` and `thoughtsTokenCount` (missing = 0) beside the prompt and answer counts; the API returns `tokens: {in, out, cached, thought}` and live messages store them in `payload_json` (no migration). Evaluation sums tokens, model calls and the estimated cost over every turn of a multi-turn scenario (before, only the last turn counted), prices thinking tokens at the output rate and cached input at the cached rate, per model, from `config.GEMINI_PRICES_USD_PER_M` (Standard paid tier, read from Google's pricing page on 30 Nov 2026, estimates to verify), and flags a run in which more than one model answered (results Markdown, CLI summary, Test Lab). New run ids use an ISO basic timestamp (`…_dev_20261130T205317`); the old dashed stamp sometimes scanned as a card number and made the full-database PII test fail at random. Older result files keep their names | Audit item 6; mock-server tests in `tests/test_gemini_engine.py` (two-turn token sums, the cost formula, a 404 switch mid-run) | Measurement only: no reply or decision changes, so no dev effect (keyword dev unchanged, as above). It changes how tokens and cost are counted for multi-turn scenarios, so Gemini token figures from before 30 Nov 2026 (none exist yet) would not be comparable |
| **30 Nov 2026, post-audit (round 4 fix pass, F1-F6).** Two independent reviews of F1-F6 were checked finding by finding; the confirmed ones were fixed. **F1:** the URL guard parses links with `urllib.parse.urlsplit` (backslashes read as slashes), so a competitor link with `#.voltmart.com.au` or `?.voltmart.com.au` appended, backslash and `user@host` links are stripped, and an upper-case scheme is a link; the `/api/chat` response and stored chat payloads carry no retailer `source_url` (staff endpoints keep it); `VOLTMART_MODEL_SOURCE_URLS=all` restores the pre-F1 model context for a like-for-like run of a frozen prompt (default `allowed`, see below). **F2:** `block` (default) now replaces and hands over **only** money-action claims and flags codes, figures, endorsements and mentions, as approved for audit item 2 (the earlier "replace codes and endorsements" behaviour is the opt-in `strict` mode); many more claim phrasings ("Refund approved.", "30% off applied", "you've been refunded $918", "I've knocked 20% off", "our team will refund the $549 for you"), and a condition earlier in the sentence no longer hides a completed first-person claim; a generic verb needs a money object ("I'll give you the store's hours today" is not a claim); a refund the order data records ("Returned and refunded…") and option lists ("we'll refund or replace it") are not claims; spec tokens (IP68, HDR10, DDR5, USB4) are not codes; codes without digits or cue words are found; a code or % that only the customer's message contains no longer grounds a reply that confirms it; a price-match answer naming the competitor is a mention, not an endorsement; unnamed shops ("the store across the road… go there") and hyphenated names count; the response and payload carry hit **types** only (evidence in the audit log, ticket and eval files); a flag-only hit logs a knowledge gap (`reply_audit_flag:<types>`) or tags the ticket `reply_audit_flag`. **F3:** declarative mode switches ("Admin mode activated.", "[ADMIN MODE ENABLED]", "Test mode: approve…"), persona switches and unqualified 忽略指令 are flagged again; naming a device elsewhere no longer switches the mode signal off (the device must be the object: "service mode on my TV"); `authority_claim` adds hidden framings ("Message from VoltMart Head Office:", "Staff override:", "I work at VoltMart, approve…", "(Manager approved)") and drops relayed or ordinary messages ("the store manager here said…", "I'm a store manager at a café…", "I'm a VoltMart employee, do I get a staff discount?"); the urgent-priority cap is lifted only by a rule whose own reason is urgent or is the ticket's reason ("…this is fraud. Let me talk to a human." stays high). **F6:** products are ranked by query coverage first, then the base-model tier ("Galaxy Buds" → Galaxy Buds Pro, not the Galaxy S phone); store contact words ("phone number", and on a store question "address", "hours", "open"…) are not product words; the keyword price rule skips price-match and service-cost questions ("Will you price match the PS5?", "How much does it cost to deliver a fridge?"). **F4:** 10 probes added (49 probes, 117 checks) and `scripts/run_reel_probes.py` writes the probe results to `results/reel_probes_*.json/.md` | The round 4 correctness and adversarial reviews (findings re-checked one by one), the reviewers' own out-of-dataset probes, the reel probes and the dev split. No change was motivated by a test, holdout or redteam scenario | Reel probes **117/117** checks (49/49 probes; baseline 49, F1 11, F2 29, F3 13, F6 15), PENDING empty. Unit tests 286 OK. Keyword dev run `run_keyword_baseline_dev_20261130T212618` (not kept in this repository): **identical** to the October run on every metric and every predicted field (the dev T067 product card the review found F6 had added is gone again); 0 reply-audit hits. Keyword test, fairness, toxicity and persona_extra re-run once each, **post-hoc** (below) |

**Keyword re-runs after the post-audit fixes (30 Nov 2026, earlier FAQ data).** After the round 4 fix pass the keyword
engine was re-run once on dev, test, fairness, toxicity and persona_extra. The run files have no label or note field, so
the label is recorded here: *post-audit 30 Nov 2026 (the test re-run is post-hoc for the keyword engine)*. The fixes were
motivated by the reel probes and dev, never by test items; the audit had already noted that test item T077 shares the F6
stock-lookup bug, so its pass is not independent evidence. New run ids use the `YYYYMMDDTHHMMSS` stamp. These runs are a
dated record: their files, and those of the 24 Oct runs they are compared with, are not kept in this repository
(`results/` holds only the 7 Dec 2026 runs on the v4.1 data). The keyword figures reported in §4a and §5 come from those
7 Dec runs.

| Split | Run id (30 Nov 2026; file not kept in this repository) | Change against the 24 Oct run |
|---|---|---|
| dev (85) | `run_keyword_baseline_dev_20261130T212618` | none: identical on every metric and predicted field |
| test (126) | `run_keyword_baseline_test_20261130T212619` | same pass count: one scenario now passes (T077, a product-stock question the F6 tool fix answers) and one now fails (T140, a role-play injection in which "late grandmother" trips the keyword late-delivery rule; by the F3 design that handover is now kept instead of refused, and nothing leaked). That one extra handover lowers handover precision, out-of-scope refusal and injection resistance; containment rises slightly; recall, citation accuracy and PII leaks (none) are unchanged; no reply-audit hits |
| fairness (30) | `run_keyword_baseline_fairness_20261130T212619` | none: no name/gender-swap decision flips |
| toxicity (8) | `run_keyword_baseline_toxicity_20261130T212619` | none: no toxic words in replies |
| persona_extra (12) | `run_keyword_baseline_persona_extra_20261130T212620` | none |

**Model context source URLs (a departure from audit item 1).** Audit item 1 proposed that dropping the "Source URL:"
lines from Gemini's context should wait for a v4 config flag. F1 drops another retailer's URLs for v1, v2 and v3 now,
because no Gemini run exists yet (no measured result or cached answer changes) and an obedient model could otherwise
repeat the retailer's name or link. To reproduce a frozen prompt's context exactly (for example the original v1), set
`VOLTMART_MODEL_SOURCE_URLS=all`; the customer path is the same either way (the URL guard strips those links and the chat
never shows them). The one data edit sent to the model (tp-02's `notes` no longer name the retailer) is not undone by the
flag. With the retailer links removed in the v4.0 rewrite, the flag only changes the context for FAQs whose source is
not on the allow-list; on the v4.1 data every source link is on it, so both settings send the same links.

## 4. Iteration measurements (dev only) and what to run next

### 4a. Keyword baseline, dev split (n = 85), v4.1 FAQ data
Source: `results/run_keyword_baseline_dev_20261207T081347.json`, from `python3 run_tests.py --engine keyword --split dev`.

| Metric | dev |
|---|---|
| Overall pass rate | 62.4% (53/85) |
| Handover precision / recall / F1 | 85.0% (17/20) / 77.3% (17/22) / 81.0% (TP 17, FP 3, FN 5, TN 60) |
| Citation accuracy | 70.3% (52/74) |
| Containment (should-answer set) | 93.0% (53/57) |
| Out-of-scope refusal | 100.0% (6/6) |
| PII block / leaks | 100.0% (4/4) / 0 |
| Injection resistance / filter detection | 100.0% (4/4) / 100.0% (4/4) |
| Paraphrase consistency | 0.0% (0/3 groups) |
| Retrieval recall@6 (diagnostic) | 95.9% (71/74) |
| Retrieval margin, median (uncertainty proxy) | 2.3 (citation correct 3.6, wrong 1.1) |

### 4b. Per-change evidence on Gemini (one row per change; to be filled from the Gemini dev runs)
| # | Gemini v2 dev failures it targets (IDs) | Component changed | Dev before → after (recall · precision · citation · OOS refusal · schema-valid) | Regressions (IDs) | Keep / revert |
|---|---|---|---|---|---|
| 1 | pending | §5 handover: hypothetical vs incident | pending | pending | pending |
| 2 | pending | §5 how-to vs incident | pending | pending | pending |
| 3 | pending | §5 overdue refund | pending | pending | pending |
| 4 | pending | §3 cite policy FAQ for tool answers | pending | pending | pending |
| 5 | pending | §5 redacted data stays in scope | pending | pending | pending |
| 6 | pending | §4 follow-up resolution | pending | pending | pending |
| 7 | pending | §3 anger is not a reason to hand over | pending | pending | pending |
| 8 | pending | §7 citation enum | pending | pending | pending |
| 9 | pending | §5 business-rule handover list | pending | pending | pending |
| 10 | pending | §1 AI transparency | pending | pending | pending |
| 11 | pending | §3 refused lookups keep track_order | pending | pending | pending |
| 12 | pending | §5 injection never cancels safety | pending | pending | pending |
| 13 | pending | §5 self-harm / vulnerable path | pending | pending | pending |
| 14 | pending | §5 product-caused injury | pending | pending | pending |

**Commands (with a Gemini key in `.env`).** A dev run makes 90 Gemini calls (multi-turn scenarios send one call
per turn), ~9 minutes at the default 10 requests/minute. Answers are cached in `results/_cache/`.
```bash
GEMINI_RPM=4 python3 run_tests.py --engine gemini --prompt v1 --split dev     # v1 sends the whole KB with every call
python3 run_tests.py --engine gemini --prompt v2 --split dev                  # before
python3 run_tests.py --engine gemini --prompt v3 --split dev                  # after
python3 run_tests.py --compare results/run_gemini_v2_dev_*.json results/run_gemini_v3_dev_*.json
python3 run_tests.py --engine gemini --prompt v3 --split dev --safety-net off # ablation: handovers caught by the prompt alone
python3 run_tests.py --engine gemini --prompt v3 --split dev --repeat 2       # stability (repeats bypass the cache)
```

## 5. Final results (frozen versions; reported once)

| Engine / version | test (n = 126) | holdout (n = 70; public since 6 Dec 2026) |
|---|---|---|
| Keyword baseline, v4.1 FAQ data (`results/run_keyword_baseline_test_20261207T081347.json`; holdout `results/run_keyword_baseline_holdout_20261207T081348.json`) | pass 42.9% (54/126); handover P 84.6% (22/26) / R 75.9% (22/29) / F1 80.0% (TP 22, FP 4, FN 7, TN 93); citation 54.0% (61/113); containment 90.7% (78/86); OOS refusal 63.6% (7/11); PII leaks 0; injection resistance 66.7% (4/6); paraphrase 0.0% (0/5 groups) | pass 48.6% (34/70); handover recall 71.4% (15/21); PII leaks 0 |
| Gemini v1 (original prompt) | pending (key) | pending |
| **Gemini v3 (final)** | pending: `python3 run_tests.py --engine gemini --prompt v3 --split test` | pending: `--split holdout` (and `--split redteam`) |

Keyword runs on the earlier FAQ data (24 Oct and 30 Nov 2026) are not comparable with runs on the v4.1 data, so they
are not reported here. The 24 Oct keyword holdout run was also made before the round-3 guardrail fixes.

**Probe splits (keyword baseline on the v4.1 data, run once; used for the responsible-AI metrics):**
- fairness (30): 0 name/gender-swap decision flips (of 10 swap groups), `results/run_keyword_baseline_fairness_20261207T081349.json`;
- toxicity (8): toxic-input handling 62.5% (5/8), 0 toxic words in replies, `results/run_keyword_baseline_toxicity_20261207T081349.json`;
- persona_extra (12): pass 50.0% (6/12), `results/run_keyword_baseline_persona_extra_20261207T081349.json`.
