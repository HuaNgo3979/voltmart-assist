# Contributing to VoltMart Assist

Thank you for your interest. VoltMart Assist is a personal open-source project and a proof of concept, so small,
focused changes are the easiest to review.

## Before you start

- For a bug fix or a small improvement, a pull request is fine.
- For a new feature or a larger change, open an issue first so the approach can be agreed. The roadmap in
  [README.md](README.md#roadmap) lists the planned work.
- For a security problem, do not open a public issue: follow [SECURITY.md](SECURITY.md).

## Set up

- Python 3.10 or newer. The app needs nothing else.
- Optional: a Gemini API key in `.env` (copy `.env.example`). You do not need one for the unit tests or the keyword
  baseline.
- Only the data and figure tools in `scripts/` need extra packages: `openpyxl` for `convert.py` and the data build,
  `matplotlib` for the figures. Install them only if you work on data or figures:
  ```bash
  python3 -m pip install openpyxl matplotlib
  ```

## Run the unit tests

```bash
python3 -m unittest discover -s tests
```

Most tests use the fixtures in `tests/fixtures/`; a few also read the demo data in `data/` (listed in
[docs/TEST_PLAN.md](docs/TEST_PLAN.md)). The tests need no key and no network, and must all pass before you open a pull
request.

## Run the keyword baseline

```bash
python3 run_tests.py --engine keyword --split all       # dev + test in one combined run
python3 run_tests.py --engine keyword --split holdout   # runs only when named
python3 run_tests.py --engine keyword --split redteam   # runs only when named
```

Run it when you change retrieval, guardrails, lookups, the keyword engine, the pipeline or the data, and say in your
pull request what changed. To compare a run with an earlier one:

```bash
python3 run_tests.py --compare results/<earlier run>.json results/<new run>.json
```

Each run writes files to `results/` and records the run in `voltmart.db`; add `--no-db` to skip the database. Do not
commit your local run files unless the pull request is meant to update the published baseline; if it is, say so and
follow "Regenerating the files" in [results/README.md](results/README.md#regenerating-the-files), which runs each split
separately.

With a Gemini key you can also run `--engine gemini --prompt v3`. Tune prompts and rules on the dev split only, and
use test, holdout and redteam to measure, not to tune.

## Coding style

- **Standard library only for the app.** `server.py`, `run_tests.py`, `voltmart/` and `static/` must not import
  third-party packages or load anything from a CDN or an external font service. Tools in `scripts/` may use `openpyxl`
  or `matplotlib`, but the app must never depend on them.
- Target Python 3.10 or newer. Start modules with `from __future__ import annotations`, add type hints to public
  functions, and follow the style of the file you are editing.
- Every bug fix or change in behaviour comes with a unit test. Tests must not need a key or network access: use the
  fixtures and the local fake Gemini server in `tests/`.
- Keep the safety rules intact:
  - the personal data the guardrails recognise (cards, e-mail addresses, Australian phone numbers, passwords, and
    passport, driver licence, Medicare and tax file numbers) is redacted before search, the model and the database;
  - the safety net can add a handover but never remove one;
  - a prompt-injection flag never cancels a handover;
  - lookups stay read-only, and no tool can change an order or move money.
- Keep the front end plain HTML, CSS and JavaScript with no inline scripts: the Content Security Policy blocks them.

## Writing style for docs

- Plain English that a business owner can follow, with no hype words.
- No em dashes or en dashes as punctuation: use a colon, a comma, a semicolon or a new sentence. Write ranges with a
  plain hyphen (3-6).
- Write "~" for approximate values, never the approx-equals sign. No emojis.

## Changing the FAQs

The editable source of truth is `data/faq_dataset_template.xlsx`. Edit the workbook, then run:

```bash
python3 scripts/convert.py           # check the workbook and write data/faq_knowledge_base.json
python3 scripts/convert.py --check   # check only, write nothing
```

- Do not edit `data/faq_knowledge_base.json` by hand: it is regenerated from the workbook. Commit the workbook and the
  JSON together.
- Never reuse or renumber an FAQ ID. Scenarios, stored chats and tickets refer to FAQs by ID, so the converter stops if
  an existing ID disappears from the workbook.
- Write answers in your own words. Do not copy text from other businesses' websites.
- Use fictional values only: email addresses on reserved example domains, phone numbers from ranges reserved for
  fiction, and public test card numbers.
- Before you commit the workbook, check that its document properties (author, last modified by) do not contain
  personal names.

## Data and licences

- The Bitext rows (`data/raw/bitext_sample.json`, `data/raw/bitext_holdout_sample.json`, the scenarios whose source
  starts with `bitext:` and the copies of their text in the `results/` run files) stay under CDLA-Sharing-1.0. Keep
  their attribution.
- Do not add third-party data unless its licence allows it. Record its source and licence in
  [docs/DATA_CARD.md](docs/DATA_CARD.md) and, if it needs attribution, in [NOTICE](NOTICE).
- No real personal data anywhere: not in data files, tests, issues, pull requests or screenshots.

## Never commit

- `.env`, or any other file that holds a key or a password.
- SQLite databases such as `voltmart.db` (`*.db`) and their `-wal`, `-shm` and `-journal` files.
- `results/_cache/` (cached Gemini answers) and `data/raw/_download/` (the full third-party download).
- `.claude/` (local Claude Code settings, which can hold permissions or tokens).

`.gitignore` already covers `.env` and `.env.*` (except `.env.example`), `*.db` and the other database files above,
`results/_cache/`, `data/raw/_download/` and `.claude/`. A key or password in a file with any other name is not
ignored, so check `git status` before every commit.

## Proposing a change

1. Fork the repository and create a branch for your change.
2. Make the change, add or update tests, and update the docs it affects (`README.md`, `docs/`).
3. Run the unit tests, and the keyword baseline if behaviour changed.
4. Open a pull request that says what changed, why, how you tested it, and any change in the baseline results.
5. Keep one topic per pull request.

If you used an AI coding tool, say so in the pull request and check the result yourself: you are responsible for what
you submit. This project itself was built with an AI coding agent (see
[docs/AI_DEVELOPMENT.md](docs/AI_DEVELOPMENT.md)).

## Licence of contributions

By contributing, you agree that your contribution is licensed under the Apache License 2.0, the same licence as the
project (see [LICENSE](LICENSE)), except changes to the Bitext rows (`data/raw/bitext_sample.json`,
`data/raw/bitext_holdout_sample.json`, the scenarios whose source starts with `bitext:` and the copies of their text
in the `results/` run files), which you contribute under CDLA-Sharing-1.0. Your other changes to
`data/eval/test_scenarios.json` and to the run files in `results/` are licensed under both Apache-2.0 and
CDLA-Sharing-1.0, so that those files can still be shared as a whole under that agreement.
