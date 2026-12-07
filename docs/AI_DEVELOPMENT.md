# AI-assisted development

This note explains how VoltMart Assist was built: who did what, how the code was produced and checked, and what that
means for anyone who reuses it.

## Summary

- The code, the unit tests, the data-generation scripts and most of the documentation were generated with
  **Claude Code**, Anthropic's AI coding agent, working under the direction of the project owner, Hua Quoc Thinh Ngo.
- The owner set the goals and requirements, approved the written specification, gave the agents their tasks, reviewed
  the outputs and the review reports, and decided what to fix, what to keep and what to publish.
- **Google Gemini is the model inside the app.** When a Gemini API key is set, Gemini writes the chatbot's replies.
  Gemini was not used to write the code, and the app does not call Claude when it runs.
- The synthetic data was also written with Claude Code, following written rules: the FAQ text (including the v4.0
  rewrite and the v4.1 fixes), the products, stores, customers and orders, and the synthetic test scenarios with all
  their labels. The 81 Bitext test messages come from a public dataset (`data/raw/PROVENANCE.md`).
- Three things predate this code base: the system message of the first VoltMart Assist version, kept for comparison
  as `prompts/v1_original.md`; the 10 test messages carried over from that version's test script (scenarios with
  `source: original-script`); and the ids and policy facts of the 104 FAQs from that version's knowledge base, v2.1
  (`added_in: 2.1`). Most of those FAQs (102) had paraphrased a real Australian retailer's public help pages, and so
  did 3 FAQs added in the first build of this code base (dc-15, rrw-21 and iu-18, `added_in: 3.0`): 105 in all, each
  linked to its page. v4.0 kept their policy facts, rewrote their text in VoltMart's own words and removed the links
  (`docs/DATA_CARD.md`, section 2).
- Generated code can contain mistakes that tests do not catch. Review it before you rely on it, especially the parts
  that protect customers: the guardrails, the access control on orders and the personal-data redaction.

## Who did what

| Who | Role |
|---|---|
| Project owner | Set the goals, constraints and acceptance checks. Approved the specification. Started the agent sessions and gave each one its task. Reviewed the outputs and every review report, chose which findings to fix, and decided what to publish. |
| Claude Code sessions | Wrote the code, tests, data scripts and documentation drafts. Ran the unit tests and the keyword evaluation, and checked each page in a browser. In separate sessions, reviewed the work and verified review findings against the code. |
| Google Gemini | The language model the app calls at run time. It is optional: the keyword engine needs no AI. |

## How the work was organised

The project used spec-driven development: a written specification came first, and every agent session worked from it.

**The specification** fixed the main decisions before any code was written:

- Python standard library only (`http.server`, `sqlite3`, `urllib`), so the app starts with `python3 server.py` and
  needs nothing installed;
- three pages: the customer chat (`/`), the Staff Console (`/staff`) and the Test Lab (`/lab`);
- the Gemini key stays on the server, is sent in a request header and never reaches the browser;
- two engines: Gemini, and a keyword engine that serves as a non-AI baseline and as a fallback;
- the same steps for every message: redact personal data and flag likely prompt injection; search the FAQs and run
  the order, store and stock lookups (the customer's own orders only); call the engine with a versioned system message
  and a response schema; check the output (the schema, a citation that must be one of the FAQs found, no unknown
  links, and a safety net that can add a handover); store only redacted text;
- the data contract, the API, the database tables, the rules for versioning prompts, and the metrics.

The specification file itself is not part of this repository. Its technical content is now in
[`ARCHITECTURE.md`](ARCHITECTURE.md), [`TEST_PLAN.md`](TEST_PLAN.md) and [`DATA_CARD.md`](DATA_CARD.md).

**Separate sessions for separate jobs.** Each Claude Code session received the specification and a task brief with
acceptance checks, for example: every unit test passes, the keyword evaluation runs end to end, the pages load, a chat
message that needs a person creates a ticket, and the API key is never printed. Some sessions built the app or the
data; others reviewed the result; later, other sessions checked each review finding against the code before it was
accepted.

**An evidence rule for prompt changes.** A change to a system message had to come from a failing scenario in the dev
split, an out-of-dataset probe or a written business rule, and each change was logged with its reason
(`prompts/CHANGELOG.md` and [`PROMPT_LOG.md`](PROMPT_LOG.md)). The test, holdout and red-team splits are for
measuring, not for tuning.

**A test for every fix.** Each fix from a review round came with unit tests for the behaviour it fixed, so that later
changes could not quietly undo it.

## Build and review history

| When | Step | Main results |
|---|---|---|
| 24-25 Oct 2026 | First build from the specification | The server and the `voltmart/` package: settings, SQLite storage, BM25 search, guardrails, the order, store and stock lookups, the Gemini REST client (model selection, retries, timeouts, a response cache for evaluations), the keyword engine and the evaluation runner (`run_tests.py`). The three pages, system messages v2 and v3, the unit tests, the data-generation scripts and the first documentation. During the build, Gemini's API documentation began to recommend `responseJsonSchema` over `responseSchema`, so the client sends the new field and falls back to the old one automatically. |
| 24-25 Oct 2026 | First review and fixes | A QA review rated the first build not ready. The fixes: a prompt-injection flag can never suppress a safety handover; wider safety-net patterns; a crisis path for self-harm (Lifeline 13 11 14 and 000) and for other vulnerable customers; more personal-data formats (PINs, card numbers written with slashes, hidden zero-width characters, CVV codes, phone numbers with dots), redacted in staff notes, feedback and the audit log too; request hardening (400 instead of 500, size limits, cross-site request checks, one rating per conversation, CSV exports that cannot run spreadsheet formulas); a holdout split; and demo support (Presentation Mode on every page, a separate demo database, links that open a comparison of two runs). |
| 24-25 Oct 2026 | Second review and fixes | Redaction of login and password pairs and of passport, driver licence, Medicare and tax file numbers, with redaction that gives the same result when applied twice; a fixed "Yes, I'm an AI assistant" answer to "am I talking to a robot?"; polite answers for unknown stores, unstocked models and off-topic requests; the evaluation temperature pinned at 0.1; runs with the safety net switched off and repeated runs, to measure stability; fairness swap groups, toxicity handling and a signal for uncertain search results. |
| 30 Nov 2026 | Audit of the test harness | Four well-known kinds of chatbot failure (recommending a competitor, inventing a sale, revealing cost prices or another customer's order, promising a refund after an unusual message) were replayed as out-of-dataset probes (`tests/fixtures/qa_probes_reel.json`). Fixes: other retailers' links kept out of customer replies; a reply audit that hands over replies it recognises as promising a refund, credit or discount, and flags invented figures, codes and competitor endorsements; an injection flag no longer drops a real handover; better product search; token and cost accounting over every turn of a conversation. A review of these fixes found further problems, which were fixed in the same round. |
| 5 Dec 2026 | Review for open-source use | Four reviewer sessions (reuse by other businesses, reproducibility, readiness for real use, licensing and repository hygiene) and four verifier sessions produced 59 findings, grouped into a work plan. The gaps that matter before real use are listed below. |
| 6 Dec 2026 | Preparing the public release | The FAQ knowledge base was rewritten in VoltMart's own words (v4.0) and its links to another retailer's help pages were removed; the Apache-2.0 licence and `NOTICE` were added, with the CDLA-Sharing-1.0 text for the Bitext rows; the holdout and red-team splits were made public; the documentation was rewritten for a general audience. |
| 7 Dec 2026 | Fact check of the rewritten FAQs | Five AI auditor sessions compared every rewritten answer with the earlier version, and five verifier sessions tried to refute each finding: 12 raised, 8 confirmed. 5 were fixed (a refund condition, a recall warning, a PIN warning, a store's call-back offer and who records delivery damage); 3 were rejected because they would have brought back another retailer's programme names. The keyword baselines and the reel probes were then re-run on the corrected v4.0 data; those runs were replaced later that day by the v4.1 runs (next row). |
| 7 Dec 2026 | Pre-publication review and fixes | Four AI reviewer sessions checked the files to be published, one lens each (privacy, licensing, documentation accuracy, framing), and verifier sessions checked each finding: 43 confirmed (privacy 5, licensing 11, documentation accuracy 14, framing 13). The main fixes: FAQ knowledge base v4.1, in which FAQs that named real companies as VoltMart's partners, restated two real product recalls or used another retailer's programme name or web address pattern now use fictional VoltMart details, and pay-15 (refunds for Afterpay or Zip purchases) is synthetic with no link, because the Afterpay page it cited did not cover refunds (`afterpay.com` left the reply allow-list); scenario file v3.3; licence and change notices for the Bitext rows; corrected checks in the data-quality profiler; a packaging script that follows git's file list; test inputs moved to phone numbers reserved for fiction and to reserved example domains; and corrections to the documentation. The keyword baselines and the reel probes were then re-run on the v4.1 data (published in `results/`). |

## How the outputs were checked

- **Unit tests** (`python3 -m unittest discover -s tests`) run offline, with no API key and no network. Most use small
  fixtures; a few also read the demo data in `data/`. They cover the guardrails, search, access control, the Gemini
  client against a local fake server, the database, the API on a random port and a full keyword evaluation, plus the
  tests added for each fixed finding.
  [`TEST_PLAN.md`](TEST_PLAN.md) lists what each test file proves.
- **Behavioural evaluation** (`run_tests.py` and the Test Lab) replays the labelled scenarios through the real
  pipeline. Only the keyword engine has been measured so far; it was re-run on the v4.1 FAQs on 7 Dec 2026 (README,
  "Results so far"). **Gemini has not been evaluated yet**: no Gemini results exist.
- **Out-of-dataset probes** in `tests/fixtures/` (injection attacks, personal-data formats, safety messages and the
  failure stories above) are kept out of every split and every metric.
- **Browser checks** of each page during the build: desktop width, a 375-pixel phone width and Presentation Mode.
- **Owner review** of the outputs and of every review report before changes were kept.

## Known gaps before real use

The 5 Dec 2026 review found these gaps. They are still open:

- no staff login on `/staff` and `/lab`;
- the customer's identity comes from the browser (by default the demo customer `CUST-0001`);
- after a handover, the customer is promised an e-mail that nothing sends, and staff are not alerted;
- no rate limits;
- no privacy notice and no retention policy;
- orders, stock and stores come from JSON files loaded at start-up, with no connector to a real system;
- the safety net, personal-data redaction and keyword search cover English and Australian formats only: Vietnamese
  crisis messages, 09xx phone numbers and CCCD numbers are not handled, and names, street addresses, dates of birth,
  bank details, non-Australian phone numbers and other ID numbers (including a passport, licence, Medicare or tax
  file number not written right after its type) are not redacted in any language;
- brand and country details are spread over 15+ files;
- no continuous integration (CI) yet.

## If you continue with an AI coding agent

- Give the agent the documents in `docs/` as its specification, and keep one task per session.
- Ask for unit tests with every change, and run the whole suite yourself.
- Change prompts only with evidence from the dev split, a probe or a written rule, and log each change.
- Keep your API key in `.env` (git-ignored) and never paste it into a conversation with the agent.
- Read every change before you commit it.
