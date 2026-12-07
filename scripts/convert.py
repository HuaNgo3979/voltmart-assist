"""
convert.py: VoltMart FAQ workbook (.xlsx) -> faq_knowledge_base.json, with validation.

The Excel workbook is the editable source of truth for the FAQ knowledge base. This script:
  1) opens data/faq_dataset_template.xlsx and reads the 'FAQs_Raw_Data' sheet by HEADER NAME
     (so column order can change safely) plus the 'KB_Meta' sheet (version, generated date ...);
  2) validates every row and STOPS (exit code 1) listing every problem if anything is wrong:
     missing required columns or values, bad id pattern, duplicate ids, duplicate questions,
     values outside the allowed lists, bad URLs/dates, duplicate_of pointing nowhere, and any id
     in the current data/faq_knowledge_base.json that is missing from the workbook (ids must stay
     stable between versions, because evaluation scenarios, stored chats and tickets refer to FAQs by id);
  3) writes data/faq_knowledge_base.json with the fields of the data contract (see docs/DATA_CARD.md).

Run from the project root:   python3 scripts/convert.py
Optional:                    python3 scripts/convert.py --check   (validate only, write nothing)
                             python3 scripts/convert.py --check --xlsx other.xlsx   (validate another workbook)
                             python3 scripts/convert.py --allow-removed-ids   (skip the id-stability check, for
                             example when you replace the demo FAQs with your own on purpose)

Needs openpyxl (pip install openpyxl); everything else is the standard library. The chat app itself does not
need openpyxl. Output is deterministic (same workbook -> same bytes).
"""
import json
import os
import re
import sys

try:
    import openpyxl
except ImportError:  # pragma: no cover
    sys.exit("convert.py needs openpyxl (pip install openpyxl)")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
XLSX = os.path.join(ROOT, "data", "faq_dataset_template.xlsx")
OUT = os.path.join(ROOT, "data", "faq_knowledge_base.json")
SHEET = "FAQs_Raw_Data"

# column header in the workbook -> field name in the JSON (order = JSON field order)
COLUMNS = [
    ("id", "id"), ("category", "category"), ("sub-category", "sub_category"),
    ("question", "question"), ("answer", "answer"), ("keywords", "keywords"),
    ("sensitivity", "sensitivity"), ("escalate_when", "escalate_when"),
    ("source_type", "source_type"), ("source_url", "source_url"), ("owner", "owner"),
    ("last_reviewed", "last_reviewed"), ("tier", "tier"), ("notes", "notes"),
    ("duplicate_of", "duplicate_of"), ("added_in", "added_in"),
]
REQUIRED_NONEMPTY = ["id", "category", "sub_category", "question", "answer", "keywords",
                     "sensitivity", "source_type", "owner", "last_reviewed", "tier", "added_in"]
ALLOWED = {
    "category": {"Delivery & Collection", "Orders", "Returns, refunds & warranties", "Payments",
                 "Gift Cards", "Services", "My Account", "Terms & Policies", "Info & Updates",
                 "Stores & Hours"},
    "sensitivity": {"normal", "sensitive"},
    "source_type": {"adapted-public", "synthetic"},
    "tier": {"Core", "Extended"},
    "added_in": {"2.1", "3.0"},
}
PREFIX = {"Delivery & Collection": "dc", "Orders": "ord", "Returns, refunds & warranties": "rrw",
          "Payments": "pay", "Gift Cards": "gc", "Services": "svc", "My Account": "ma",
          "Terms & Policies": "tp", "Info & Updates": "iu", "Stores & Hours": "st"}
ID_RE = re.compile(r"^[a-z]{2,3}-\d{2}$")
URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/[^\s]*)?$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# instructions for the menu buttons of the first chat version ('Press (1)', 'Enter "..."'); the chat has no such buttons
UI_ARTEFACT_RE = re.compile(r"Press \(\d\)|so I will navigate|\bEnter \"[^\"]+\"", re.I)


def _text(v):
    """Cell value -> clean string ('' for empty). Dates become YYYY-MM-DD."""
    if v is None:
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return str(v).strip()


def _rel(path):
    """Path relative to the project root for messages (the path itself if it is outside the project)."""
    try:
        rel = os.path.relpath(path, ROOT)
    except ValueError:  # pragma: no cover  (other drive on Windows)
        return path
    return path if rel.startswith("..") else rel


def read_workbook(path=XLSX):
    """Return (meta dict, list of row dicts keyed by JSON field, list of header errors)."""
    if not os.path.exists(path):
        sys.exit(f"ERROR: workbook not found: {path}")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if SHEET not in wb.sheetnames:
        sys.exit(f"ERROR: sheet '{SHEET}' not found in {path} (found {wb.sheetnames})")
    ws = wb[SHEET]
    rows = list(ws.iter_rows(values_only=True))
    header = [_text(h) for h in rows[0]]
    errors = []
    missing_cols = [h for h, _ in COLUMNS if h not in header]
    if missing_cols:
        errors.append(f"missing required column(s) in '{SHEET}': {missing_cols}")
        return {}, [], errors
    idx = {h: header.index(h) for h, _ in COLUMNS}
    out = []
    for n, row in enumerate(rows[1:], start=2):
        if row is None or all(v is None or _text(v) == "" for v in row):
            continue  # blank row
        rec = {"_row": n}
        for h, field in COLUMNS:
            v = _text(row[idx[h]] if idx[h] < len(row) else None)
            rec[field] = [k.strip() for k in v.split(",") if k.strip()] if field == "keywords" else v
        out.append(rec)
    meta = {}
    if "KB_Meta" in wb.sheetnames:
        for k, v in list(wb["KB_Meta"].iter_rows(values_only=True))[1:]:
            if k:
                meta[_text(k)] = _text(v)
    else:
        errors.append("missing 'KB_Meta' sheet (company/version/generated)")
    wb.close()
    return meta, out, errors


def jaccard(a, b):
    ta, tb = set(re.findall(r"[a-z0-9]+", a.lower())), set(re.findall(r"[a-z0-9]+", b.lower()))
    return len(ta & tb) / len(ta | tb) if ta | tb else 0.0


def previous_ids(path=OUT):
    """Ids in an existing knowledge-base JSON: (set of ids, None), (None, None) if the file does not exist,
    or (None, error text) if it cannot be read."""
    if not path or not os.path.exists(path):
        return None, None
    try:
        with open(path, encoding="utf-8") as fh:
            return {x["id"] for x in json.load(fh)["faqs"]}, None
    except (OSError, ValueError, KeyError, TypeError) as e:
        return None, f"{type(e).__name__}: {e}"


def validate(meta, faqs, previous_path=OUT, allow_removed_ids=False):
    """Return a list of human-readable error strings (empty list = valid).

    previous_path is the knowledge-base JSON of the previous version (by default the current
    data/faq_knowledge_base.json). Every id in it must still exist in the workbook, unless
    allow_removed_ids is set. If the file does not exist (first conversion), the check is skipped."""
    errs = []
    for key in ("company", "version", "generated"):
        if not meta.get(key):
            errs.append(f"KB_Meta: '{key}' is missing")
    gen = meta.get("generated", "")
    seen, seen_q = {}, {}
    ids = {f["id"] for f in faqs}
    for f in faqs:
        where = f"row {f['_row']} ({f['id'] or 'no id'})"
        for field in REQUIRED_NONEMPTY:
            if not f[field]:
                errs.append(f"{where}: required field '{field}' is empty")
        if f["id"] and not ID_RE.match(f["id"]):
            errs.append(f"{where}: id does not match pattern ^[a-z]{{2,3}}-NN$")
        if f["id"] in seen:
            errs.append(f"{where}: DUPLICATE id (also on row {seen[f['id']]})")
        seen[f["id"]] = f["_row"]
        for field, allowed in ALLOWED.items():
            if f[field] and f[field] not in allowed:
                errs.append(f"{where}: {field}='{f[field]}' not in {sorted(allowed)}")
        if f["category"] in PREFIX and f["id"] and not f["id"].startswith(PREFIX[f["category"]] + "-"):
            errs.append(f"{where}: id prefix does not match category '{f['category']}' (expected {PREFIX[f['category']]}-)")
        if f["source_type"] == "adapted-public" and not URL_RE.match(f["source_url"]):
            errs.append(f"{where}: adapted-public entries need an https:// source_url (got '{f['source_url']}')")
        if f["source_type"] == "synthetic" and f["source_url"]:
            errs.append(f"{where}: synthetic entries must have an empty source_url")
        if f["last_reviewed"]:
            if not DATE_RE.match(f["last_reviewed"]):
                errs.append(f"{where}: last_reviewed '{f['last_reviewed']}' is not YYYY-MM-DD")
            elif gen and f["last_reviewed"] > gen:
                errs.append(f"{where}: last_reviewed {f['last_reviewed']} is after generated date {gen}")
        if f["sensitivity"] == "sensitive" and not f["escalate_when"] and f["category"] not in ("Terms & Policies", "Info & Updates"):
            errs.append(f"{where}: sensitive operational FAQ should state escalate_when")
        if f["duplicate_of"]:
            if f["duplicate_of"] not in ids:
                errs.append(f"{where}: duplicate_of '{f['duplicate_of']}' does not exist")
            elif f["duplicate_of"] == f["id"]:
                errs.append(f"{where}: duplicate_of points to itself")
        if UI_ARTEFACT_RE.search(f["answer"]):
            errs.append(f"{where}: answer tells the customer to press a menu button ('Press (1)' / 'Enter \"...\"') that the chat does not have")
        qkey = re.sub(r"\W+", " ", f["question"].lower()).strip()
        if qkey in seen_q and not (f["duplicate_of"] or faqs[[x["id"] for x in faqs].index(seen_q[qkey])]["duplicate_of"]):
            errs.append(f"{where}: question text duplicates {seen_q[qkey]} but no duplicate_of is set")
        seen_q.setdefault(qkey, f["id"])
    # ID stability: every id of the previous version must still exist
    if not allow_removed_ids:
        prev, problem = previous_ids(previous_path)
        if problem:
            errs.append(f"cannot read the ids in {_rel(previous_path)} for the id-stability check ({problem}); "
                        "fix or restore that file, or run with --allow-removed-ids")
        elif prev is not None:
            gone = sorted(prev - ids)
            if gone:
                errs.append(f"{len(gone)} id(s) in {_rel(previous_path)} are missing from the workbook "
                            f"(ids must stay stable between versions): {gone}. "
                            "If you removed them on purpose, run with --allow-removed-ids")
    return errs


def build_doc(meta, faqs):
    clean = [{field: f[field] for _, field in COLUMNS} for f in faqs]
    return {
        "company": meta.get("company", "VoltMart"),
        "version": meta.get("version", ""),
        "generated": meta.get("generated", ""),
        "description": meta.get("description", ""),
        "count": len(clean),
        "faqs": clean,
    }


def write_json(doc, path=OUT):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    path = XLSX
    if "--xlsx" in argv:
        i = argv.index("--xlsx")
        if i + 1 >= len(argv):
            print("convert.py: --xlsx needs the path of a workbook", file=sys.stderr)
            return 2
        path = argv[i + 1]
    meta, faqs, errs = read_workbook(path)
    errs += validate(meta, faqs, allow_removed_ids="--allow-removed-ids" in argv) if not errs else []
    if errs:
        print(f"convert.py: VALIDATION FAILED, {len(errs)} problem(s):", file=sys.stderr)
        for e in errs:
            print("  - " + e, file=sys.stderr)
        return 1
    doc = build_doc(meta, faqs)
    if "--check" in argv or path != XLSX:
        print(f"convert.py: OK, {doc['count']} FAQs valid (check only, nothing written)")
        return 0
    write_json(doc)
    cats = {}
    for f in doc["faqs"]:
        cats[f["category"]] = cats.get(f["category"], 0) + 1
    print(f"convert.py: OK, wrote {doc['count']} FAQs (v{doc['version']}, {len(cats)} categories) to "
          f"{_rel(OUT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
