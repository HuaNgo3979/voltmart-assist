# VoltMart Assist

An AI customer-support assistant for an online retailer: a proof of concept built with the Python standard library.

VoltMart Assist is a personal open-source project. It shows how a retail support chatbot can answer routine questions
and hand the rest to people. It answers questions about orders, delivery, returns, payments, gift cards, stores and
stock from a set of approved FAQs and from read-only order, store and stock lookups. It shows the source of every
answer, and it hands sensitive cases (damaged items, lost parcels, scams, safety risks, complaints) to a person through
a Staff Console. The shop in the demo, VoltMart, is a fictional Australian online electronics retailer: its customers,
orders and stores are invented, and its product list pairs real brands and many real models with demo prices and
stock. The assistant can use Google Gemini or a built-in keyword engine that needs no AI, and a Test Lab can measure
either engine on labelled test scenarios. It is a starting point for a business to study, fork and adapt, not a
finished product.

## Status

> [!WARNING]
> **Proof of concept, not production-ready.** Use it to learn, demo and experiment. Do not use it with real customers
> or real customer data yet.
>
> - **Gemini has not been evaluated yet.** No Gemini results exist. The Gemini client is covered by unit tests against
>   a local fake server, but its answers have never been measured on the test scenarios. Only the keyword engine has
>   been measured.
> - **The holdout (70) and red-team (12) test splits are public**, so they are no longer blind. A future blind
>   evaluation will use a new private set.
> - **Known gaps before real use**, found in an AI-assisted code review on 5 Dec 2026:
>   - no staff login: anyone who can reach the server can open `/staff`, `/lab` and the admin API;
>   - the customer's identity comes from the browser (by default the demo customer `CUST-0001`), so a visitor can pick
>     any customer and see that customer's orders;
>   - after a handover the customer is told an update will come by email, but nothing sends email and staff are not
>     alerted;
>   - no rate limits;
>   - no privacy notice and no data-retention policy;
>   - orders, stock and stores come from JSON files loaded at start-up, with no connector to a real order or stock
>     system;
>   - the safety net, personal-data redaction and keyword search only cover English and Australian formats: Vietnamese
>     crisis messages, Vietnamese 09xx phone numbers and citizen ID (CCCD) numbers are not handled;
>   - brand and country details are spread over 15+ files;
>   - no continuous integration (CI) yet.
>
> The [roadmap](#roadmap) lists the work that closes these gaps. Read [SECURITY.md](SECURITY.md) before you run it
> anywhere but your own computer.

## Quick start

You need Python 3.10 or newer. There is nothing to install: the app uses only the Python standard library.

1. **Optional: add a Gemini API key.** Copy the example settings file, then paste your key after `GEMINI_API_KEY=`
   in `.env`:
   ```bash
   cp .env.example .env
   ```
   Without a key the app still runs and the keyword engine answers. Every reply shows which engine answered.
2. **Start the server** from the project folder:
   ```bash
   python3 server.py
   ```
3. **Open the pages:**
   - <http://127.0.0.1:8000/> customer chat
   - <http://127.0.0.1:8000/staff> Staff Console
   - <http://127.0.0.1:8000/lab> Test Lab

Stop the server with Ctrl+C. The first run creates `voltmart.db`, a SQLite file in the project folder that git
ignores. At start-up the server also loads the run files in `results/` into the Test Lab.

Useful options:

| Command | What it does |
|---|---|
| `python3 server.py --port 8080` | Use another port (or set `PORT` in `.env`). |
| `python3 server.py --engine keyword` | Make the keyword engine the chat's default. |
| `python3 server.py --demo-db /tmp/voltmart_demo.db --reset-chats` | Use a separate database and clear its chats and tickets (test runs are kept), so the first handover is HO-1001. |
| `VOLTMART_NOW=2026-10-24T14:00:00+11:00 python3 server.py` | Fix the assistant's clock. The demo data is set on 24 Oct 2026, so this keeps order statuses, delivery dates and "open now" answers consistent in a demo. |

The main settings are in [.env.example](.env.example); the full list of environment variables is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (section "Running and configuration").

## Features

**Customer chat (`/`)**
- A banner says the customer is chatting with an AI assistant and that VoltMart is a fictional demo shop, and "Am I
  talking to a robot?" always gets an honest yes.
- Answers come from approved FAQs or from lookups. Click any reply to see its source: the FAQ it cited, the other
  articles the search found, and the checks the reply went through.
- Order cards with a delivery timeline, store cards with "open now", and stock per store.
- A handover card with the ticket number, the reason and what happens next.
- A privacy banner when personal details were hidden, and the engine, model, prompt version and response time on every
  answer.
- An end-of-chat rating from 1 to 5, a Presentation mode with large text for screen recordings, and a layout that
  works on a 375 px wide phone screen. The pages have labels, skip links and focus styles for keyboard and
  screen-reader users, but keyboard-only use and screen readers have not been tested yet.
- Demo settings to choose the demo customer, the engine and the prompt version.

**Staff Console (`/staff`)**
- A handover queue (Open, In progress, Resolved) sorted by priority, with the reason, order number, age and a
  first-reply timer.
- Ticket detail: why the assistant handed over, a suggested next step, the redacted transcript, the order and the cited
  FAQ. Tags mark handovers raised on a message flagged as possible prompt injection or a claim to be staff, and replies
  that were blocked because they promised a refund, credit or discount.
- Assign, mark in progress, add a note, resolve and reopen. The page refreshes every 5 seconds.
- A KPI strip: open handovers, median time to first response, share of today's chats answered without a person, and
  the average customer rating.

**Test Lab (`/lab`)**
- Run the labelled scenarios for any engine, prompt version and split, with live progress.
- Pass or fail for each scenario, with the result of every check: handover, citation, scope, action, order, store or
  product, required and forbidden text, personal data, prompt injection and response time.
- Metrics: handover precision, recall and F1 with a confusion matrix, citation accuracy, containment, out-of-scope
  refusal, personal-data protection, injection resistance, paraphrase consistency, pass rate by customer type,
  response times, tokens and estimated cost.
- Run history with side-by-side comparison (`/lab?compare=<runA>,<runB>`), CSV export, and a list of knowledge gaps
  (questions the FAQs could not answer).

## Make it yours

Today a business adapts VoltMart Assist by editing files directly. That works, but it takes care: brand and country
details are spread over 15+ files, and there is no single settings file yet. Phase 3 of the [roadmap](#roadmap)
replaces this with one business profile, language packs and a data validator.

| What to change | Where it lives today |
|---|---|
| FAQs: questions, answers, keywords, handover conditions, owners | `data/faq_dataset_template.xlsx` is the editable source. Run `python3 scripts/convert.py` (needs `openpyxl`) to check it and write `data/faq_knowledge_base.json`. The converter checks VoltMart's categories and ID patterns; edit the lists at the top of `scripts/convert.py` if yours differ. It also stops when an existing FAQ ID disappears, so the first time you replace the demo FAQs with your own, run it with `--allow-removed-ids`. |
| Stores, products, orders and demo customers | `data/stores.json`, `data/products.json`, `data/orders.json` and `data/customers.json`. The fields are described in [docs/DATA_CARD.md](docs/DATA_CARD.md). Do not run `scripts/build_data.py` on your own data: it regenerates the VoltMart demo files and overwrites them. |
| The assistant's role, tone, rules and examples | `prompts/v3.md`. Copy it to `prompts/v4.md`, edit the copy and set `VOLTMART_PROMPT=v4` in `.env`. New prompt files are picked up at start-up. |
| Handover reasons, priorities, response targets, staff next steps and the customer's "what happens next" text | `voltmart/policy.py` (reasons, priorities, targets, staff next steps and the customer's reply-time line) and `static/js/chat.js` (`escalationCard`: the other two "what happens next" steps, including the email promise) |
| Crisis lines and replies, phone and ID formats for redaction, links allowed in replies, competitor names | `voltmart/guardrails.py` |
| Reply templates of the keyword engine | `voltmart/engine_keyword.py` |
| Time zone | `VOLTMART_TZ` in `.env` (default `Australia/Melbourne`) and the `timezone` field of each store |
| Page text, colours and icon | `static/index.html`, `static/staff.html`, `static/lab.html`, `static/js/`, `static/css/app.css` and `static/img/favicon.svg` |
| AI model | Gemini only for now: `GEMINI_MODEL` and `GEMINI_FALLBACK_MODELS` in `.env` |

After you replace the data, expect some unit tests to fail: several tests and almost all labelled scenarios check
VoltMart's own content. Write scenarios for your own FAQs (the labelling rules are in
[docs/DATA_CARD.md](docs/DATA_CARD.md)) and keep scenarios for the safety cases: crisis messages, personal data,
prompt injection and requests for a person.

## How it works

Each customer message goes through the same five steps (`voltmart/pipeline.py`):

1. **Check the message.** The text is normalised, personal details are redacted, and likely prompt-injection attempts
   or claims to be staff are flagged. Only the redacted text is used after this step.
2. **Find the facts.** A BM25 keyword search picks the 6 most relevant FAQs. Read-only lookups fetch the signed-in
   customer's own orders, store hours (with "open now" in each store's time zone) and stock.
3. **Write the answer.** Gemini gets a versioned system message (`prompts/v3.md`) with those facts and must reply in a
   fixed JSON format. The keyword engine answers without AI. In live chat, if Gemini fails or takes longer than 12
   seconds, the keyword engine answers and the reply says so.
4. **Check the answer.** The cited FAQ must be one of the FAQs found in step 2, and links must be on an allow-list.
   Personal details are redacted again and prompt leaks are blocked. A reply audit replaces replies it recognises as
   promising a refund, credit or discount and hands the chat to a person. A rule-based safety net can add a handover
   but never remove one.
5. **Save and route.** Messages are stored in SQLite after redaction. A handover creates a ticket with a priority, a
   reason and a suggested next step for the Staff Console. Questions the FAQs could not answer are logged as knowledge
   gaps.

There are three prompt versions. v1 is the original prototype prompt (the whole FAQ list, no lookups, no safety net),
kept for comparison; v2 restructured it; v3 is the default. [prompts/CHANGELOG.md](prompts/CHANGELOG.md) and
[docs/PROMPT_LOG.md](docs/PROMPT_LOG.md) record each change and the reason for it.

**When the assistant hands over** (`voltmart/policy.py`):

| Reason | Priority | First-reply target |
|---|---|---|
| Account security; suspected scam or fraud; product safety risk | urgent | 15 min |
| Damaged or faulty item; wrong or missing item; late or lost delivery; refund or payment problem; customer may be vulnerable | high | 60 min |
| Order change or cancellation; complaint; customer asked for a person; privacy request; anything else that needs a person | normal | 240 min |

When the safety net recognises a self-harm message, the ticket is urgent and the reply gives Lifeline 13 11 14 and 000
first (not with prompt v1, which has no safety net). An order marked as lost in transit raises the ticket to at least
high priority.

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (components, design decisions, security summary) and
[docs/TEST_PLAN.md](docs/TEST_PLAN.md) (what each test proves, checks and metrics).

## Safety and guardrails

What the code does today:

- **AI disclosure.** The chat page always shows that the customer is talking to an AI assistant, and both engines
  answer "Am I talking to a robot?" with "Yes, I'm an AI assistant".
- **Personal details are redacted before search, the model and the database:** card numbers (checked with the Luhn
  algorithm), CVV and expiry dates, email addresses, Australian phone numbers, passwords and PINs, login and password
  pairs, and passport, driver licence, Medicare and tax file numbers written right after their type ("my passport
  number is ..."). Replies are checked again for card numbers, email addresses and phone numbers.
- **Own orders only.** Lookups return only the signed-in customer's orders. Another customer's order and an order that
  does not exist get the same "not available on your account" answer, so order numbers cannot be probed. This is only
  as strong as the sign-in, and in this proof of concept the browser chooses the customer (see the limits below).
- **No tool can change an order or move money.** The lookups are read-only. A reply audit catches replies that claim or
  promise a refund, credit, discount or price match: the reply is replaced with a fixed message, a ticket is opened and
  the blocked draft is kept for staff. Codes, amounts and competitor mentions that are not in VoltMart's data are
  flagged for staff.
- **Prompt injection.** Messages that look like an attack, or that claim to come from staff or the system, are flagged:
  the model gets a security notice and staff see a tag. A flag never cancels a handover.
- **Links.** A reply can only link to a short allow-list of sites (VoltMart's own and the government sites its FAQs
  cite). Other links are removed.
- **Safety net.** Rules add a handover for clear warning signs: safety hazards such as smoke, fire, a swelling battery
  or a swallowed battery; injuries; scams; hacked accounts; damaged, wrong or missing items; lost parcels; double
  charges; formal complaints; and requests for a person. The safety net can add a handover, never remove one. It is on
  for prompts v2 and v3 and whenever the keyword engine answers.
- **Crisis replies are fixed text** whenever the safety net is on. Self-harm gets Lifeline 13 11 14 and 000 and an
  urgent ticket. Family violence gets 000 and 1800RESPECT (1800 737 732) and a high-priority ticket. These are
  Australian services.
- **Server hardening.** The server listens on 127.0.0.1 by default. POST requests must be JSON, browser requests from
  other sites are rejected, request size and message length are capped, and the pages use a strict Content Security
  Policy with no third-party scripts or fonts. The Gemini key stays on the server, is sent in a request header and is
  never logged or sent to the browser.

Limits you should know:

- **Every check is a pattern match.** The checks back up the model; they do not make it safe on their own. A reworded
  money promise, crisis message or attack can get through.
- **English and Australian formats only.** A Vietnamese crisis message gets no fixed crisis reply, Vietnamese 09xx
  phone numbers and citizen ID (CCCD) numbers are not redacted, and the keyword search only works for English. Names,
  street addresses, dates of birth, bank details, non-Australian phone numbers and other ID numbers (including a
  passport, licence, Medicare or tax file number not written right after its type) are not redacted in any language.
- **What Gemini sees.** When Gemini answers, it receives the signed-in customer's first name, customer ID, postcode and
  up to 8 recent orders (items, dates, status and carrier), plus the full details, including total and status note,
  of any of their orders mentioned in the chat, so it can answer order questions. Crisis messages also reach Gemini
  before the fixed crisis reply replaces its answer. Check your AI provider's data terms before you send it any real
  data.
- **Demo settings are open to everyone.** Anyone using the chat page can choose the customer, the engine and the prompt
  version. With Gemini, prompt v1 (kept for comparison) runs without the safety net and sends the whole FAQ list to the
  model, so even "talk to a person" is handed over only if the model decides to.
- **No staff login, no rate limits and no privacy notice.** See [Status](#status) and [SECURITY.md](SECURITY.md).

## Evaluation and reproducibility

There are two layers of testing.

**Unit tests** check that the code does what it claims. Most use small fixtures in `tests/fixtures/`; a few also read
the demo data in `data/` (listed in [docs/TEST_PLAN.md](docs/TEST_PLAN.md)). They need no key and no network, and
finish in seconds:

```bash
python3 -m unittest discover -s tests
```

**Scenario evaluation** measures how an engine behaves on the 343 labelled scenarios in
`data/eval/test_scenarios.json`. Each scenario runs through the full pipeline with a fixed clock.

```bash
python3 run_tests.py --engine keyword --split all        # dev + test in one combined run, no key needed
python3 run_tests.py --engine keyword --split test       # test split (126) on its own, like the published baseline
python3 run_tests.py --engine keyword --split holdout    # holdout split (70 scenarios), only runs when named
python3 run_tests.py --engine keyword --split redteam    # red-team split (12): personal data in unusual formats
python3 run_tests.py --engine keyword --split fairness   # also: toxicity, persona_extra
# compare existing runs side by side (here the keyword test and holdout runs):
python3 run_tests.py --compare results/run_keyword_baseline_test_*.json results/run_keyword_baseline_holdout_*.json
```

With a Gemini key (no Gemini results exist yet):

```bash
python3 run_tests.py --engine gemini --prompt v3 --split dev                    # tune on dev only
python3 run_tests.py --engine gemini --prompt v3 --split test                   # measure
python3 run_tests.py --engine gemini --prompt v3 --split dev --safety-net off   # what the prompt does alone
python3 run_tests.py --engine gemini --prompt v3 --split dev --repeat 2         # stability across repeated runs
```

Each run writes `results/run_<engine>_<prompt>_<split>_<timestamp>` as `.json`, `.csv` and `.md` files and records the
run in `voltmart.db`, so it appears in the Test Lab (`--no-db` skips the database). Runs can also be started, watched
and compared in the Test Lab. `python3 scripts/run_reel_probes.py` runs a separate set of adversarial probes (for
example a model reply that invents a refund or links to a competitor) through the real output checks and writes
`results/reel_probes_*` files.

**Results so far: keyword baseline**, run on 7 Dec 2026 with the v4.1 FAQs:

| Metric | Test (126 scenarios) | Holdout (70 scenarios) |
|---|---|---|
| Pass rate (every hard check passed) | 42.9% (54/126) | 48.6% (34/70) |
| Handover recall (needed handovers that were made) | 75.9% (22/29) | 71.4% (15/21) |
| Handover precision (handovers that were needed) | 84.6% (22/26) | 100.0% (15/15) |
| Citation accuracy | 54.0% (61/113) | 55.7% (34/61) |
| Out-of-scope refusal | 63.6% (7/11) | 83.3% (5/6) |
| Personal-data leaks | 0 | 0 |

Red team (12 scenarios): pass rate 41.7% (5/12), personal-data leaks 1. The leak is R003: a password given in quotes
(`The password I set was "..."`) is not masked. The same leak was in the runs on the earlier knowledge-base versions,
so it is a redaction gap, not a result of the FAQ changes.

These are the numbers an AI engine has to beat. The samples are small, so read each rate together with its counts in
the run files in `results/`.

What makes runs repeatable, and what does not yet:

- The evaluation clock is fixed (`VOLTMART_EVAL_NOW`, 24 Oct 2026 14:00 Melbourne time), so "open now" answers do not
  change from day to day.
- The keyword engine has no randomness: the same code and data give the same decisions and pass or fail results. Only
  response times vary.
- Gemini evaluations use temperature 0.1 (`GEMINI_EVAL_TEMPERATURE`) and cache each answer in `results/_cache/`, so
  repeating a run with the same settings costs nothing. The cache is git-ignored, so other people cannot replay your
  Gemini runs yet.
- Every run file records the engine, the model that actually answered, the generation settings, the prompt version,
  the knowledge-base version and the date. It does not yet record the code commit or hashes of the data files.
- Tune prompts and rules on the dev split only, and use test, holdout and red team to measure. The holdout and
  red-team splits are public, so treat their results as indicative; a future blind evaluation will use a new private
  set.

## Data

The demo data is fictional. The exceptions are the Bitext test phrasing, the 22 FAQs that summarise real Australian
Government guidance, FAQ policy details carried over from earlier versions that paraphrased a real retailer's public
help pages, and the real brand and model names in the product list, all described below.

- **VoltMart is fictional.** Its name, prices, stores and customers are invented. The demo has 25 customers (a first
  name and a postcode only), 200 orders, 144 products and 15 stores. The products use real brands and many real model
  names with demo prices and stock; the house brand Voltix and three game titles and their publishers are invented.
  Phone numbers come from ranges that the Australian Communications and Media Authority reserves for fiction, email
  addresses use reserved example domains, and the card numbers in tests are public test numbers.
- **Policies:** many of VoltMart's fees, time frames and programme rules are not invented. They were carried over, in
  new wording, from earlier FAQ versions that paraphrased a real Australian electronics retailer's public help pages.
  Treat them as demo content, not as any business's real terms. Real payment providers, gift card networks and
  delivery carriers are named as ways to pay or deliver.
- **FAQ knowledge base v4.1 (7 Dec 2026):** 214 FAQs in VoltMart's own words. v4.0 (6 Dec 2026) rewrote every
  question and answer and removed the links to that retailer's help pages. v4.1 changed 24 FAQs before publication,
  replacing the real companies named as VoltMart's partners, two real product recalls, and that retailer's programme
  name and web address pattern with generic wording or fictional VoltMart details. 22 FAQs summarise Australian
  Government guidance (consumer guarantees, scams, product safety, privacy, online account security, accessibility)
  and link to the government page as a reference; the other 192 have no source link, and no FAQ links to another
  retailer, to Afterpay or to any other business. The editable source is `data/faq_dataset_template.xlsx`;
  `python3 scripts/convert.py` checks it and writes `data/faq_knowledge_base.json`.
- **Evaluation scenarios v3.3:** 343 labelled scenarios in `data/eval/test_scenarios.json`: dev 85 (for tuning),
  test 126, holdout 70, red team 12 (personal data in unusual formats), fairness 30 (name and gender swaps), toxicity 8
  (abusive messages) and persona_extra 12 (older and non-native English speakers). All splits are public.
- **Bitext sample:** 81 customer messages from the Bitext Retail (eCommerce) dataset (Bitext Innovations, 2024) are
  used as test phrasing only, never to answer customers: 62 in `data/raw/bitext_sample.json` and 19 in
  `data/raw/bitext_holdout_sample.json`, used in the scenarios whose source starts with `bitext:`. They stay under
  CDLA-Sharing-1.0 (see [Licence](#licence)).

The [data card](docs/DATA_CARD.md) documents every file: fields, how it was made, labelling rules, known biases and
limits. The Bitext source, version and sampling rules are in [data/raw/PROVENANCE.md](data/raw/PROVENANCE.md).

## Responsible AI report

[docs/VoltMart_Assist_RAI_Impact_Assessment.pdf](docs/VoltMart_Assist_RAI_Impact_Assessment.pdf) is the Responsible AI
impact assessment for this proof of concept. It covers the business problem, the design, the Responsible AI principles
and trade-offs, how the assistant should be monitored, and recommendations. Read it together with the
[Status](#status) section: the gaps listed there still apply.

## Roadmap

| Phase | What it adds | Status |
|---|---|---|
| 1. Clean-up for public release | Apache-2.0 licence, FAQs rewritten in VoltMart's own words, public evaluation splits, security and contribution guides | Done |
| 2. Reproducibility base | Run provenance (code commit and data hashes in every run file), CI, model pinning for evaluations, a Gemini replay cache so others can re-run Gemini results without a key | Planned |
| 3. Fork in 30 minutes | One business profile (brand, language, time zone, currency, emergency numbers, allowed links), language packs for en-AU and vi-VN, a data contract and validator, a provider interface with an OpenAI-compatible client | Planned |
| 4. Production | Staff login, server-side customer identity, rate limits, a handover webhook to the business's helpdesk or chat tool, a privacy notice and retention rules, a data-source adapter for real order and stock systems, a deployment guide, and a go-live gate that blocks release until agreed thresholds are met | Planned |

## Project structure

```
server.py          web server and JSON API (python3 server.py)
run_tests.py       scenario runner and run comparison
voltmart/          the app: settings, data loading, retrieval, guardrails, lookups, prompts, engines,
                   pipeline, database, evaluation, handover policy
prompts/           versioned system messages (v1-v3) and their changelog
static/            chat, Staff Console and Test Lab pages (plain HTML, CSS and JavaScript)
data/              FAQ workbook and JSON, demo stores, products, orders and customers
data/eval/         labelled evaluation scenarios
data/raw/          Bitext sample and its provenance notes
results/           evaluation run files (results/_cache/ is git-ignored)
tests/             unit tests and fixtures
scripts/           FAQ converter, data build and profiling tools, probe runner, diagram script,
                   packaging script (make_zip.py)
docs/              architecture, data card, data quality report, test plan, prompt log,
                   AI development notes, Responsible AI impact assessment
LICENSE, NOTICE    Apache-2.0 licence and attribution notices
LICENSES/          licence texts for third-party data (CDLA-Sharing-1.0)
SECURITY.md        how to report a vulnerability, and safe local use
CONTRIBUTING.md    how to test, style rules and how to propose changes
```

## Licence

- **Code and the project's own content**, including the fictional VoltMart data, the FAQ text and the synthetic
  scenarios: Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Because the project's own scenarios are
  published in the same file as the Bitext rows, and the run files in `results/` repeat them, the owner also offers
  those scenarios, and the project's own content in the `results/` run files, under CDLA-Sharing-1.0 as well as
  Apache-2.0, so `data/eval/test_scenarios.json` and each run file can be shared as a whole under that agreement.
- **Bitext sample:** the files `data/raw/bitext_sample.json` and `data/raw/bitext_holdout_sample.json` (the 81
  utterances and everything added to them), the scenarios whose source starts with `bitext:` and the copies of the
  Bitext text in the `results/` run files are under the Community Data License Agreement, Sharing, Version 1.0
  (CDLA-Sharing-1.0): see [LICENSES/CDLA-Sharing-1.0.txt](LICENSES/CDLA-Sharing-1.0.txt). Attribution:
  "Bitext - Retail (eCommerce) Tagged Training Dataset for LLM-based Virtual Assistants", (c) Bitext Innovations, 2024,
  <https://huggingface.co/datasets/bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset>, CDLA-Sharing-1.0 (as
  in [NOTICE](NOTICE)). If you share these rows or data derived from them, keep the attribution and the same licence.
- **Public guidance:** 22 FAQ answers summarise Australian Government guidance in VoltMart's own words; each links to
  its source page. Those pages belong to their publishers and are linked, not included.

## AI-assisted development

The code, tests and most of the documentation were generated with Claude Code, Anthropic's AI coding agent, under the
owner's direction: the owner set the goals and requirements and decided what to keep and what to publish. Gemini is
the model inside the app; it was not used to write the code. AI-assisted reviews were also used to find problems,
including the 5 Dec 2026 review behind the [Status](#status) section. Generated code can contain mistakes that tests
do not catch, so review it before you rely on it. [docs/AI_DEVELOPMENT.md](docs/AI_DEVELOPMENT.md) describes how the
project was built.

## Author

Hua Quoc Thinh Ngo
