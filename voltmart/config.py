"""Settings and a tiny .env loader (no python-dotenv dependency).

Rules:
* Real environment variables win over values in `.env`.
* The Gemini key is kept in a private attribute and never appears in repr(),
  logs or API responses. Only `has_gemini_key` is exposed.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

log = logging.getLogger("voltmart")

# Estimated Gemini API prices, USD per 1M tokens: (input, output incl. thinking tokens, cached input). Standard paid tier,
# read from Google's pricing page (ai.google.dev/gemini-api/docs/pricing, which now redirects to
# aistudio.google.com/docs/pricing) on 30 Nov 2026. The 3.6/3.8 Flash rates are introductory until 31 Dec 2026 and the
# page says they double from 1 Jan 2027. These are ESTIMATES for the cost metric only: verify them on the pricing page
# before quoting a cost, and note that the free tier is not billed and explicit-cache storage fees are not included.
# GEMINI_PRICE_IN_PER_M / GEMINI_PRICE_OUT_PER_M / GEMINI_PRICE_CACHED_PER_M override every model (post-audit F5).
GEMINI_PRICES_USD_PER_M: dict[str, tuple[float, float, float]] = {
    "gemini-3.6-flash": (0.75, 3.75, 0.075),
    "gemini-3.8-flash": (0.75, 3.75, 0.075),
    "gemini-3.5-flash-lite": (0.30, 2.50, 0.03),
}
GEMINI_PRICES_CHECKED = "2026-11-30"


def parse_dotenv(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines. Ignores blanks/comments, strips matching quotes."""
    values: dict[str, str] = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return values
    except OSError as exc:  # unreadable file: warn but keep going
        log.warning("Could not read %s (%s)", path, exc.__class__.__name__)
        return values
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:  # inline comment after an unquoted value
            value = value.split(" #", 1)[0].rstrip()
        if key:
            values[key] = value
    return values


def _as_int(value, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _as_float(value, default):
    if value is None or str(value).strip() == "":
        return default
    try:
        return float(str(value).strip())
    except ValueError:
        return default


class Settings:
    """All runtime configuration in one place."""

    def __init__(self, root: Path | None = None, env: dict | None = None, dotenv: bool = True):
        self.root = Path(root or ROOT)
        merged: dict[str, str] = {}
        self.dotenv_path = self.root / ".env"
        self.dotenv_loaded = False
        if dotenv:
            file_values = parse_dotenv(self.dotenv_path)
            self.dotenv_loaded = bool(file_values)
            merged.update(file_values)
        merged.update({k: v for k, v in os.environ.items() if k.startswith(("GEMINI_", "VOLTMART_")) or k in ("PORT", "REPLY_AUDIT")})
        if env:
            merged.update(env)
        self._env = merged
        g = merged.get

        # --- paths ---------------------------------------------------------
        self.data_dir = Path(g("VOLTMART_DATA_DIR") or self.root / "data")
        self.scenarios_path = Path(g("VOLTMART_SCENARIOS") or self.data_dir / "eval" / "test_scenarios.json")
        self.db_path = Path(g("VOLTMART_DB") or self.root / "voltmart.db")
        self.results_dir = Path(g("VOLTMART_RESULTS_DIR") or self.root / "results")
        self.cache_dir = self.results_dir / "_cache"
        self.prompts_dir = Path(g("VOLTMART_PROMPTS_DIR") or self.root / "prompts")
        self.static_dir = self.root / "static"

        # --- server --------------------------------------------------------
        self.host = g("VOLTMART_HOST") or "127.0.0.1"  # not HOST: zsh sets $HOST to the machine name
        self.port = _as_int(g("PORT"), 8000)

        # --- Gemini --------------------------------------------------------
        self.__gemini_api_key = (g("GEMINI_API_KEY") or "").strip()
        self.gemini_model = (g("GEMINI_MODEL") or "gemini-3.6-flash").strip()
        fallbacks = g("GEMINI_FALLBACK_MODELS") or "gemini-3.8-flash,gemini-3.5-flash-lite"
        self.gemini_fallback_models = [m.strip() for m in fallbacks.split(",") if m.strip()]
        self.gemini_rpm = max(1, _as_int(g("GEMINI_RPM"), 10))
        self.gemini_timeout_s = max(5, _as_int(g("GEMINI_TIMEOUT_S"), 45))
        self.gemini_max_retries = max(0, _as_int(g("GEMINI_MAX_RETRIES"), 5))
        # live chat never hangs: total wait cap (s) with at most one retry, then keyword fallback
        self.gemini_interactive_deadline_s = max(3, _as_int(g("GEMINI_INTERACTIVE_DEADLINE_S"), 12))
        self.gemini_api_base = (g("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        # Gemini 3 guidance is to leave temperature at its default; allow an override.
        self.gemini_temperature = _as_float(g("GEMINI_TEMPERATURE"), None)
        # evaluations pin the temperature for reproducibility (recorded in every run file); live chat uses the model default
        self.gemini_eval_temperature = _as_float(g("GEMINI_EVAL_TEMPERATURE"), 0.1)
        # "low" keeps latency down on thinking models; set to "" to omit thinkingConfig.
        self.gemini_thinking_level = (g("GEMINI_THINKING_LEVEL") if g("GEMINI_THINKING_LEVEL") is not None else "low").strip()
        self.gemini_max_output_tokens = _as_int(g("GEMINI_MAX_OUTPUT_TOKENS"), 2048)
        self.gemini_list_models = (g("GEMINI_LIST_MODELS") or "1") not in ("0", "false", "no")
        # structured-output field: JSON Schema by default, legacy OpenAPI-style schema as automatic fallback
        sf = (g("GEMINI_SCHEMA_FIELD") or "responseJsonSchema").strip()
        self.gemini_schema_field = sf if sf in ("responseJsonSchema", "responseSchema") else "responseJsonSchema"
        # Optional USD prices per 1M tokens that override GEMINI_PRICES_USD_PER_M for every model; only used to show an
        # *estimated* cost (thinking tokens at the output rate, cached input at the cached rate).
        self.price_in_per_m = _as_float(g("GEMINI_PRICE_IN_PER_M"), None)
        self.price_out_per_m = _as_float(g("GEMINI_PRICE_OUT_PER_M"), None)
        self.price_cached_per_m = _as_float(g("GEMINI_PRICE_CACHED_PER_M"), None)

        # --- behaviour -------------------------------------------------------
        self.default_engine = (g("VOLTMART_ENGINE") or "gemini").strip()
        self.default_prompt_version = (g("VOLTMART_PROMPT") or "v3").strip()
        self.default_customer_id = (g("VOLTMART_CUSTOMER") or "CUST-0001").strip()
        self.timezone = g("VOLTMART_TZ") or "Australia/Melbourne"
        # Fixed clock for evaluation runs so "open now?" answers and cache keys are reproducible.
        # Default = the data set's reference date (data/*.json "generated" 2026-10-24), Saturday 2 pm in Melbourne.
        self.eval_now = g("VOLTMART_EVAL_NOW") or "2026-10-24T14:00:00+11:00"
        # Optional fixed clock for the live app (demo/testing); empty = real time.
        self.fixed_now = g("VOLTMART_NOW") or ""
        self.latency_slo_ms = _as_int(g("VOLTMART_LATENCY_SLO_MS"), 8000)
        self.max_message_chars = _as_int(g("VOLTMART_MAX_MESSAGE_CHARS"), 1500)
        self.history_turns = _as_int(g("VOLTMART_HISTORY_TURNS"), 6)
        # Reply audit (post-audit F2): "block" (default) replaces a money-action claim with a safe reply plus a review
        # ticket and flags every other hit, as agreed for audit item 2; "strict" also replaces replies with unsupported
        # codes or competitor endorsements with the cited FAQ (opt-in, round 4 fix pass); "flag" only records the hits;
        # "off" skips the audit. VOLTMART_REPLY_AUDIT wins over REPLY_AUDIT.
        ra = (g("VOLTMART_REPLY_AUDIT") or g("REPLY_AUDIT") or "block").strip().lower()
        self.reply_audit = ra if ra in ("block", "strict", "flag", "off") else "block"
        # Source URLs in the model's FAQ context (post-audit F1, round 4 fix pass): "allowed" (default) sends only links the
        # reply guard keeps; "all" restores the pre-F1 context (another retailer's source pages included) for a like-for-like
        # run of a frozen prompt version. The customer path is the same either way.
        su = (g("VOLTMART_MODEL_SOURCE_URLS") or "allowed").strip().lower()
        self.model_source_urls = su if su in ("allowed", "all") else "allowed"

    # The key is deliberately not a public attribute.
    @property
    def has_gemini_key(self) -> bool:
        return bool(self.__gemini_api_key)

    def gemini_key(self) -> str:
        """Return the key for the HTTP header only. Never log the return value."""
        return self.__gemini_api_key

    def candidate_models(self) -> list[str]:
        seen, out = set(), []
        for m in [self.gemini_model, *self.gemini_fallback_models]:
            if m and m not in seen:
                seen.add(m)
                out.append(m)
        return out

    def prices_for(self, model: str | None) -> dict | None:
        """Estimated USD per 1M tokens for `model` ({in, out, cached, source}), or None when no price is known.

        Matches a table entry exactly or with a version suffix ("gemini-3.6-flash-001"), never a different tier
        ("gemini-3.6-flash-lite" is not "gemini-3.6-flash")."""
        name = str(model or "").strip().lower().removeprefix("models/")
        base = None
        for key in sorted(GEMINI_PRICES_USD_PER_M, key=len, reverse=True):
            rest = name[len(key):]
            if name == key or (name.startswith(key + "-") and not rest.startswith("-lite")):
                base = GEMINI_PRICES_USD_PER_M[key]
                break
        overrides = (self.price_in_per_m, self.price_out_per_m, self.price_cached_per_m)
        p_in = overrides[0] if overrides[0] is not None else (base[0] if base else None)
        p_out = overrides[1] if overrides[1] is not None else (base[1] if base else None)
        if p_in is None or p_out is None:
            return None
        p_cached = overrides[2] if overrides[2] is not None else (base[2] if base else p_in)
        source = ("environment override" if any(v is not None for v in overrides) else
                  f"config.GEMINI_PRICES_USD_PER_M (estimate, checked {GEMINI_PRICES_CHECKED})")
        return {"in": p_in, "out": p_out, "cached": p_cached, "source": source}

    def public_summary(self) -> dict:
        return {
            "data_dir": str(self.data_dir),
            "db_path": str(self.db_path),
            "dotenv_loaded": self.dotenv_loaded,
            "gemini_key_present": self.has_gemini_key,
            "gemini_model": self.gemini_model,
            "gemini_fallback_models": self.gemini_fallback_models,
            "gemini_rpm": self.gemini_rpm,
            "default_engine": self.default_engine,
            "default_prompt_version": self.default_prompt_version,
            "reply_audit": self.reply_audit,
            "model_source_urls": self.model_source_urls,
        }

    def __repr__(self) -> str:  # never include the key
        return f"Settings({self.public_summary()!r})"


def setup_logging(level: str | None = None) -> None:
    lvl = getattr(logging, (level or os.environ.get("VOLTMART_LOG", "INFO")).upper(), logging.INFO)
    if not logging.getLogger().handlers:
        logging.basicConfig(level=lvl, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("voltmart").setLevel(lvl)
