"""Shared test helpers: fixture-backed settings so tests never depend on data/ or .env."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from voltmart.config import Settings  # noqa: E402
import logging  # noqa: E402

logging.getLogger("voltmart").setLevel(logging.ERROR)   # keep test output readable

EVAL_NOW = "2026-10-21T14:00:00+11:00"   # a Wednesday, 2 pm in Melbourne

# A FAQ adapted from another retailer's help page, for the post-audit F1 provenance tests. Since knowledge base v4.0
# (6 Dec 2026) no FAQ in data/ cites one, so the tests simulate it on a reserved example domain (RFC 2606).
SIMULATED_RETAILER_HOST = "otherstore.example"
SIMULATED_RETAILER_URL = f"https://www.{SIMULATED_RETAILER_HOST}/help/example-page"


def simulate_retailer_host(case, host: str = SIMULATED_RETAILER_HOST) -> None:
    """Treat `host` (default SIMULATED_RETAILER_HOST) as another retailer's host (guardrails.COMPETITOR_HOSTS) until
    `case` ends."""
    from voltmart import guardrails
    case.addCleanup(setattr, guardrails, "COMPETITOR_HOSTS", guardrails.COMPETITOR_HOSTS)
    guardrails.COMPETITOR_HOSTS = guardrails.COMPETITOR_HOSTS | {host}


def fixture_settings(tmpdir: str | Path | None = None, **extra) -> Settings:
    tmp = Path(tmpdir or tempfile.mkdtemp(prefix="va-test-"))
    env = {
        "VOLTMART_DATA_DIR": str(FIXTURES),
        "VOLTMART_SCENARIOS": str(FIXTURES / "eval" / "test_scenarios.json"),
        "VOLTMART_DB": str(tmp / "test.db"),
        "VOLTMART_RESULTS_DIR": str(tmp / "results"),
        "VOLTMART_EVAL_NOW": EVAL_NOW,
        "VOLTMART_NOW": EVAL_NOW,
        "VOLTMART_ENGINE": "keyword",
        "GEMINI_API_KEY": "",
        "GEMINI_LIST_MODELS": "1",
    }
    env.update({k: str(v) for k, v in extra.items()})
    return Settings(root=ROOT, env=env, dotenv=False)
