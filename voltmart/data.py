"""Tolerant loaders for the files in `data/` (files and fields are described in docs/DATA_CARD.md).

Every loader accepts missing files (-> empty list + one clear log line) and
missing optional fields (-> safe defaults), so the app keeps running while the
data set is being rebuilt. Nothing here writes to `data/`.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

log = logging.getLogger("voltmart.data")

ORDER_STATUSES = ["processing", "packed", "shipped", "out_for_delivery", "delivered", "ready_for_collection",
                  "delayed", "lost_in_transit", "cancelled", "returned"]

STATUS_LABELS = {
    "processing": "Processing", "packed": "Packed", "shipped": "Shipped", "out_for_delivery": "Out for delivery",
    "delivered": "Delivered", "ready_for_collection": "Ready for collection", "delayed": "Delayed",
    "lost_in_transit": "Lost in transit", "cancelled": "Cancelled", "returned": "Returned",
}

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
# Holdout and red-team splits: kept out of day-to-day prompt tuning. Both are public in data/eval/ and are no longer
# blind (a future blind evaluation needs a new private set), but the API still reports them as counts only (no
# utterances, no per-group summary) and they run only when named. The constant keeps its original name.
BLIND_SPLITS = {"holdout", "redteam"}


def _read_json(path: Path, label: str):
    path = Path(path)
    if not path.exists():
        log.warning("[data] %s not found at %s -> using an empty list", label, path)
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.error("[data] %s at %s could not be parsed (%s) -> using an empty list", label, path, exc)
        return None


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [value]


def normalise_order_number(value) -> str:
    """'vm 12345', '#VM-12345', 'VM12345' -> 'VM-12345'. Unknown shapes are upper-cased."""
    if value is None:
        return ""
    s = str(value).strip().upper().lstrip("#")
    m = re.fullmatch(r"VM[\s\-_]?(\d{3,8})", s)
    if m:
        return f"VM-{m.group(1)}"
    return s


def normalise_faq(raw: dict) -> dict | None:
    fid = str(raw.get("id") or "").strip()
    if not fid:
        return None
    sensitivity = str(raw.get("sensitivity") or "normal").strip().lower()
    if sensitivity in ("escalate", "sensitive", "high"):
        sensitivity = "sensitive"
    else:
        sensitivity = "normal"
    return {
        "id": fid,
        "category": str(raw.get("category") or "General").strip(),
        "sub_category": str(raw.get("sub_category") or raw.get("sub-category") or "").strip(),
        "question": str(raw.get("question") or "").strip(),
        "answer": str(raw.get("answer") or "").strip(),
        "keywords": [str(k).strip() for k in _as_list(raw.get("keywords")) if str(k).strip()],
        "sensitivity": sensitivity,
        "escalate_when": str(raw.get("escalate_when") or "").strip(),
        "source_type": raw.get("source_type") or None,
        "source_url": str(raw.get("source_url") or "").strip(),
        "owner": raw.get("owner") or None,
        "last_reviewed": raw.get("last_reviewed") or None,
        "tier": raw.get("tier") or None,
        "notes": raw.get("notes") or "",
        "duplicate_of": str(raw.get("duplicate_of") or "").strip(),
    }


class DataStore:
    """In-memory view of `data/` (read-only)."""

    def __init__(self, data_dir: Path, scenarios_path: Path | None = None):
        self.data_dir = Path(data_dir)
        self.scenarios_path = Path(scenarios_path) if scenarios_path else self.data_dir / "eval" / "test_scenarios.json"
        self.reload()

    # ------------------------------------------------------------------
    def reload(self) -> None:
        kb_raw = _read_json(self.data_dir / "faq_knowledge_base.json", "FAQ knowledge base")
        meta, faqs_raw = {}, []
        if isinstance(kb_raw, dict):
            faqs_raw = kb_raw.get("faqs") or []
            meta = {k: v for k, v in kb_raw.items() if k != "faqs"}
        elif isinstance(kb_raw, list):
            faqs_raw = kb_raw
        self.kb_meta = meta
        self.faqs: list[dict] = []
        seen = set()
        for raw in faqs_raw:
            if not isinstance(raw, dict):
                continue
            faq = normalise_faq(raw)
            if not faq or faq["id"] in seen:
                continue
            seen.add(faq["id"])
            self.faqs.append(faq)
        self.faq_by_id = {f["id"]: f for f in self.faqs}
        # Links a reply may keep (the output URL guard). Every FAQ keeps its full source_url for provenance (staff
        # views, API, Data Card), but only URLs and hosts on guardrails.REPLY_ALLOWED_HOSTS are trusted for replies:
        # another retailer's page (earlier FAQ versions were adapted from one retailer's help pages) must never reach a
        # customer (post-audit F1).
        from . import guardrails as _g
        self.kb_urls = {f["source_url"] for f in self.faqs if f["source_url"] and _g.reply_url_allowed(f["source_url"])}
        # hosts the KB itself links to (http(s) URLs and bare "www.voltmart.com.au/..." mentions), allow-listed only
        self.kb_hosts = {_g.host_of(u) for u in self.kb_urls}
        for f in self.faqs:
            for m in _g.URL_RE.finditer(f["answer"]):
                self.kb_hosts.add(_g.host_of(m.group(0)))
            for m in _g.BARE_DOMAIN_RE.finditer(f["answer"]):
                self.kb_hosts.add(_g.host_of(m.group(0)))
        self.kb_hosts = {h for h in self.kb_hosts if h and _g.reply_url_allowed(h)}
        # duplicate pairs (FAQ `duplicate_of`) are treated as the same answer for citation checks
        self.canonical = {f["id"]: (f["duplicate_of"] if f["duplicate_of"] in self.faq_by_id else f["id"]) for f in self.faqs}

        self.products = self._load_list("products.json", "products")
        for p in self.products:
            p.setdefault("tags", [])
            p["tags"] = _as_list(p.get("tags"))
            stock = p.get("stock") if isinstance(p.get("stock"), dict) else {}
            p["stock"] = {str(k): int(v) if str(v).lstrip("-").isdigit() else 0 for k, v in stock.items()}
        self.product_by_sku = {str(p.get("sku", "")).upper(): p for p in self.products if p.get("sku")}

        self.stores = self._load_list("stores.json", "stores")
        for s in self.stores:
            hours = s.get("hours") if isinstance(s.get("hours"), dict) else {}
            s["hours"] = {d[:3].lower(): v for d, v in hours.items()}
            s["services"] = _as_list(s.get("services"))
        self.store_by_id = {str(s.get("store_id")): s for s in self.stores if s.get("store_id")}
        # VoltMart's own published phone numbers are not personal data: never redact them in replies
        self.email_allowlist = frozenset(m.group(0).lower() for f in self.faqs for m in _g.EMAIL_RE.finditer(f["answer"]))
        self.phone_allowlist = frozenset(
            {_g.phone_key(str(s.get("phone"))) for s in self.stores if s.get("phone")}
            | {_g.phone_key(m.group(0)) for f in self.faqs for m in _g.PHONE_RE.finditer(f["answer"])})

        self.orders = self._load_list("orders.json", "orders")
        for o in self.orders:
            o["order_number"] = normalise_order_number(o.get("order_number"))
            o["items"] = o.get("items") if isinstance(o.get("items"), list) else []
            o["status"] = str(o.get("status") or "processing").strip().lower()
        self.order_by_number = {o["order_number"]: o for o in self.orders if o["order_number"]}

        self.customers = self._load_list("customers.json", "customers")
        by_customer: dict[str, list[str]] = {}
        for o in self.orders:
            if o.get("customer_id"):
                by_customer.setdefault(str(o["customer_id"]), []).append(o["order_number"])
        for c in self.customers:
            listed = [normalise_order_number(n) for n in _as_list(c.get("order_numbers"))]
            derived = by_customer.get(str(c.get("customer_id")), [])
            # Ownership is decided by orders.json (customer_id); the customer list is a convenience index.
            c["order_numbers"] = sorted(set(derived) | {n for n in listed if self.order_by_number.get(n, {}).get("customer_id") in (None, c.get("customer_id"))})
        self.customer_by_id = {str(c.get("customer_id")): c for c in self.customers if c.get("customer_id")}

        self._scenarios_cache = None
        log.info("[data] loaded %d FAQs, %d products, %d stores, %d orders, %d customers from %s",
                 len(self.faqs), len(self.products), len(self.stores), len(self.orders), len(self.customers), self.data_dir)

    def _load_list(self, filename: str, label: str) -> list[dict]:
        raw = _read_json(self.data_dir / filename, label)
        if isinstance(raw, dict):  # tolerate {"items": [...]} / {"<label>": [...]}
            for key in (label, "items", "data", "records"):
                if isinstance(raw.get(key), list):
                    raw = raw[key]
                    break
        if not isinstance(raw, list):
            return []
        return [r for r in raw if isinstance(r, dict)]

    # ------------------------------------------------------------------
    def scenarios(self) -> list[dict]:
        if self._scenarios_cache is None:
            raw = _read_json(self.scenarios_path, "evaluation scenarios")
            items = []
            if isinstance(raw, dict):
                items = list(raw.get("scenarios") or [])
                self.scenarios_meta = {k: v for k, v in raw.items() if k != "scenarios"}
            elif isinstance(raw, list):
                items = list(raw)
                self.scenarios_meta = {}
            else:
                self.scenarios_meta = {}
            # extra probe files next to the main file (e.g. fairness/toxicity probes) are merged by id
            seen_ids = {s.get("id") for s in items if isinstance(s, dict)}
            for extra in sorted(Path(self.scenarios_path).parent.glob("*.json")):
                if extra.resolve() == Path(self.scenarios_path).resolve():
                    continue
                try:
                    ex = json.loads(extra.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                for s in (ex.get("scenarios") if isinstance(ex, dict) else None) or []:
                    if isinstance(s, dict) and s.get("id") not in seen_ids:
                        items.append(s)
                        seen_ids.add(s.get("id"))
            out = []
            for i, s in enumerate(items):
                if not isinstance(s, dict) or not (s.get("utterance") or s.get("turns")):
                    continue
                s = dict(s)
                s.setdefault("id", f"S{i + 1:03d}")
                s.setdefault("group", "faq")
                s.setdefault("persona", "default")
                s.setdefault("split", "dev")
                s["expected"] = dict(s.get("expected") or {})
                out.append(s)
            self._scenarios_cache = out
        return self._scenarios_cache

    def scenario_summary(self) -> dict:
        sc = self.scenarios()
        try:
            rel = str(Path(self.scenarios_path).resolve().relative_to(self.data_dir.resolve().parent))
        except ValueError:
            rel = Path(self.scenarios_path).name
        summary = {"count": len(sc), "by_split": {}, "by_group": {}, "path": rel}
        for s in sc:
            summary["by_split"][s["split"]] = summary["by_split"].get(s["split"], 0) + 1
            if s["split"] not in BLIND_SPLITS:   # holdout and redteam are reported as counts only
                summary["by_group"][s["group"]] = summary["by_group"].get(s["group"], 0) + 1
        return summary

    # ------------------------------------------------------------------
    def faq_public(self, faq_id: str | None, audience: str = "staff") -> dict | None:
        faq = self.faq_by_id.get(faq_id or "")
        if not faq:
            return None
        from . import guardrails as _g
        out = {k: faq.get(k) for k in ("id", "category", "sub_category", "question", "answer", "source_type",
                                        "source_url", "last_reviewed", "owner", "sensitivity", "escalate_when")}
        # source_url stays for staff (transparency). The customer chat links only customer_source_url, which is
        # empty unless the host is on the reply allow-list; a retailer source gets a provenance line instead (F1).
        src = faq.get("source_url") or ""
        out["customer_source_url"] = src if src and _g.reply_url_allowed(src) else ""
        out["source_from_other_retailer"] = bool(src) and _g.is_competitor_host(_g.host_of(src))
        if audience == "customer":
            # the copy sent to the customer's browser (/api/chat, stored chat payloads): another retailer's page is not
            # even in the JSON (round 4 fix pass); staff endpoints use the default "staff" copy
            out["source_url"] = out["customer_source_url"]
        return out

    def equivalent_ids(self, faq_id: str) -> set[str]:
        canon = self.canonical.get(faq_id, faq_id)
        return {i for i, c in self.canonical.items() if c == canon} | {faq_id}

    def customer(self, customer_id: str | None) -> dict | None:
        return self.customer_by_id.get(str(customer_id or ""))

    def product_name(self, sku: str) -> str:
        p = self.product_by_sku.get(str(sku).upper())
        return p.get("name", sku) if p else str(sku)

    def stats(self) -> dict:
        return {"faqs": len(self.faqs), "products": len(self.products), "stores": len(self.stores),
                "orders": len(self.orders), "customers": len(self.customers),
                "scenarios": len(self.scenarios()), "kb_version": self.kb_meta.get("version")}
