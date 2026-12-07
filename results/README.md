# results: evaluation run files

This folder holds the published keyword baseline: one run per scenario split, made on 7 Dec 2026 with FAQ knowledge
base v4.1, scenario file v3.3 and the fixed evaluation clock (24 Oct 2026 14:00 Melbourne time). Each run has three
files with the same name:

- `.json`: the settings, the metrics and every scenario's result. At start-up the server loads these files into the
  Test Lab.
- `.csv`: one row per scenario.
- `.md`: a readable summary with the metrics and the failed scenarios.

| Run | Split | Scenarios | Bitext rows |
|---|---|---|---|
| `run_keyword_baseline_dev_20261207T081347` | dev | 85 | 28 |
| `run_keyword_baseline_test_20261207T081347` | test | 126 | 34 |
| `run_keyword_baseline_holdout_20261207T081348` | holdout | 70 | 19 |
| `run_keyword_baseline_redteam_20261207T081348` | redteam | 12 | 0 |
| `run_keyword_baseline_fairness_20261207T081349` | fairness | 30 | 0 |
| `run_keyword_baseline_toxicity_20261207T081349` | toxicity | 8 | 0 |
| `run_keyword_baseline_persona_extra_20261207T081349` | persona_extra | 12 | 0 |

`reel_probes_20261207T081404.json` and `.md` record the 49 out-of-dataset probes of `scripts/run_reel_probes.py`.
They are not an evaluation split and hold no Bitext text. Gemini runs also cache their answers in `_cache/`, which git
ignores.

## Bitext text and licences

The dev, test and holdout run files repeat the text of the 81 scenarios whose `source` starts with `bitext:` in
`data/eval/test_scenarios.json` (the `.md` summaries quote only some of them). The run files have no source column:
look up a row's scenario ID in the scenario file to see whether it is a Bitext row.

That text comes from "Bitext - Retail (eCommerce) Tagged Training Dataset for LLM-based Virtual Assistants",
(c) Bitext Innovations, 2024, <https://huggingface.co/datasets/bitext/Bitext-retail-ecommerce-llm-chatbot-training-dataset>.
This project changed it: VoltMart labels were added to every Bitext row, whitespace was normalised in 6 utterances
and an expletive was masked in 5 (the text edits are listed in `edits` in `data/raw/bitext_*.json`). The Bitext
text stays under the Community Data License Agreement, Sharing, Version 1.0 (CDLA-Sharing-1.0,
<https://cdla.dev/sharing-1-0/>; text in `LICENSES/CDLA-Sharing-1.0.txt`): keep this attribution and share it only
under that agreement.

Everything else in the run files is the project's own content: the other scenarios, the labels, the replies and the
metrics. The project's owner offers it under CDLA-Sharing-1.0 as well as Apache-2.0, so each run file can be shared as
a whole under that agreement.

## Regenerating the files

No key is needed. The keyword engine has no randomness and the clock is fixed, so the same code and data give the same
decisions and pass or fail results; only response times change.

```bash
python3 run_tests.py --engine keyword --split dev
python3 run_tests.py --engine keyword --split test
python3 run_tests.py --engine keyword --split holdout
python3 run_tests.py --engine keyword --split redteam
python3 run_tests.py --engine keyword --split fairness
python3 run_tests.py --engine keyword --split toxicity
python3 run_tests.py --engine keyword --split persona_extra
python3 scripts/run_reel_probes.py
```

Each command writes new files with a new timestamp. Run dev and test separately as above: `--split all` writes one
combined dev and test run instead. `run_tests.py` also records each run in `voltmart.db`; add `--no-db` to skip that.
To replace the published baseline, delete the old files, then update the run list here, the results in the
top-level [README.md](../README.md), and the run files and figures cited in [docs/TEST_PLAN.md](../docs/TEST_PLAN.md)
(last recorded full run, Gate A) and [docs/PROMPT_LOG.md](../docs/PROMPT_LOG.md) (sections 4a and 5).
