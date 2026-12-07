#!/usr/bin/env python3
"""VoltMart Assist v2: local web server (Python standard library only).

    python3 server.py                                  # http://127.0.0.1:8000
    python3 server.py --port 8080 --engine keyword
    python3 server.py --demo-db /tmp/demo.db --reset-chats   # clean copy for a screen recording

Pages:  /  customer chat  ·  /staff  Staff Console  ·  /lab  Test Lab + KPI dashboard
API:    the /api/ routes in Handler.route_get and Handler.route_post below; overview in docs/ARCHITECTURE.md
The Gemini key stays in .env on the server; it is never sent to the browser.

Not ready for real customers yet: there is no login for the Staff Console, the Test Lab or their API routes (tickets,
exports, test runs, /api/admin/reload), the customer id comes from the browser (default demo customer CUST-0001), and
there are no rate limits. Keep the default bind address, 127.0.0.1.
"""
from __future__ import annotations

import os
import sys

# Works with `python3 -I server.py` too (isolated mode drops the script folder from sys.path).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import argparse  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
import mimetypes  # noqa: E402
import re  # noqa: E402
import signal  # noqa: E402
import threading  # noqa: E402
import uuid  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402
from urllib.parse import parse_qs, unquote, urlparse  # noqa: E402

from voltmart.config import Settings, setup_logging  # noqa: E402
from voltmart.data import BLIND_SPLITS  # noqa: E402
from voltmart.db import EXPORTABLE, Database  # noqa: E402
from voltmart.evaluate import make_run_id, run_evaluation, select_scenarios  # noqa: E402
from voltmart.pipeline import Assistant, local_day_start_utc  # noqa: E402

log = logging.getLogger("voltmart.server")

MAX_BODY = 64 * 1024

PAGES = {"/": "index.html", "/index.html": "index.html", "/staff": "staff.html", "/staff/": "staff.html",
         "/lab": "lab.html", "/lab/": "lab.html"}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
}


class BadRequest(ValueError):
    """Client error with a message that is safe to show (no Python internals)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _str(body: dict, key: str, required: bool = False, max_len: int = 2000) -> str | None:
    v = body.get(key)
    if v is None or v == "":
        if required:
            raise BadRequest(f"{key} is required")
        return None
    if not isinstance(v, str):
        raise BadRequest(f"{key} must be a string")
    if len(v) > max_len:
        raise BadRequest(f"{key} is too long")
    return v


def _int(body: dict, key: str, required: bool = False, lo: int | None = None, hi: int | None = None) -> int | None:
    v = body.get(key)
    if v is None or v == "":
        if required:
            raise BadRequest(f"{key} is required")
        return None
    if isinstance(v, bool) or not isinstance(v, int):
        raise BadRequest(f"{key} must be an integer")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise BadRequest(f"{key} must be between {lo} and {hi}")
    return v


class App:
    """Holds shared state for the request handlers."""

    def __init__(self, settings: Settings, db: Database | None = None, assistant: Assistant | None = None):
        self.s = settings
        self.db = db or Database(settings.db_path)
        self.assistant = assistant or Assistant(settings, db=self.db)
        self.runs: dict[str, dict] = {}
        self.runs_lock = threading.Lock()

    def start_model_check(self) -> None:
        threading.Thread(target=self.assistant.gemini.init_models, name="gemini-init", daemon=True).start()

    # ------------------------------------------------------------------ eval runs
    def active_run(self) -> str | None:
        with self.runs_lock:
            for rid, r in self.runs.items():
                if r["thread"].is_alive():
                    return rid
        return None

    def start_run(self, engine: str, prompt_version: str | None, split: str, group: str | None, limit: int | None,
                  use_cache: bool = True) -> str:
        pv = self.assistant.prompts.get(prompt_version, self.s.default_prompt_version)
        run_id = make_run_id(engine, pv.version, split, group)
        cancel = threading.Event()
        scenarios = select_scenarios(self.assistant.data.scenarios(), split, group, limit)
        if not scenarios:
            raise BadRequest("no scenarios match that split/group (is data/eval/test_scenarios.json present?)")
        model = self.assistant.gemini.active_model if engine == "gemini" else self.assistant.keyword.model
        config = {"engine": engine, "prompt_version": pv.version if engine == "gemini" else None, "split": split, "group": group,
                  "limit": limit, "use_cache": use_cache}
        self.db.create_run(run_id, engine, pv.version if engine == "gemini" else "baseline", split, group, len(scenarios), model, config, "app")

        def work():
            try:
                run_evaluation(self.assistant, engine=engine, prompt_version=pv.version, split=split, group=group, limit=limit,
                               db=self.db, run_id=run_id, use_cache=use_cache, cancel_event=cancel, source="app")
            except Exception as exc:  # pragma: no cover - logged and stored
                log.exception("[lab] run failed")
                self.db.finish_run(run_id, "error", None, error=str(exc)[:300])

        t = threading.Thread(target=work, name=f"eval-{run_id}", daemon=True)
        with self.runs_lock:
            self.runs[run_id] = {"thread": t, "cancel": cancel}
        t.start()
        return run_id

    def cancel_run(self, run_id: str) -> bool:
        with self.runs_lock:
            r = self.runs.get(run_id)
        if r and r["thread"].is_alive():
            r["cancel"].set()
            return True
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "VoltMartAssist/2.0"
    timeout = 15          # a client that declares a body and never sends it cannot pin a thread (QA m2)
    app: App              # injected by make_server

    # ------------------------------------------------------------------ plumbing
    def log_message(self, fmt, *args):  # quieter access log, never logs bodies
        log.debug("%s %s", self.address_string(), fmt % args)

    def _headers(self, status: int, ctype: str, length: int, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def send_json(self, obj, status: int = 200, extra: dict | None = None):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(body), extra)
        self.wfile.write(body)

    def send_error_json(self, status: int, message: str, extra: dict | None = None):
        self.send_json({"error": message}, status, extra)

    def read_json(self) -> dict:
        raw_len = self.headers.get("Content-Length")
        try:
            length = int(raw_len) if raw_len not in (None, "") else 0
        except ValueError:
            raise BadRequest("invalid Content-Length") from None
        if length < 0:
            raise BadRequest("invalid Content-Length")
        if length > MAX_BODY:
            self.close_connection = True
            raise BadRequest("request body too large", 413)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BadRequest("body must be valid JSON") from None
        if not isinstance(data, dict):
            raise BadRequest("body must be a JSON object")
        return data

    def check_same_origin(self) -> None:
        """CSRF guard for state-changing requests (QA m3).

        * JSON only: a cross-site page cannot send application/json without a CORS preflight (which we never grant).
        * A browser Origin/Referer must match this host; requests without either (curl, run_tests) are allowed.
        """
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise BadRequest("Content-Type must be application/json", 415)
        if (self.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            raise BadRequest("cross-site request blocked", 403)
        host = (self.headers.get("Host") or "").lower()
        for hdr in ("Origin", "Referer"):
            v = self.headers.get(hdr)
            if v and v != "null":
                if urlparse(v).netloc.lower() != host:
                    raise BadRequest("cross-origin request blocked", 403)
            elif v == "null":
                raise BadRequest("cross-origin request blocked", 403)

    def serve_static(self, rel: str):
        root = self.app.s.static_dir.resolve()
        try:
            path = (root / rel).resolve()
            ok = (root in path.parents or path == root) and path.is_file()
        except (ValueError, OSError):
            ok = False
        if not ok:
            return self.send_error_json(404, "not found")
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        data = path.read_bytes()
        self._headers(200, ctype, len(data))
        self.wfile.write(data)

    # ------------------------------------------------------------------ routing
    def do_GET(self):
        try:
            self.route_get()
        except BadRequest as exc:
            self.send_error_json(exc.status, str(exc))
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover
            log.exception("GET %s failed", self.path)
            self.send_error_json(500, f"internal error: {exc.__class__.__name__}")

    def do_POST(self):
        try:
            self.check_same_origin()
            self.route_post()
        except BadRequest as exc:
            self.send_error_json(exc.status, str(exc))
        except ValueError as exc:   # validation inside the pipeline (messages are written for users)
            self.send_error_json(400, str(exc)[:200])
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover
            log.exception("POST %s failed", self.path)
            self.send_error_json(500, f"internal error: {exc.__class__.__name__}")

    def _method_not_allowed(self):
        self.send_error_json(405, "method not allowed", {"Allow": "GET, POST"})

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _method_not_allowed

    def do_HEAD(self):
        self._headers(405, "application/json; charset=utf-8", 0, {"Allow": "GET, POST"})

    def route_get(self):
        url = urlparse(self.path)
        path, qs = url.path, parse_qs(url.query)
        a, db = self.app.assistant, self.app.db
        if path in PAGES:
            return self.serve_static(PAGES[path])
        if path.startswith("/static/"):
            return self.serve_static(unquote(path[len("/static/"):]))
        if path == "/favicon.ico":
            return self.serve_static("img/favicon.svg")
        if path == "/api/health":
            h = a.health()
            h["active_run"] = self.app.active_run()
            return self.send_json(h)
        if path == "/api/customers":
            return self.send_json({"customers": [{"customer_id": c.get("customer_id"), "display_name": c.get("display_name"),
                                                  "orders": len(c.get("order_numbers", []))} for c in a.data.customers],
                                   "default": self.app.s.default_customer_id})
        m = re.fullmatch(r"/api/faq/([\w\-.]+)", path)
        if m:
            faq = a.data.faq_public(m.group(1))
            return self.send_json(faq) if faq else self.send_error_json(404, "unknown FAQ id")
        if path == "/api/tickets":
            status = (qs.get("status") or [None])[0]
            return self.send_json({"tickets": db.list_tickets(status)})
        m = re.fullmatch(r"/api/tickets/([\w\-]+)", path)
        if m:
            t = db.get_ticket(m.group(1))
            if not t:
                return self.send_error_json(404, "ticket not found")
            t["cited_faq"] = a.data.faq_public(t.get("cited_faq_id"))
            if t.get("order_number") and t.get("customer_id"):
                t["order"] = a.tools.lookup_order(t["customer_id"], t["order_number"]).get("order")
            cust = a.data.customer(t.get("customer_id"))
            t["customer"] = {"customer_id": t.get("customer_id"), "display_name": cust.get("display_name") if cust else None}
            return self.send_json(t)
        m = re.fullmatch(r"/api/conversations/([\w\-]+)", path)
        if m:
            return self.send_json({"session": db.get_session(m.group(1)), "messages": db.conversation(m.group(1))})
        if path == "/api/tests/runs":
            return self.send_json({"runs": db.list_runs(), "active_run": self.app.active_run()})
        m = re.fullmatch(r"/api/tests/runs/([\w\-+.]+)", path)
        if m:
            r = db.get_run(m.group(1))
            return self.send_json(r) if r else self.send_error_json(404, "run not found")
        if path == "/api/scenarios":
            summary = a.data.scenario_summary()
            # holdout and redteam are public in data/eval/ but kept out of prompt tuning: never listed here (counts only)
            summary["scenarios"] = [{"id": s["id"], "group": s["group"], "split": s["split"], "persona": s.get("persona"),
                                     "utterance": s.get("utterance")} for s in a.data.scenarios() if s.get("split") not in BLIND_SPLITS]
            return self.send_json(summary)
        if path == "/api/metrics":
            m = db.live_metrics(local_day_start_utc(self.app.s.timezone))
            m["knowledge_gaps"] = db.list_gaps(25)
            return self.send_json(m)
        m = re.fullmatch(r"/api/export/(\w+)\.csv", path)
        if m:
            table = m.group(1)
            if table not in EXPORTABLE:
                return self.send_error_json(404, "unknown table")
            body = db.export_csv(table, (qs.get("run_id") or [None])[0]).encode("utf-8")
            self._headers(200, "text/csv; charset=utf-8", len(body),
                          {"Content-Disposition": f'attachment; filename="voltmart_{table}.csv"'})
            return self.wfile.write(body)
        return self.send_error_json(404, "not found")

    def route_post(self):
        path = urlparse(self.path).path
        a, db = self.app.assistant, self.app.db
        if path == "/api/chat":
            body = self.read_json()
            session_id = _str(body, "session_id", max_len=80) or uuid.uuid4().hex
            if not re.fullmatch(r"[\w\-]{1,80}", session_id):
                raise BadRequest("session_id must be 1-80 letters, digits, '-' or '_'")
            message = _str(body, "message", required=True, max_len=60_000)
            if not message.strip():
                raise BadRequest("message is required")
            customer_id = _str(body, "customer_id", max_len=40)
            engine = _str(body, "engine", max_len=20)
            if engine and engine not in ("gemini", "keyword"):
                raise BadRequest("engine must be gemini or keyword")
            prompt_version = _str(body, "prompt_version", max_len=10)
            resp = a.chat(session_id, message, customer_id=customer_id, engine=engine, prompt_version=prompt_version)
            return self.send_json(resp)
        if path == "/api/feedback":
            body = self.read_json()
            csat = _int(body, "csat", required=True, lo=1, hi=5)
            mid = _int(body, "message_id", lo=1)
            sid = _str(body, "session_id", max_len=80)
            if mid is not None:
                msg = db.get_message(mid)
                if not msg:
                    raise BadRequest("unknown message_id", 404)
                sid = sid or msg["session_id"]
            if not sid or not db.get_session(sid):
                raise BadRequest("feedback needs an existing session_id or message_id", 404)
            fid = db.add_feedback(sid, mid, csat, _str(body, "comment", max_len=500))
            return self.send_json({"ok": True, "feedback_id": fid})
        m = re.fullmatch(r"/api/tickets/([\w\-]+)", path)
        if m:
            body = self.read_json()
            status = _str(body, "status", max_len=20)
            if status and status not in ("open", "in_progress", "resolved"):
                raise BadRequest("status must be open, in_progress or resolved")
            t = db.update_ticket(m.group(1), status=status, assignee=_str(body, "assignee", max_len=200),
                                 staff_note=_str(body, "staff_note", max_len=2000), actor=(_str(body, "actor", max_len=40) or "staff"))
            if not t:
                return self.send_error_json(404, "ticket not found")
            t["cited_faq"] = a.data.faq_public(t.get("cited_faq_id"))
            return self.send_json(t)
        if path == "/api/tests/run":
            body = self.read_json()
            engine = _str(body, "engine", max_len=20) or "keyword"
            if engine not in ("gemini", "keyword"):
                raise BadRequest("engine must be gemini or keyword")
            if engine == "gemini" and not a.gemini.available:
                raise BadRequest(f"Gemini is not available ({a.gemini.status_detail or a.gemini.status}). Add your Gemini key to .env.")
            split = _str(body, "split", max_len=40) or "dev"
            available = {sc.get("split") for sc in a.data.scenarios()}
            if split != "all" and split not in available:
                raise BadRequest(f"unknown split; available: all, {', '.join(sorted(x for x in available if x))}")
            group = _str(body, "group", max_len=200)
            limit = _int(body, "limit", lo=1, hi=100_000)
            prompt_version = _str(body, "prompt_version", max_len=10)
            if self.app.active_run():
                return self.send_error_json(409, f"a run is already in progress ({self.app.active_run()})")
            use_cache = body.get("use_cache", True)
            if not isinstance(use_cache, bool):
                raise BadRequest("use_cache must be true or false")
            run_id = self.app.start_run(engine, prompt_version, split, group, limit, use_cache=use_cache)
            return self.send_json({"run_id": run_id}, 202)
        m = re.fullmatch(r"/api/tests/runs/([\w\-+.]+)/cancel", path)
        if m:
            self.read_json()
            return self.send_json({"cancelled": self.app.cancel_run(m.group(1))})
        if path == "/api/admin/reload":
            self.read_json()
            a.reload_data()
            return self.send_json({"ok": True, "data": a.data.stats()})
        return self.send_error_json(404, "not found")


def make_server(settings: Settings, host: str | None = None, port: int | None = None, app: App | None = None):
    app = app or App(settings)
    handler = type("BoundHandler", (Handler,), {"app": app})
    httpd = ThreadingHTTPServer((host or settings.host, settings.port if port is None else port), handler)
    httpd.daemon_threads = True
    return httpd, app


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="VoltMart Assist v2 server")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--host", default=None)
    ap.add_argument("--engine", choices=["gemini", "keyword"], default=None, help="default engine for the chat page")
    ap.add_argument("--prompt", default=None, help="default prompt version (v1/v2/v3)")
    ap.add_argument("--demo-db", default=None, metavar="PATH",
                    help="use this SQLite file instead of voltmart.db (same as VOLTMART_DB=PATH)")
    ap.add_argument("--reset-chats", action="store_true",
                    help="clear sessions, messages, tickets, feedback, knowledge gaps and audit log (keeps test runs) "
                         "so the first handover is HO-1001 again")
    ap.add_argument("--no-import-results", action="store_true",
                    help="do not load results/run_*.json into the Test Lab history at start-up")
    args = ap.parse_args(argv)
    setup_logging()
    env = {}
    if args.engine:
        env["VOLTMART_ENGINE"] = args.engine
    if args.prompt:
        env["VOLTMART_PROMPT"] = args.prompt
    if args.demo_db:
        env["VOLTMART_DB"] = args.demo_db
    settings = Settings(env=env or None)
    httpd, app = make_server(settings, args.host, args.port)
    if args.reset_chats:
        cleared = app.db.reset_chats()
        log.info("[server] --reset-chats cleared %s", cleared)
    if not args.no_import_results:
        n = app.db.import_result_files(settings.results_dir)
        if n:
            log.info("[server] imported %d run file(s) from %s into the Test Lab history", n, settings.results_dir.name)
    app.start_model_check()
    host, port = httpd.server_address[:2]
    base = f"http://{'127.0.0.1' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}"
    print("=" * 64)
    print(" VoltMart Assist v2 — proof of concept")
    print(f"  Customer chat : {base}/")
    print(f"  Staff Console : {base}/staff")
    print(f"  Test Lab      : {base}/lab")
    print(f"  Gemini key    : {'found in .env' if settings.has_gemini_key else 'not set — keyword engine will answer'}")
    print(f"  Database      : {settings.db_path.name} · KB {len(app.assistant.data.faqs)} FAQs"
          + (" · chats reset" if args.reset_chats else ""))
    print("  Stop with Ctrl+C")
    print("=" * 64, flush=True)

    def _stop(signum, frame):   # SIGTERM: shut down cleanly so SQLite checkpoints the WAL (QA m19)
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _stop)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down…")
    finally:
        httpd.server_close()
        app.db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
