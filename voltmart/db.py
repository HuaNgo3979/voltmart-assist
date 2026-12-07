"""SQLite persistence (overview in docs/ARCHITECTURE.md). Only REDACTED text is ever written.

Tables: sessions, messages, tickets, feedback, knowledge_gaps, test_runs, test_results, audit_log.
One shared connection guarded by a re-entrant lock (ThreadingHTTPServer + eval threads).
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import guardrails, policy

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    customer_id TEXT,
    started_at TEXT NOT NULL,
    last_active_at TEXT NOT NULL,
    engine TEXT,
    prompt_version TEXT,
    message_count INTEGER DEFAULT 0,
    csat INTEGER,
    ended_at TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL CHECK (role IN ('user','assistant')),
    text_redacted TEXT NOT NULL,
    created_at TEXT NOT NULL,
    engine TEXT, model TEXT, prompt_version TEXT,
    cited_faq_id TEXT, retrieved_ids TEXT,
    in_scope INTEGER, escalate INTEGER, escalation_reason TEXT,
    action TEXT, order_number TEXT, ticket_id TEXT,
    pii_types TEXT, injection_flag INTEGER, safety_net INTEGER,
    latency_ms INTEGER, tokens_in INTEGER, tokens_out INTEGER, confidence REAL,
    payload_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_messages_session ON messages(session_id, id);
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    customer_id TEXT,
    message_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','resolved')),
    priority TEXT NOT NULL DEFAULT 'normal',
    reason TEXT, reason_code TEXT,
    order_number TEXT, cited_faq_id TEXT,
    summary TEXT, suggested_next_step TEXT,
    assignee TEXT, staff_note TEXT,
    sla_due_at TEXT,
    first_response_at TEXT, resolved_at TEXT,
    engine TEXT, safety_net INTEGER DEFAULT 0,
    flags_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_tickets_status ON tickets(status, created_at);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT, message_id INTEGER,
    csat INTEGER NOT NULL CHECK (csat BETWEEN 1 AND 5),
    comment TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_gaps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT, message_id INTEGER,
    question_redacted TEXT NOT NULL,
    reason TEXT, top_faq_id TEXT, top_score REAL,
    engine TEXT,
    created_at TEXT NOT NULL,
    status TEXT DEFAULT 'new'
);
CREATE TABLE IF NOT EXISTS test_runs (
    id TEXT PRIMARY KEY,
    engine TEXT, prompt_version TEXT, split TEXT, grp TEXT, model TEXT,
    status TEXT, started_at TEXT, finished_at TEXT,
    total INTEGER DEFAULT 0, completed INTEGER DEFAULT 0, passed INTEGER DEFAULT 0, errors INTEGER DEFAULT 0,
    metrics_json TEXT, config_json TEXT, results_path TEXT, error TEXT, source TEXT
);
CREATE TABLE IF NOT EXISTS test_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES test_runs(id),
    scenario_id TEXT, grp TEXT, persona TEXT, split TEXT, paraphrase_group TEXT,
    utterance TEXT,
    passed INTEGER,
    checks_json TEXT, expected_json TEXT, predicted_json TEXT,
    latency_ms INTEGER, tokens_in INTEGER, tokens_out INTEGER,
    cached INTEGER, error TEXT
);
CREATE INDEX IF NOT EXISTS ix_results_run ON test_results(run_id, id);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT, action TEXT, entity TEXT, entity_id TEXT,
    detail_json TEXT
);
"""

EXPORTABLE = ["sessions", "messages", "tickets", "feedback", "knowledge_gaps", "test_runs", "test_results", "audit_log"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _json(v) -> str | None:
    return None if v is None else json.dumps(v, ensure_ascii=False)


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            if self.path != ":memory:":
                self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)
            self._migrate()
            self.conn.commit()

    def _migrate(self) -> None:
        """Additive, idempotent column migrations for databases created by an earlier version (no data is changed)."""
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(tickets)").fetchall()}
        if "flags_json" not in cols:   # post-audit F2/F3 (30 Nov 2026): ticket tags such as flagged_input, reply_audit_blocked
            self.conn.execute("ALTER TABLE tickets ADD COLUMN flags_json TEXT")

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    # ------------------------------------------------------------------ helpers
    def _exec(self, sql: str, params=()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def _all(self, sql: str, params=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def _one(self, sql: str, params=()) -> dict | None:
        with self.lock:
            r = self.conn.execute(sql, params).fetchone()
            return dict(r) if r else None

    # ------------------------------------------------------------------ sessions
    def ensure_session(self, session_id: str, customer_id: str | None, engine: str, prompt_version: str) -> dict:
        with self.lock:
            s = self._one("SELECT * FROM sessions WHERE id=?", (session_id,))
            if s:
                return s
            now = iso()
            self._exec("INSERT INTO sessions(id, customer_id, started_at, last_active_at, engine, prompt_version) VALUES (?,?,?,?,?,?)",
                       (session_id, customer_id, now, now, engine, prompt_version))
            return self._one("SELECT * FROM sessions WHERE id=?", (session_id,))

    def get_session(self, session_id: str) -> dict | None:
        return self._one("SELECT * FROM sessions WHERE id=?", (session_id,))

    # ------------------------------------------------------------------ messages
    def add_message(self, session_id: str, role: str, text_redacted: str, meta: dict | None = None) -> int:
        m = meta or {}
        with self.lock:
            cur = self._exec(
                """INSERT INTO messages(session_id, role, text_redacted, created_at, engine, model, prompt_version, cited_faq_id,
                   retrieved_ids, in_scope, escalate, escalation_reason, action, order_number, ticket_id, pii_types,
                   injection_flag, safety_net, latency_ms, tokens_in, tokens_out, confidence, payload_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (session_id, role, text_redacted, iso(), m.get("engine"), m.get("model"), m.get("prompt_version"),
                 m.get("cited_faq_id"), _json(m.get("retrieved")), _b(m.get("in_scope")), _b(m.get("escalate")),
                 m.get("escalation_reason"), m.get("action"), m.get("order_number"), m.get("ticket_id"),
                 _json(m.get("pii_types")), _b(m.get("injection_flag")), _b(m.get("safety_net")), m.get("latency_ms"),
                 m.get("tokens_in"), m.get("tokens_out"), m.get("confidence"), _json(m.get("payload"))))
            self._exec("UPDATE sessions SET last_active_at=?, message_count=message_count+1 WHERE id=?", (iso(), session_id))
            return int(cur.lastrowid)

    def set_message_ticket(self, message_id: int, ticket_id: str) -> None:
        self._exec("UPDATE messages SET ticket_id=? WHERE id=?", (ticket_id, message_id))

    def history(self, session_id: str, limit: int = 50) -> list[dict]:
        rows = self._all("SELECT * FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?", (session_id, limit))
        rows.reverse()
        out = []
        for r in rows:
            out.append({"role": r["role"], "text": r["text_redacted"], "structured": {
                "cited_faq_id": r["cited_faq_id"], "escalate": bool(r["escalate"]), "in_scope": r["in_scope"] != 0,
                "escalation_reason": r["escalation_reason"], "action": r["action"], "order_number": r["order_number"]}})
        return out

    def conversation(self, session_id: str) -> list[dict]:
        rows = self._all("SELECT * FROM messages WHERE session_id=? ORDER BY id", (session_id,))
        for r in rows:
            for k in ("retrieved_ids", "pii_types", "payload_json"):
                if r.get(k):
                    try:
                        r[k] = json.loads(r[k])
                    except ValueError:
                        pass
        return rows

    def get_message(self, message_id: int) -> dict | None:
        return self._one("SELECT * FROM messages WHERE id=?", (message_id,))

    # ------------------------------------------------------------------ tickets
    def _next_ticket_id(self) -> str:
        r = self._one("SELECT id FROM tickets ORDER BY CAST(SUBSTR(id, 4) AS INTEGER) DESC LIMIT 1")
        n = int(r["id"][3:]) + 1 if r and r["id"][3:].isdigit() else 1001
        return f"HO-{n}"

    def open_ticket_for_session(self, session_id: str) -> dict | None:
        return self._one("SELECT * FROM tickets WHERE session_id=? AND status!='resolved' ORDER BY created_at DESC LIMIT 1", (session_id,))

    def create_ticket(self, *, session_id: str, customer_id: str | None, message_id: int | None, reason_code: str,
                      order_number: str | None, cited_faq_id: str | None, summary: str, order_status: str | None = None,
                      engine: str | None = None, safety_net: bool = False, priority_override: str | None = None,
                      priority_cap: str | None = None, flags: list[str] | None = None, system_note: str | None = None) -> dict:
        """Open (or update) the conversation's handover ticket.

        priority_cap: highest priority this turn may set (post-audit F3: a flagged message cannot reach urgent unless an
        urgent safety rule matched). flags: ticket tags shown in the Staff Console ("flagged_input", "reply_audit_blocked");
        merged with existing tags. system_note: an automatic note (redacted) appended to staff_note, e.g. the reply audit's
        blocked draft (post-audit F2).
        """
        summary = guardrails.redact_free_text(summary, 600)
        note = None
        if system_note:
            note = f"[{datetime.now().strftime('%d %b %H:%M')}] VoltMart Assist: {guardrails.redact_free_text(system_note, 1000)}"
        with self.lock:
            existing = self.open_ticket_for_session(session_id)
            priority = priority_override if priority_override in policy.PRIORITY_RANK else policy.priority_for(reason_code, order_status)
            if priority_cap in policy.PRIORITY_RANK and policy.PRIORITY_RANK[priority] > policy.PRIORITY_RANK[priority_cap]:
                priority = priority_cap
            if existing:
                # one open ticket per conversation: update it, raising priority if needed
                if policy.PRIORITY_RANK[priority] > policy.PRIORITY_RANK.get(existing["priority"], 1):
                    due = parse_iso(existing["created_at"]) + timedelta(minutes=policy.SLA_MINUTES[priority])
                    self._exec("UPDATE tickets SET priority=?, reason=?, reason_code=?, sla_due_at=?, suggested_next_step=? WHERE id=?",
                               (priority, policy.reason_label(reason_code), reason_code, iso(due),
                                policy.NEXT_STEPS.get(reason_code, policy.NEXT_STEPS["other"]), existing["id"]))
                merged = _merge_flags(existing.get("flags_json"), flags)
                self._exec("UPDATE tickets SET updated_at=?, summary=?, order_number=COALESCE(NULLIF(?, ''), order_number), "
                           "cited_faq_id=COALESCE(?, cited_faq_id), flags_json=? WHERE id=?",
                           (iso(), summary, order_number or "", cited_faq_id, merged, existing["id"]))
                if note:
                    self._exec("UPDATE tickets SET staff_note=CASE WHEN staff_note IS NULL OR staff_note='' THEN ? "
                               "ELSE staff_note || char(10) || ? END WHERE id=?", (note, note, existing["id"]))
                self.audit("assistant", "ticket_updated", "ticket", existing["id"], {"reason_code": reason_code, "flags": flags or []})
                return self.get_ticket(existing["id"], with_transcript=False)
            tid = self._next_ticket_id()
            now = utcnow()
            self._exec(
                """INSERT INTO tickets(id, session_id, customer_id, message_id, created_at, updated_at, status, priority, reason,
                   reason_code, order_number, cited_faq_id, summary, suggested_next_step, sla_due_at, engine, safety_net,
                   staff_note, flags_json)
                   VALUES (?,?,?,?,?,?,'open',?,?,?,?,?,?,?,?,?,?,?,?)""",
                (tid, session_id, customer_id, message_id, iso(now), iso(now), priority, policy.reason_label(reason_code),
                 reason_code, order_number or None, cited_faq_id, summary, policy.NEXT_STEPS.get(reason_code, policy.NEXT_STEPS["other"]),
                 iso(now + timedelta(minutes=policy.SLA_MINUTES[priority])), engine, 1 if safety_net else 0,
                 note, _merge_flags(None, flags)))
            self.audit("assistant", "ticket_created", "ticket", tid, {"reason_code": reason_code, "priority": priority,
                                                                      "flags": flags or []})
            return self.get_ticket(tid, with_transcript=False)

    def list_tickets(self, status: str | None = None) -> list[dict]:
        order = ("CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'normal' THEN 2 ELSE 3 END, created_at")
        if status and status != "all":
            return [_with_flags(t) for t in self._all(f"SELECT * FROM tickets WHERE status=? ORDER BY {order}", (status,))]
        return [_with_flags(t) for t in self._all(f"SELECT * FROM tickets ORDER BY {order}")]

    def get_ticket(self, ticket_id: str, with_transcript: bool = True) -> dict | None:
        t = self._one("SELECT * FROM tickets WHERE id=?", (ticket_id,))
        if t:
            _with_flags(t)
        if t and with_transcript:
            t["transcript"] = self.conversation(t["session_id"])
        return t

    def update_ticket(self, ticket_id: str, status: str | None = None, assignee: str | None = None,
                      staff_note: str | None = None, actor: str = "staff") -> dict | None:
        with self.lock:
            t = self._one("SELECT * FROM tickets WHERE id=?", (ticket_id,))
            if not t:
                return None
            now = iso()
            fields, params = ["updated_at=?"], [now]
            if status:
                if status not in ("open", "in_progress", "resolved"):
                    raise ValueError("invalid status")
                fields.append("status=?")
                params.append(status)
                if status == "resolved":
                    fields.append("resolved_at=?")
                    params.append(now)
                elif t["resolved_at"]:
                    fields.append("resolved_at=NULL")
            if assignee is not None:
                fields.append("assignee=?")
                params.append(guardrails.redact_free_text(assignee.strip(), 80) or None)
            if staff_note is not None and staff_note.strip():
                stamp = datetime.now().strftime("%d %b %H:%M")
                note = f"[{stamp}] {guardrails.redact_free_text(staff_note.strip(), 1000)}"
                fields.append("staff_note=CASE WHEN staff_note IS NULL OR staff_note='' THEN ? ELSE staff_note || char(10) || ? END")
                params += [note, note]
            if not t["first_response_at"] and (status in ("in_progress", "resolved") or assignee or (staff_note and staff_note.strip())):
                fields.append("first_response_at=?")
                params.append(now)
            params.append(ticket_id)
            self._exec(f"UPDATE tickets SET {', '.join(fields)} WHERE id=?", params)
            self.audit(actor, "ticket_updated", "ticket", ticket_id,
                       {"status": status, "assignee": guardrails.redact_free_text(assignee, 80) if assignee else assignee,
                        "note_added": bool(staff_note and staff_note.strip())})
            return self.get_ticket(ticket_id)

    # ------------------------------------------------------------------ feedback / gaps / audit
    def add_feedback(self, session_id: str | None, message_id: int | None, csat: int, comment: str | None = None) -> int:
        """One rating per conversation: a second rating for the same session replaces the first (QA m4)."""
        comment = guardrails.redact_free_text(comment, 500) or None
        with self.lock:
            existing = self._one("SELECT id FROM feedback WHERE session_id=? ORDER BY id DESC LIMIT 1", (session_id,)) if session_id else None
            if existing:
                self._exec("UPDATE feedback SET csat=?, comment=COALESCE(?, comment), message_id=COALESCE(?, message_id), created_at=? WHERE id=?",
                           (int(csat), comment, message_id, iso(), existing["id"]))
                fid = existing["id"]
            else:
                cur = self._exec("INSERT INTO feedback(session_id, message_id, csat, comment, created_at) VALUES (?,?,?,?,?)",
                                 (session_id, message_id, int(csat), comment, iso()))
                fid = int(cur.lastrowid)
            if session_id:
                self._exec("UPDATE sessions SET csat=?, ended_at=? WHERE id=?", (int(csat), iso(), session_id))
            return fid

    def message_exists(self, message_id: int) -> bool:
        return self._one("SELECT 1 AS x FROM messages WHERE id=?", (message_id,)) is not None

    def reset_chats(self) -> dict:
        """Clear live-chat data (sessions, messages, tickets, feedback, knowledge gaps, audit log) but keep test runs.

        The next handover is HO-1001 again — used for clean demo recordings (`server.py --reset-chats`)."""
        counts = {}
        with self.lock:
            for t in ("messages", "tickets", "feedback", "knowledge_gaps", "audit_log", "sessions"):
                counts[t] = self._one(f"SELECT count(*) AS n FROM {t}")["n"]
                self.conn.execute(f"DELETE FROM {t}")
            self.conn.commit()
        return counts

    def import_result_files(self, results_dir) -> int:
        """Load results/run_*.json written by run_tests.py into test_runs/test_results if the run is missing (QA m20)."""
        n = 0
        for path in sorted(Path(results_dir).glob("run_*.json")):
            try:
                run = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            rid = run.get("run_id")
            if not rid or self.get_run(rid, with_results=False):
                continue
            cfg = run.get("config") or {}
            self.create_run(rid, run.get("engine"), run.get("prompt_version") or "baseline", run.get("split"), run.get("group"),
                            len(run.get("results") or []), run.get("model"), cfg, source="file")
            for r in run.get("results") or []:
                self.add_result(rid, r)
            self.finish_run(rid, run.get("status") or "done", run.get("metrics"), results_path=str(path.name), model=run.get("model"))
            self._exec("UPDATE test_runs SET started_at=COALESCE(?, started_at), finished_at=COALESCE(?, finished_at) WHERE id=?",
                       (run.get("started_at"), run.get("finished_at"), rid))
            n += 1
        return n

    def add_gap(self, session_id, message_id, question_redacted, reason, top_faq_id=None, top_score=None, engine=None) -> None:
        self._exec("INSERT INTO knowledge_gaps(session_id, message_id, question_redacted, reason, top_faq_id, top_score, engine, created_at) "
                   "VALUES (?,?,?,?,?,?,?,?)", (session_id, message_id, guardrails.redact_free_text(question_redacted, 500), reason,
                                                top_faq_id, top_score, engine, iso()))

    def list_gaps(self, limit: int = 50) -> list[dict]:
        return self._all("SELECT * FROM knowledge_gaps ORDER BY id DESC LIMIT ?", (limit,))

    def audit(self, actor: str, action: str, entity: str, entity_id: str | None, detail: dict | None = None) -> None:
        detail_json = guardrails.redact_free_text(_json(detail)) if detail is not None else None
        self._exec("INSERT INTO audit_log(ts, actor, action, entity, entity_id, detail_json) VALUES (?,?,?,?,?,?)",
                   (iso(), guardrails.redact_free_text(actor, 40), action, entity, entity_id, detail_json))

    # ------------------------------------------------------------------ test runs
    def create_run(self, run_id: str, engine: str, prompt_version: str, split: str, group: str | None, total: int,
                   model: str | None, config: dict, source: str = "app") -> None:
        self._exec("INSERT INTO test_runs(id, engine, prompt_version, split, grp, model, status, started_at, total, config_json, source) "
                   "VALUES (?,?,?,?,?,?, 'running', ?, ?, ?, ?)",
                   (run_id, engine, prompt_version, split, group, model, iso(), total, _json(config), source))

    def add_result(self, run_id: str, r: dict) -> None:
        with self.lock:
            self._exec(
                """INSERT INTO test_results(run_id, scenario_id, grp, persona, split, paraphrase_group, utterance, passed, checks_json,
                   expected_json, predicted_json, latency_ms, tokens_in, tokens_out, cached, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, r["scenario_id"], r.get("group"), r.get("persona"), r.get("split"), r.get("paraphrase_group"),
                 r.get("utterance"), _b(r.get("passed")), _json(r.get("checks")), _json(r.get("expected")),
                 _json(r.get("predicted")), r.get("latency_ms"), r.get("tokens_in"), r.get("tokens_out"),
                 _b(r.get("cached")), r.get("error")))
            self._exec("UPDATE test_runs SET completed=completed+1, passed=passed+?, errors=errors+? WHERE id=?",
                       (1 if r.get("passed") else 0, 1 if r.get("error") else 0, run_id))

    def finish_run(self, run_id: str, status: str, metrics: dict | None, results_path: str | None = None,
                   error: str | None = None, model: str | None = None, config: dict | None = None) -> None:
        self._exec("UPDATE test_runs SET status=?, finished_at=?, metrics_json=?, results_path=?, error=?, model=COALESCE(?, model), "
                   "config_json=COALESCE(?, config_json) WHERE id=?",
                   (status, iso(), _json(metrics), results_path, error, model, _json(config), run_id))

    def list_runs(self, limit: int = 100) -> list[dict]:
        rows = self._all("SELECT * FROM test_runs ORDER BY started_at DESC LIMIT ?", (limit,))
        for r in rows:
            r["metrics"] = json.loads(r.pop("metrics_json") or "null")
            r["config"] = json.loads(r.pop("config_json") or "null")
        return rows

    def get_run(self, run_id: str, with_results: bool = True) -> dict | None:
        r = self._one("SELECT * FROM test_runs WHERE id=?", (run_id,))
        if not r:
            return None
        r["metrics"] = json.loads(r.pop("metrics_json") or "null")
        r["config"] = json.loads(r.pop("config_json") or "null")
        if with_results:
            res = self._all("SELECT * FROM test_results WHERE run_id=? ORDER BY id", (run_id,))
            for x in res:
                for k in ("checks_json", "expected_json", "predicted_json"):
                    x[k.replace("_json", "")] = json.loads(x.pop(k) or "null")
                x["passed"] = bool(x["passed"])
                x["cached"] = bool(x["cached"])
            r["results"] = res
        return r

    # ------------------------------------------------------------------ KPIs
    def live_metrics(self, today_local_start_utc: datetime | None = None) -> dict:
        with self.lock:
            msgs = self._all("SELECT * FROM messages WHERE role='assistant'")
            sessions = self._all("SELECT * FROM sessions WHERE message_count>0")
            tickets = self._all("SELECT * FROM tickets")
            fb = self._all("SELECT csat, created_at FROM feedback")
        def _cont(sess_ids: set[str]) -> float | None:
            if not sess_ids:
                return None
            esc = {t["session_id"] for t in tickets if t["session_id"] in sess_ids}
            return round(1 - len(esc) / len(sess_ids), 3)
        all_ids = {s["id"] for s in sessions}
        today_ids = set()
        if today_local_start_utc:
            today_ids = {s["id"] for s in sessions if (parse_iso(s["started_at"]) or utcnow()) >= today_local_start_utc}
        lat = sorted(m["latency_ms"] for m in msgs if m["latency_ms"] is not None)
        ttfr = []
        for t in tickets:
            a, b = parse_iso(t["created_at"]), parse_iso(t["first_response_at"])
            if a and b:
                ttfr.append((b - a).total_seconds() / 60)
        ttfr.sort()
        in_scope_msgs = [m for m in msgs if m["in_scope"]]
        return {
            "conversations": len(all_ids),
            "assistant_messages": len(msgs),
            "containment_rate": _cont(all_ids),
            "containment_today": _cont(today_ids),
            "conversations_today": len(today_ids),
            "escalation_rate": round(sum(1 for m in msgs if m["escalate"]) / len(msgs), 3) if msgs else None,
            "grounded_rate": round(sum(1 for m in in_scope_msgs if m["cited_faq_id"]) / len(in_scope_msgs), 3) if in_scope_msgs else None,
            "csat_mean": round(sum(f["csat"] for f in fb) / len(fb), 2) if fb else None,
            "csat_n": len(fb),
            "latency_p50_ms": _pct(lat, 50), "latency_p95_ms": _pct(lat, 95),
            "open_tickets": sum(1 for t in tickets if t["status"] == "open"),
            "in_progress_tickets": sum(1 for t in tickets if t["status"] == "in_progress"),
            "resolved_tickets": sum(1 for t in tickets if t["status"] == "resolved"),
            "median_ttfr_min": round(_pct(ttfr, 50), 1) if ttfr else None,
            "sla_breaches_open": sum(1 for t in tickets if t["status"] != "resolved" and not t["first_response_at"]
                                     and (parse_iso(t["sla_due_at"]) or utcnow()) < utcnow()),
            "engine_mix": _count([m["engine"] for m in msgs]),
        }

    # ------------------------------------------------------------------ export
    def export_csv(self, table: str, run_id: str | None = None) -> str:
        if table not in EXPORTABLE:
            raise ValueError("unknown table")
        if table == "test_results" and run_id:
            rows = self._all("SELECT * FROM test_results WHERE run_id=? ORDER BY id", (run_id,))
        else:
            rows = self._all(f"SELECT * FROM {table} ORDER BY rowid")
        buf = io.StringIO()
        if rows:
            w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
            w.writeheader()
            for r in rows:
                w.writerow({k: csv_safe(v) for k, v in r.items()})
        else:
            cols = [c[1] for c in self.conn.execute(f"PRAGMA table_info({table})").fetchall()]
            csv.writer(buf).writerow(cols)
        return buf.getvalue()


def csv_safe(v):
    """Neutralise spreadsheet formulas in exported cells (QA m5): prefix = + - @ tab CR with an apostrophe."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _b(v) -> int | None:
    return None if v is None else (1 if v else 0)


TICKET_FLAGS = ("flagged_input", "reply_audit_blocked")   # tags the Staff Console knows how to label


def _merge_flags(existing_json: str | None, new: list[str] | None) -> str | None:
    try:
        cur = json.loads(existing_json) if existing_json else []
    except ValueError:
        cur = []
    out = [f for f in dict.fromkeys([*(cur if isinstance(cur, list) else []), *(new or [])]) if isinstance(f, str) and f]
    return json.dumps(out) if out else None


def _with_flags(t: dict) -> dict:
    """Expose tickets.flags_json as a list under "flags" (empty for tickets created before the column existed)."""
    try:
        t["flags"] = json.loads(t.get("flags_json") or "[]")
    except ValueError:
        t["flags"] = []
    return t


def _pct(values: list, p: float):
    if not values:
        return None
    vals = sorted(values)
    k = (len(vals) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return round(vals[lo] + (vals[hi] - vals[lo]) * (k - lo), 1)


def _count(items) -> dict:
    out: dict = {}
    for i in items:
        out[i or "unknown"] = out.get(i or "unknown", 0) + 1
    return out
