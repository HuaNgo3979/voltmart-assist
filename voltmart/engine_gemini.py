"""Gemini REST engine (urllib only).

* POST {base}/models/{model}:generateContent with the key in the `x-goog-api-key`
  header (never in the URL, never logged, never sent to the browser).
* Structured output: generationConfig.responseMimeType=application/json + `responseJsonSchema`
  (standard JSON Schema — Google's API reference marks the older OpenAPI-style `responseSchema` as
  deprecated). If a model/API version rejects `responseJsonSchema` with a 400 "unknown field" error,
  the client automatically retries with `responseSchema` and remembers that per model.
* ListModels at start-up picks the first available of GEMINI_MODEL + fallbacks; a 404 at
  call time moves on to the next candidate. Never hard-fails: if Gemini is unusable the
  pipeline falls back to the keyword engine and says so in the UI.
* Client-side throttle to GEMINI_RPM, retries on 429/5xx/timeouts with exponential
  backoff (honours Retry-After / RetryInfo), per-request timeout.
* Optional response cache (evaluation runs) under results/_cache/, keyed by a SHA-256 of
  (model, prompt version, system instruction, contents, generation config). Inputs are
  already redacted, so the cache never holds raw PII.
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("voltmart.gemini")

RETRYABLE = {408, 429, 500, 502, 503, 504}


def to_json_schema(schema):
    """Convert the Gemini OpenAPI-subset schema used in prompts/*.md to standard JSON Schema.

    OBJECT/STRING/... -> object/string/...; `nullable` -> type union with "null";
    `propertyOrdering` is dropped (JSON Schema keeps the order of `properties`)."""
    if isinstance(schema, list):
        return [to_json_schema(s) for s in schema]
    if not isinstance(schema, dict):
        return schema
    out = {}
    for k, v in schema.items():
        if k == "propertyOrdering":
            continue
        if k == "type" and isinstance(v, str):
            out["type"] = v.lower()
        elif k == "properties" and isinstance(v, dict):
            out["properties"] = {name: to_json_schema(p) for name, p in v.items()}
        elif k == "items":
            out["items"] = to_json_schema(v)
        elif k == "nullable":
            continue
        else:
            out[k] = v
    if schema.get("nullable") and isinstance(out.get("type"), str):
        out["type"] = [out["type"], "null"]
    return out


def _unknown_field_error(message: str) -> bool:
    """True only when the 400 is about the responseJsonSchema field itself (QA round 1, m8)."""
    m = message.lower()
    return "responsejsonschema" in m or "response_json_schema" in m


_VERSION_RE = re.compile(r"(\d+(?:\.\d+)*)")


def _model_rank(name: str) -> tuple:
    """Prefer GA flash models over preview/experimental/lite, then the highest version number."""
    n = name.lower()
    unstable = any(t in n for t in ("preview", "exp", "experimental"))
    lite = "lite" in n
    m = _VERSION_RE.search(n.replace("gemini-", ""))
    version = tuple(int(x) for x in m.group(1).split(".")) if m else (0,)
    return (not unstable, not lite, version)


class GeminiError(Exception):
    def __init__(self, message: str, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class RateLimiter:
    """Spaces calls at least 60/rpm seconds apart (shared across threads)."""

    def __init__(self, rpm: int):
        self.interval = 60.0 / max(1, rpm)
        self._lock = threading.Lock()
        self._next = 0.0

    def peek(self) -> float:
        with self._lock:
            return max(0.0, self._next - time.monotonic())

    def wait(self) -> float:
        with self._lock:
            now = time.monotonic()
            delay = max(0.0, self._next - now)
            self._next = max(now, self._next) + self.interval
        if delay:
            time.sleep(delay)
        return delay


@dataclass
class GenResult:
    text: str
    model: str
    tokens_in: int | None = None         # usageMetadata.promptTokenCount (includes any cached tokens)
    tokens_out: int | None = None        # candidatesTokenCount (the visible answer)
    tokens_thought: int | None = None    # thoughtsTokenCount (billed at the output rate); 0 when absent
    tokens_cached: int | None = None     # cachedContentTokenCount (part of tokens_in, billed at the cached rate); 0 when absent
    finish_reason: str | None = None
    latency_ms: int = 0
    cached: bool = False
    attempts: int = 1
    raw_usage: dict = field(default_factory=dict)
    schema_field: str = ""


class GeminiClient:
    def __init__(self, settings, sleep=time.sleep):
        self.s = settings
        self.limiter = RateLimiter(settings.gemini_rpm)
        self._sleep = sleep
        self.available_models: list[str] = []
        self.active_model: str | None = None
        self.status = "no_key" if not settings.has_gemini_key else "unchecked"
        self.status_detail = ""
        self._thinking_ok: dict[str, bool] = {}
        # which structured-output field each model accepts: "responseJsonSchema" (default) or "responseSchema"
        self.schema_field: dict[str, str] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ http
    def _request(self, method: str, url: str, body: dict | None = None, timeout: int | None = None) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("x-goog-api-key", self.s.gemini_key())
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.s.gemini_timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            detail = ""
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                payload = json.loads(exc.read().decode("utf-8") or "{}")
                err = payload.get("error", {})
                detail = err.get("message", "")[:300]
                for d in err.get("details", []) or []:
                    if "retryDelay" in d:
                        retry_after = str(d["retryDelay"]).rstrip("s")
            except (ValueError, OSError):
                pass
            finally:
                exc.close()
            e = GeminiError(f"HTTP {exc.code}: {detail}", status=exc.code, retryable=exc.code in RETRYABLE)
            e.retry_after = retry_after  # type: ignore[attr-defined]
            raise e from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            raise GeminiError(f"network: {exc.__class__.__name__}: {getattr(exc, 'reason', exc)}", retryable=True) from None

    # ------------------------------------------------------------------ models
    def list_models(self) -> list[str]:
        names: list[str] = []
        token = ""
        for _ in range(10):
            url = f"{self.s.gemini_api_base}/models?pageSize=1000" + (f"&pageToken={token}" if token else "")
            payload = self._request("GET", url, timeout=20)
            for m in payload.get("models", []) or []:
                if "generateContent" in (m.get("supportedGenerationMethods") or ["generateContent"]):
                    names.append(str(m.get("name", "")).removeprefix("models/"))
            token = payload.get("nextPageToken") or ""
            if not token:
                break
        return names

    def init_models(self) -> None:
        """Choose the active model. Safe to call repeatedly; never raises."""
        if not self.s.has_gemini_key:
            self.status, self.status_detail = "no_key", "Gemini key not set — keyword engine will answer"
            return
        candidates = self.s.candidate_models()
        if not self.s.gemini_list_models:
            self.active_model, self.status = candidates[0], "ok"
            self.status_detail = "ListModels skipped"
            return
        try:
            names = self.list_models()
        except GeminiError as exc:
            if exc.status in (400, 401, 403):
                self.status, self.status_detail = "auth_failed", f"ListModels rejected the key ({exc.status})"
                self.active_model = None
                log.error("[gemini] ListModels rejected the API key (HTTP %s)", exc.status)
                return
            self.active_model, self.status = candidates[0], "ok"
            self.status_detail = f"ListModels unavailable ({exc}); trying {candidates[0]}"
            log.warning("[gemini] %s", self.status_detail)
            return
        self.available_models = [c for c in candidates if c in names]
        if self.available_models:
            self.active_model = self.available_models[0]
            self.status, self.status_detail = "ok", f"using {self.active_model}"
        else:
            flash = [n for n in names if n.startswith("gemini") and "flash" in n and "image" not in n and "tts" not in n]
            if flash:
                self.active_model = sorted(flash, key=_model_rank)[-1]
                self.status = "ok"
                self.status_detail = f"none of {candidates} listed; using {self.active_model}"
                log.warning("[gemini] %s", self.status_detail)
            else:
                self.active_model, self.status = candidates[0], "ok"
                self.status_detail = f"no flash model listed; trying {candidates[0]}"
        log.info("[gemini] model selection: %s", self.status_detail)

    @property
    def available(self) -> bool:
        return self.s.has_gemini_key and self.status == "ok" and bool(self.active_model)

    # ------------------------------------------------------------------ generate
    def _gen_config(self, model: str, schema: dict, temperature: float | None = None) -> dict:
        field_name = self.schema_field.get(model, self.s.gemini_schema_field)
        cfg: dict = {"responseMimeType": "application/json",
                     field_name: to_json_schema(schema) if field_name == "responseJsonSchema" else schema,
                     "maxOutputTokens": self.s.gemini_max_output_tokens}
        temp = temperature if temperature is not None else self.s.gemini_temperature
        if temp is not None:
            cfg["temperature"] = temp
        if self.s.gemini_thinking_level and self._thinking_ok.get(model, True):
            cfg["thinkingConfig"] = {"thinkingLevel": self.s.gemini_thinking_level}
        return cfg

    @staticmethod
    def cache_key(model: str, prompt_version: str, system: str, contents: list, gen_cfg: dict) -> str:
        blob = json.dumps({"model": model, "prompt_version": prompt_version, "system": system, "contents": contents,
                           "gen": gen_cfg}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def generation_settings(self, model: str | None = None, temperature: float | None = None) -> dict:
        """What is actually sent (recorded in every results file and test_runs row)."""
        m = model or self.active_model
        temp = temperature if temperature is not None else self.s.gemini_temperature
        return {"model": m, "temperature": temp, "temperature_note": "model default" if temp is None else "pinned",
                "top_p": None, "top_p_note": "model default", "max_output_tokens": self.s.gemini_max_output_tokens,
                "thinking_level": self.s.gemini_thinking_level if (self.s.gemini_thinking_level and self._thinking_ok.get(m, True)) else None,
                "schema_field": self.schema_field.get(m, self.s.gemini_schema_field), "response_mime_type": "application/json",
                "rpm": self.s.gemini_rpm, "timeout_s": self.s.gemini_timeout_s, "max_retries": self.s.gemini_max_retries,
                "interactive_deadline_s": self.s.gemini_interactive_deadline_s, "api_base_is_default": self.s.gemini_api_base.startswith("https://generativelanguage.googleapis.com")}

    def generate(self, system: str, contents: list, schema: dict, prompt_version: str,
                 use_cache: bool = False, cache_dir: Path | None = None, interactive: bool = False,
                 temperature: float | None = None) -> GenResult:
        """interactive=True (live chat): at most 1 retry and a ~12 s total deadline, then the caller falls back."""
        if not self.s.has_gemini_key:
            raise GeminiError("no API key configured")
        if self.status == "unchecked":
            self.init_models()
        if not self.available:
            raise GeminiError(f"Gemini unavailable: {self.status_detail}")
        models = [self.active_model]
        models += [m for m in self.available_models if m not in models]          # listed by ListModels first
        models += [m for m in self.s.candidate_models() if m not in models]      # then unlisted candidates
        last: GeminiError | None = None
        deadline = time.monotonic() + self.s.gemini_interactive_deadline_s if interactive else None
        for model in models:
            try:
                res = self._generate_one(model, system, contents, schema, prompt_version, use_cache, cache_dir, deadline, temperature)
                if model != self.active_model:
                    with self._lock:
                        self.active_model = model
                        self.status_detail = f"using {model} (fallback after 404)"
                return res
            except GeminiError as exc:
                last = exc
                if exc.status == 404:
                    log.warning("[gemini] model %s not found, trying next candidate", model)
                    with self._lock:
                        if model in self.available_models:
                            self.available_models.remove(model)
                    continue
                raise
        raise last or GeminiError("no model available")

    def _generate_one(self, model, system, contents, schema, prompt_version, use_cache, cache_dir, deadline=None,
                      temperature=None) -> GenResult:
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                "generationConfig": self._gen_config(model, schema, temperature)}
        key = None
        if use_cache and cache_dir:
            key = self.cache_key(model, prompt_version, system, contents, body["generationConfig"])
            path = Path(cache_dir) / f"{key}.json"
            if path.exists():
                try:
                    hit = json.loads(path.read_text(encoding="utf-8"))
                    res = self._parse(hit["response"], model)
                    res.latency_ms = int(hit.get("latency_ms", 0))
                    res.cached = True
                    return res
                except (ValueError, KeyError, GeminiError):
                    pass
        url = f"{self.s.gemini_api_base}/models/{model}:generateContent"
        max_retries = min(1, self.s.gemini_max_retries) if deadline else self.s.gemini_max_retries
        attempt = 0
        while True:
            attempt += 1
            timeout = self.s.gemini_timeout_s
            if deadline:
                remaining = deadline - time.monotonic()
                if remaining <= 1 or self.limiter.peek() > remaining - 1:
                    raise GeminiError("live-chat deadline reached before Gemini answered", retryable=False)
                timeout = max(2, min(timeout, int(remaining - self.limiter.peek())))
            self.limiter.wait()
            t0 = time.perf_counter()
            try:
                payload = self._request("POST", url, body, timeout=timeout)
            except GeminiError as exc:
                msg = str(exc).lower()
                gc = body["generationConfig"]
                # handle the thinking error first: it must not flip the schema field (QA m8)
                if exc.status == 400 and "thinking" in msg and "thinkingConfig" in gc:
                    log.info("[gemini] %s rejected thinkingConfig; retrying without it", model)
                    self._thinking_ok[model] = False
                    gc.pop("thinkingConfig", None)
                    continue
                if exc.status == 400 and "responseJsonSchema" in gc and _unknown_field_error(msg):
                    log.info("[gemini] %s rejected responseJsonSchema; retrying with responseSchema", model)
                    self.schema_field[model] = "responseSchema"
                    gc.pop("responseJsonSchema")
                    gc["responseSchema"] = schema
                    continue
                if exc.retryable and attempt <= max_retries:
                    delay = self._backoff(attempt, getattr(exc, "retry_after", None))
                    if deadline and time.monotonic() + delay > deadline - 1:
                        raise GeminiError(f"live-chat deadline: {str(exc)[:80]}", status=exc.status, retryable=False) from None
                    log.warning("[gemini] %s (attempt %d) — retrying in %.1fs", str(exc)[:120], attempt, delay)
                    self._sleep(delay)
                    continue
                raise
            latency = int((time.perf_counter() - t0) * 1000)
            res = self._parse(payload, model)
            res.latency_ms = latency
            res.attempts = attempt
            res.schema_field = "responseJsonSchema" if "responseJsonSchema" in body["generationConfig"] else "responseSchema"
            self.schema_field.setdefault(model, res.schema_field)
            if key and cache_dir:
                try:
                    Path(cache_dir).mkdir(parents=True, exist_ok=True)
                    (Path(cache_dir) / f"{key}.json").write_text(json.dumps(
                        {"model": model, "prompt_version": prompt_version, "latency_ms": latency,
                         "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "response": payload}, ensure_ascii=False), encoding="utf-8")
                except OSError as exc:
                    log.warning("[gemini] could not write cache: %s", exc)
            return res

    @staticmethod
    def _backoff(attempt: int, retry_after) -> float:
        if retry_after:
            try:
                return min(90.0, float(re.sub(r"[^0-9.]", "", str(retry_after))) + random.uniform(0, 1))
            except ValueError:
                pass
        return min(60.0, 2.0 ** attempt) + random.uniform(0, 1)

    @staticmethod
    def _parse(payload: dict, model: str) -> GenResult:
        cands = payload.get("candidates") or []
        usage = payload.get("usageMetadata") or {}
        if not cands:
            block = (payload.get("promptFeedback") or {}).get("blockReason")
            raise GeminiError(f"no candidates returned{f' (blocked: {block})' if block else ''}")
        cand = cands[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        # Cost metrics (post-audit F5): the API omits cachedContentTokenCount when nothing was served from a cache and
        # thoughtsTokenCount when the model did not think, so a missing count is 0 whenever usageMetadata is present.
        return GenResult(text=text, model=payload.get("modelVersion") or model,
                         tokens_in=usage.get("promptTokenCount"), tokens_out=usage.get("candidatesTokenCount"),
                         tokens_thought=_count(usage, "thoughtsTokenCount"), tokens_cached=_count(usage, "cachedContentTokenCount"),
                         finish_reason=cand.get("finishReason"), raw_usage=usage)


def _count(usage: dict, key: str) -> int | None:
    """A usageMetadata token count: missing -> 0 when usage was reported at all, None when it was not."""
    if not usage:
        return None
    try:
        return int(usage.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def parse_json_reply(text: str):
    """Parse the model's JSON text; tolerate code fences or leading prose."""
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    try:
        return json.loads(t)
    except ValueError:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                return None
    return None
