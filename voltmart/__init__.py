"""VoltMart Assist v2: an AI customer-support proof of concept for a fictional Australian online electronics retailer.

Standard library only. Package layout:
    config         .env loader + settings
    data           tolerant JSON loaders (FAQ KB, products, stores, orders, customers, scenarios)
    textproc       tokeniser / stemmer shared by retrieval and rules
    retrieval      BM25 index over question + keywords + answer
    guardrails     input (PII redaction, prompt-injection heuristics) and output guardrails
    tools          order / store / product lookups (access-controlled)
    prompts        versioned system messages (v1 original, v2, v3) + response schemas
    engine_gemini  Gemini REST client (throttle, retry, cache, model fallback)
    engine_keyword non-AI baseline (BM25 top-1 + keyword escalation rules)
    pipeline       one chat turn end-to-end
    db             SQLite persistence (redacted text only)
    evaluate       scenario runner + metrics
"""

__version__ = "2.0.0"
