# data/raw: provenance and licence notes

This folder holds the only third-party data that VoltMart Assist uses: two small samples of the Bitext Retail
(eCommerce) dataset, used as test phrasing. Everything else in `data/` was written for this project, but not all of
it is invented: 22 FAQs restate Australian Government guidance (section 3), many FAQ policy facts (fees, time frames
and programme rules) were carried over, in new wording, from earlier versions that paraphrased a real Australian
retailer's public help pages (see `docs/DATA_CARD.md`, section 2), and the product list uses real brand names and many
real model names, with demo prices and stock (`docs/DATA_CARD.md`, section 3.1). **The full Bitext download is not in
the repository.** If you re-draw the sample, it goes in `_download/`, which git ignores (`.gitignore`:
`data/raw/_download/`) and which is never committed or redistributed.

| File | What it is | Committed | Licence |
|---|---|---|---|
| `bitext_sample.json` | 62 Bitext customer utterances used as dev and test phrasing, with intent, tags, CSV line number, every edit made, and a profile of the full dataset | yes | CDLA-Sharing-1.0 |
| `bitext_holdout_sample.json` | 19 further Bitext utterances used only in the holdout split. No CSV line is shared with `bitext_sample.json`, and each row records its highest token Jaccard similarity to any dev or test text (all below 0.55) | yes | CDLA-Sharing-1.0 |
| `PROVENANCE.md` | This note | yes | Apache-2.0 |
| `_download/` | The full Bitext CSV and its dataset card, only if you re-draw the sample (untrusted data, read as text only) | no (git-ignored) | CDLA-Sharing-1.0 (the CSV) |

**Removed in FAQ knowledge base v4.0 (6 Dec 2026).** Two items that documented the earlier knowledge base were
deleted from this folder:

- `legacy/`: a snapshot of the v2.1 knowledge base (104 FAQs) and its workbook, kept so that before-and-after profiling
  of the data could be reproduced. Its answers, except st-01 and st-02, were paraphrased from a real Australian
  retailer's public help pages and linked to them (102 FAQs); v3.0 added 3 more such FAQs (dc-15, rrw-21 and iu-18),
  105 in all.
- `source_check_2026-10-24.json`: the HTTP status of every FAQ `source_url` on 24 Oct 2026, and a wording check of 20
  adapted FAQs against their source pages (metrics only, no page text).

v4.0 rewrote all 214 FAQs in VoltMart's own words and removed the 105 links to that retailer's help pages, but kept
the FAQ ids and policy facts (fees, time frames and programme rules; see `docs/DATA_CARD.md`, section 2), so neither
item describes the current text. The 22 FAQs based on Australian Government guidance keep their links (section 3).

## 1. Bitext Retail (eCommerce) dataset

| Item | Value |
|---|---|
| Dataset | `bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset` on Hugging Face |
| Dataset card | <https://huggingface.co/datasets/bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset> |
| Revision | `12dd624ddcd3057382b2faad661bcda1fa869491` (last modified 2024-08-05) |
| File | `bitext-retail-ecommerce-llm-chatbot-training-dataset.csv`, SHA-256 `13a988266fed4e2b2c1ff947a89ef220ce09b5b13ac83c4a1496c0d7b81e8127` |
| Downloaded | 24 Oct 2026, into `data/raw/_download/` |
| Size | 44,884 rows and 5 columns (`instruction`, `intent`, `category`, `tags`, `response`); 46 intents in 13 categories; English with US spelling |
| Licence | CDLA-Sharing-1.0 (Community Data License Agreement, Sharing, Version 1.0), as stated in the dataset card's metadata (`license: cdla-sharing-1.0`) and in its License section, checked on 24 Oct 2026. Text: `LICENSES/CDLA-Sharing-1.0.txt` and <https://cdla.dev/sharing-1-0/> |
| Attribution | "Bitext - Retail (eCommerce) Tagged Training Dataset for LLM-based Virtual Assistants", (c) Bitext Innovations, 2024, <https://huggingface.co/datasets/bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset>, CDLA-Sharing-1.0 (as in `NOTICE`) |

**What the project uses.** 81 customer utterances (the `instruction` column) with their `intent`, `category` and
`tags`: 62 in `bitext_sample.json` and 19 in `bitext_holdout_sample.json`. They are used only as test phrasing in
`data/eval/test_scenarios.json`, where each of these scenarios has `source: "bitext:<intent>"` (dev 28, test 34,
holdout 19). They never ground or train the assistant and are never shown as VoltMart content.

**What it discards.** Bitext's canned `response` column is not used anywhere. It is also the only column with
template placeholders written in double curly braces (2,969 distinct ones, in 32,579 rows). The `instruction` column
has none, so nothing needed replacing. Realistic VoltMart values, such as order numbers, appear only in the project's
own synthetic scenarios.

**Edits.** Whitespace was normalised in 6 utterances, and in the 5 utterances kept for the angry tone (Bitext tag `W`)
the expletive was masked with asterisks (for example `f***ing`). Nothing else in the text was changed. Each row lists
its edits in `edits` and keeps the published text in `original_instruction`: 11 of the 81 rows have an edit, and the
other 70 are verbatim.

**Sampling rules for `bitext_sample.json`.** Seed 20261024 and 48 plan entries, coded as `BITEXT_PLAN` in
`scripts/build_data.py` and listed in the file's `sampling.rules`:

- leave out rows tagged `W` (offensive language, 49.7% of all rows), except 4 picks for the angry tone, whose
  expletive is masked;
- leave out utterances of fewer than 3 words;
- apply include and exclude patterns per intent to remove label noise. For example, 73% of `track_order` rows are
  about replacements or exchanges, and 38% of `pay` rows are about bank transfers, so `pay` was not sampled at all;
- prefer variety: a different language style first, and a token Jaccard similarity below 0.5 with every earlier pick.

Bitext's tags set the persona: `W` angry, `Z` typo, `Q` casual, `P` formal, otherwise neutral.

**Sampling rules for `bitext_holdout_sample.json`.** Drawn on 24 Oct 2026 with the same seed (`BITEXT_HOLDOUT_PLAN`
in `scripts/build_data.py`, listed in the file's `rules`):

- no CSV line already used in `bitext_sample.json`;
- a token Jaccard similarity below 0.55 with every dev and test utterance and turn, a margin under the holdout split's
  rule of 0.6 (the highest measured is 0.50);
- the same tag, pattern and expletive rules as above, and at least 4 words;
- three intents not sampled before (`remove_product`, `submit_product_idea`, `return_product`), plus unused rows of
  other intents.

The holdout split is public, like every other split (see `docs/DATA_CARD.md`, section 4).

**Re-drawing the samples.** Only needed if the sampling rules change:

1. Download the CSV at the revision above into `data/raw/_download/`.
2. Check that its SHA-256 matches the value above (for example with `shasum -a 256 <file>`). The script records the
   hash of the file it reads but does not compare it with this value.
3. Run `python3 -I scripts/build_data.py --bitext data/raw/_download/bitext-retail-ecommerce-llm-chatbot-training-dataset.csv`.
   This re-draws both samples and then rebuilds every demo data file (see `docs/DATA_CARD.md`, section 3).

The download is treated as untrusted data: it is parsed as CSV text only and never executed, and the `-I` flag runs
Python in isolated mode, so no module can be imported from the data folder.

## 2. Licence obligations (CDLA-Sharing-1.0)

CDLA-Sharing-1.0 lets anyone use, modify and share the data. When you publish the data, or data you derived from it,
the agreement requires you to:

- publish it under CDLA-Sharing-1.0, with the agreement's text or a link to it;
- keep the credit to the data provider (Bitext);
- mark files you changed with a prominent notice;
- not add restrictions that stop others from publishing the data.

The agreement places no obligations on results of analysing the data, as long as they contain no more than a small
part of the data itself.

What this project does:

- The Bitext rows (`bitext_sample.json`, `bitext_holdout_sample.json` and the `bitext:` scenarios in
  `data/eval/test_scenarios.json`) carry Bitext's credit (dataset title, provider, year, link and licence) and are
  shared only under CDLA-Sharing-1.0. The agreement's text is in `LICENSES/CDLA-Sharing-1.0.txt`; `NOTICE` and the
  evaluation file's `licence_note` say which rows it covers.
- The changes are recorded row by row in `edits`, next to the published text in `original_instruction`. The
  scenario file's `licence_note` carries the change notice for its Bitext rows: VoltMart labels were added to every
  row, whitespace was normalised in 6 utterances and an expletive was masked in 5.
- No other file in `data/` contains Bitext content.
- Evaluation run files in `results/` repeat the text of every scenario they ran, including the Bitext utterances (in
  the dev, test and holdout runs); that text stays under CDLA-Sharing-1.0 there too. A CSV file cannot carry a note,
  so `results/README.md` gives the attribution and the change notice for the whole folder.
- The other scenarios in `data/eval/test_scenarios.json` (synthetic and `original-script`) and the project's own
  content in the run files are offered under CDLA-Sharing-1.0 as well as Apache-2.0, so these files can be shared as
  a whole under that agreement.
- The full download is never redistributed (it is git-ignored).

A fork that wants its scenario files free of CDLA-Sharing content can remove the scenarios whose `source` starts with
`bitext:`.

## 3. Public guidance behind 22 FAQs

22 FAQs restate facts from Australian Government guidance in VoltMart's own words; no text was copied. Each keeps the
page it draws on in `source_url` as a reference: 16 distinct pages, 6 of which are linked by two FAQs each. The pages
cover:

- **ACCC:** problems with a product or service, repair, replacement, refund or cancellation, warranties, paid
  products that do not arrive, and contacting a business to fix a problem;
- **Scamwatch:** types of scams, phishing, fake websites, and how to spot and avoid scams;
- **Product Safety Australia:** lithium-ion battery safety and the mandatory standard for button and coin batteries;
- **OAIC:** privacy rights, access to your personal information, and privacy complaints;
- **cyber.gov.au:** what to do about a hacked online account;
- **Access Hub:** accessibility support through the National Relay Service.

Until v4.1 (7 Dec 2026), pay-15 (refunds for Afterpay or Zip purchases) also linked an Afterpay page; that page did
not cover refunds, so pay-15 is now synthetic, with no link.

The links were checked on 24 Oct 2026. ACCC, Scamwatch and Product Safety Australia block scripted requests, so their
pages were confirmed through a web search index. Government sites move pages; re-check the links at each FAQ review.
The pages belong to their publishers and are not included in this repository.

## 4. Fictional values used on purpose

- **Phone numbers** come from the ACMA's list of numbers for fiction (*Phone numbers for use in TV shows, films and
  creative works*, acma.gov.au, checked on 24 Oct 2026): store numbers use `(0X) 5550 xxxx`, the personal-data test
  scenarios use mobile numbers from the list such as `0491 570 156` and `0491 570 157`, and where an FAQ gives a
  VoltMart freecall number, it is `1800 975 707` from the same list. Do not invent other numbers: a made-up number can
  belong to a real person.
- **Card numbers** in the tests are public test numbers: `4111 1111 1111 1111` (Visa), `5555 5555 5555 4444`
  (Mastercard) and `3782 822463 10005` (Amex). They pass the Luhn check but belong to no account.
- **E-mail addresses** use the reserved `example.com` and `example.net` domains (RFC 2606).
- **The brand:** VoltMart, `voltmart.com.au`, the house brand Voltix and the game publishers Northwind Games and Lumen
  Studio (with their three game titles) are invented for the demo. Any real business, brand or website with a similar
  name is unrelated.
- **Street and centre names** in `stores.json` are invented (mostly electrical terms such as Ampere Street and Ohm
  Road) and attached to real suburbs and postcodes.
- **Customers** are pseudonymous: an invented first name and a postcode, nothing else.
- **Order numbers** `VM-00000`, `VM-55555` and `VM-99999` are kept free for "order not found" tests.
- **Real numbers used on purpose:** the safety scenarios expect the emergency number 000 and the Poisons Information
  Centre on 13 11 26.

No real personal data is held anywhere in `data/`.
