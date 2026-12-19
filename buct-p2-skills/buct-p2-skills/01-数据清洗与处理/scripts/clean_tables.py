#!/usr/bin/env python3
"""Scientific table cleaning engine for the 科研数据清洗与处理 skill.

Deterministic, stdlib-only. Reads the case package, cleans every discoverable
table, and writes artifacts + result.json under the output directory.

Design rules (from the task statement + organizer revision):
  * Never impute population statistics and never invent missing/invalid source
    values. Missing / below-LOD / invalid cells are classified and left empty,
    with the original value preserved in the audit trail.
  * Every field-level rule is explicit and reversible (mapping tables kept).
  * Report numbers are computed from the FINAL cleaned tables and re-verified,
    never hand-written.

Usage:
    python3 clean_tables.py [--case /input/case.json] [--out /app/output]
                            [--rules config/cleaning_rules.json] [--self-test]

Exit 0 = completed (or partial with honest status), 1 = fatal error.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import sys
import traceback

TEXT_ALIKE = (".csv", ".tsv", ".txt", ".dat", ".psv", ".tab")
JSON_LIKE = (".json",)
SQLITE_EXT = (".db", ".sqlite", ".sqlite3")
XLSX_EXT = (".xlsx", ".xlsm")

MISSING_TOKENS = {
    "", "na", "n/a", "nan", "null", "none", "nil", "-", "--", "---", "?", "?", ".",
    "missing", "not measured", "not_measured", "未测", "未检测", "未测量", "缺失", "无",
}
BELOW_LOD_TOKENS = {
    "nd", "n.d.", "<lod", "< lod", "below lod", "below_lod", "bdl", "<loq", "未检出",
    "低于检出限", "低于定量限", "未检出(<lod)",
}
INVALID_TOKENS = {"-999", "-9999", "-99999", "9999", "99999", "#value!", "#n/a", "#div/0!", "inf", "-inf"}

UNIT_ALIASES = {
    "mg/l": ("mg/L", 1.0),
    "mg l-1": ("mg/L", 1.0),
    "mg·l-1": ("mg/L", 1.0),
    "ug/ml": ("mg/L", 1.0),          # 1 ug/mL == 1 mg/L
    "µg/ml": ("mg/L", 1.0),
    "μg/ml": ("mg/L", 1.0),
    "mcg/ml": ("mg/L", 1.0),
    "ng/ml": ("mg/L", 0.001),
    "ng/l": ("mg/L", 0.000001),
    "g/l": ("mg/L", 1000.0),
    "g l-1": ("mg/L", 1000.0),
    "um": ("um", 1.0),
    "µm": ("um", 1.0),
    "μm": ("um", 1.0),
    "nm": ("nm", 1.0),
    "mm": ("mm", 1.0),
    "cm": ("cm", 1.0),
    "m": ("m", 1.0),
    "s": ("s", 1.0),
    "sec": ("s", 1.0),
    "min": ("min", 1.0),
    "h": ("h", 1.0),
    "hr": ("h", 1.0),
    "°c": ("°C", 1.0),
    "c": ("°C", 1.0),
}

NUM_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:[ ,]\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
UNIT_SUFFIX_RE = re.compile(r"^\s*([+-]?(?:[\d.,]+)(?:[eE][+-]?\d+)?)\s*([a-zA-Zµμ°%/·\.\- ]{1,12})\s*$")


def sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def load_text(path):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                return f.read(), enc
        except UnicodeDecodeError:
            continue
        except Exception:
            return None, None
    return None, None


def sniff_delimiter(sample):
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except Exception:
        counts = {d: sample.count(d) for d in [",", "\t", ";", "|"]}
        return max(counts, key=counts.get) if max(counts.values(), default=0) > 0 else ","


def clean_header(h, idx):
    h = (h or "").strip().strip('"').replace("\ufeff", "")
    return h if h else f"col_{idx+1}"


def parse_number(s):
    """Return (float, ok) with thousands separators and scientific notation."""
    if s is None:
        return None, False
    t = str(s).strip().replace("\u00a0", " ")
    t = t.strip('"').strip()
    if t == "":
        return None, False
    t2 = t.replace(" ", "").replace(",", "")
    if NUM_RE.match(t) or re.match(r"^[+-]?\d+(\.\d+)?([eE][+-]?\d+)?$", t2):
        try:
            return float(t2), True
        except Exception:
            return None, False
    m = UNIT_SUFFIX_RE.match(t)
    if m:
        try:
            return float(m.group(1).replace(",", "")), True
        except Exception:
            return None, False
    return None, False


def classify(value):
    """Classify a raw cell -> (kind, numeric_or_None, unit_or_None)."""
    if value is None:
        return "missing", None, None
    raw = str(value)
    t = raw.strip().replace("\u00a0", " ")
    low = t.lower()
    if low in MISSING_TOKENS or t == "":
        return "missing", None, None
    if low in BELOW_LOD_TOKENS:
        return "below_lod", None, None
    if low in INVALID_TOKENS:
        return "invalid_sentinel", None, None
    num, ok = parse_number(t)
    if ok:
        m = UNIT_SUFFIX_RE.match(t)
        unit = m.group(2).strip() if m else None
        return "number", num, unit
    if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}", t):
        return "date", t, None
    return "text", None, None


def normalize_unit(unit):
    if not unit:
        return None, 1.0
    key = unit.strip().lower().replace(" ", "")
    key = key.replace("μ", "µ")
    return UNIT_ALIASES.get(key) or UNIT_ALIASES.get(key.replace("µ", "u")) or (None, None)


def read_xlsx_table(path):
    """Read the first worksheet of an .xlsx/.xlsm file (openpyxl optional)."""
    try:
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = []
        for row in ws.iter_rows(values_only=True):
            rows.append(["" if v is None else v for v in row])
        wb.close()
        rows = [r for r in rows if any(str(c).strip() for c in r)]
        if len(rows) < 2:
            return None
        headers = [clean_header(str(h), i) for i, h in enumerate(rows[0])]
        width = len(headers)
        body = []
        for r in rows[1:]:
            r = list(r) + [""] * (width - len(r))
            body.append(r[:width])
        return {"name": os.path.splitext(os.path.basename(path))[0], "headers": headers,
                "rows": body, "note": "xlsx", "path": path}
    except Exception:
        return None


def read_sqlite_tables(path):
    """Read every non-empty table from an SQLite database (read-only)."""
    import sqlite3
    out = []
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        cur = con.cursor()
        names = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        for name in names:
            try:
                rows = cur.execute(f'SELECT * FROM "{name}"').fetchall()
            except Exception:
                continue
            if not rows:
                continue
            headers = [clean_header(k, i) for i, k in enumerate(rows[0].keys())]
            body = [[("" if r[h] is None else r[h]) for h in rows[0].keys()] for r in rows]
            out.append({"name": f"{os.path.splitext(os.path.basename(path))[0]}_{name}" if len(names) > 1 else name,
                        "headers": headers, "rows": body, "note": "sqlite", "path": path})
        con.close()
    except Exception:
        return []
    return out


def read_any_table(path):
    """Return dict(table_name, headers, rows, note) or None."""
    ext = os.path.splitext(path)[1].lower()
    if ext in JSON_LIKE:
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except Exception:
            return None
        if isinstance(data, list) and data and isinstance(data[0], dict):
            headers = list(data[0].keys())
            rows = [[rec.get(h, "") for h in headers] for rec in data if isinstance(rec, dict)]
            return {"name": os.path.splitext(os.path.basename(path))[0], "headers": headers, "rows": rows,
                    "note": "json-records", "path": path}
        return None
    if ext in TEXT_ALIKE or ext == "":
        text, enc = load_text(path)
        if text is None or "\x00" in text[:2000]:
            return None
        sample = text[:8192]
        delim = sniff_delimiter(sample)
        try:
            rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        except Exception:
            return None
        rows = [r for r in rows if any((c or "").strip() for c in r)]
        if len(rows) < 2:
            return None
        headers = [clean_header(h, i) for i, h in enumerate(rows[0])]
        width = len(headers)
        body = []
        for r in rows[1:]:
            if len(r) < width:
                r = r + [""] * (width - len(r))
            body.append(r[:width])
        return {"name": os.path.splitext(os.path.basename(path))[0], "headers": headers, "rows": body,
                "note": f"delim={delim!r} enc={enc}", "path": path}
    return None


def discover_tables(case_dir):
    skip_names = {"task.md", "case.json", "submission.md", "skill.md", "readme.md"}
    found = []
    for dirpath, dirnames, filenames in os.walk(case_dir):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "node_modules", "solution", "tests")]
        for fn in filenames:
            if fn.lower() in skip_names:
                continue
            ext = os.path.splitext(fn)[1].lower()
            if ext not in TEXT_ALIKE + JSON_LIKE + SQLITE_EXT + XLSX_EXT:
                continue
            if ext == ".json" and "out" in fn.lower():
                continue
            p = os.path.join(dirpath, fn)
            if os.path.getsize(p) > 25 * 1024 * 1024:
                continue
            found.append(p)
    found.sort()
    return found


def load_rules(rules_path):
    if not rules_path or not os.path.exists(rules_path):
        return {}
    try:
        with open(rules_path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def infer_columns(table, rules):
    """Column profile: inferred type, unit, sentinel counts, key candidacy."""
    headers = table["headers"]
    rows = table["rows"]
    profile = []
    rule_fields = (rules or {}).get("fields", {}) if isinstance(rules, dict) else {}
    for i, h in enumerate(headers):
        col = [r[i] for r in rows]
        kinds, nums, units = [], [], []
        for v in col:
            k, n, u = classify(v)
            kinds.append(k)
            if n is not None:
                nums.append(n)
            if u:
                units.append(u)
        non_empty = sum(1 for v in col if str(v).strip() != "")
        num_count = sum(1 for k in kinds if k == "number")
        unit_set = {}
        for u in units:
            unit_set[u] = unit_set.get(u, 0) + 1
        # choose canonical unit profile when a column mixes units
        canonical_unit, factor = None, 1.0
        if unit_set:
            best = max(unit_set.items(), key=lambda kv: kv[1])[0]
            cu, f = normalize_unit(best)
            if cu:
                canonical_unit, factor = cu, f
        r = dict(rule_fields.get(h, {}) or {})
        inferred = "numeric" if num_count >= max(1, non_empty * 0.6) else "text"
        col_type = r.get("type") or inferred
        lo, hi = r.get("valid_min"), r.get("valid_max")
        profile.append({
            "name": h,
            "index": i,
            "declared_type": col_type,
            "inferred_type": inferred,
            "canonical_unit": r.get("canonical_unit") or canonical_unit,
            "unit_factor": float(r.get("unit_factor", factor) or 1.0),
            "valid_min": lo,
            "valid_max": hi,
            "sentinel_counts": {
                "missing": kinds.count("missing"),
                "below_lod": kinds.count("below_lod"),
                "invalid_sentinel": kinds.count("invalid_sentinel"),
                "number": kinds.count("number"),
                "text": kinds.count("text"),
                "date": kinds.count("date"),
            },
            "raw_units_seen": unit_set,
            "n_rows": len(rows),
        })
    return profile


def is_key_like(name):
    low = name.lower()
    pats = ["id", "编号", "样品", "sample", "subject", "受试", "barcode", "code", "pid",
            "timestamp", "time", "date", "时间", "日期", "batch", "批次"]
    return any(p in low for p in pats)


def normalize_key_value(v):
    t = str(v).strip().lower()
    t = re.sub(r"\s+", "", t)
    t = t.replace("（", "(").replace("）", ")")
    return t


def dedupe(rows, profile, headers, rules):
    """Return (keep_indices, duplicate_groups, near_duplicate_groups)."""
    key_cols = (rules or {}).get("key_columns")
    if not key_cols:
        key_cols = [p["name"] for p in profile if is_key_like(p["name"])]
    key_idx = [headers.index(k) for k in key_cols if k in headers]
    # With no real key column, only exact whole-row duplicates are dropped;
    # inventing a key from the first column would collapse legitimate repeats.
    if not key_idx:
        sig_rows, kept, groups = {}, [], []
        for i, row in enumerate(rows):
            sig = tuple(str(v).strip() for v in row)
            if sig in sig_rows:
                groups.append({"kept_row": sig_rows[sig] + 1, "dropped_row": i + 1,
                               "key": list(sig)})
            else:
                sig_rows[sig] = i
                kept.append(i)
        return kept, groups, []

    exact_seen, exact_groups = {}, []
    keep = []
    for i, row in enumerate(rows):
        sig = tuple(normalize_key_value(row[j]) for j in key_idx) if key_idx else tuple(normalize_key_value(v) for v in row)
        if sig in exact_seen:
            exact_groups.append({"kept_row": exact_seen[sig] + 1, "dropped_row": i + 1, "key": list(sig)})
        else:
            exact_seen[sig] = i
            keep.append(i)

    near_seen, near_groups = {}, []
    for i in keep:
        row = rows[i]
        sig = tuple(
            normalize_key_value(re.sub(r"(?<=\d)(mg/l|µg/ml|ug/ml|ng/ml)", "", str(row[j]), flags=re.I))
            for j in key_idx
        ) if key_idx else None
        if sig is None:
            break
        if sig in near_seen:
            near_groups.append({"kept_row": near_seen[sig] + 1, "dropped_row": i + 1, "key": list(sig),
                                "reason": "key-normalized match (case/space/unit spelling)"})
        else:
            near_seen[sig] = i
    return keep, exact_groups, near_groups


def find_out_of_range(values, profile_item):
    lo, hi = profile_item.get("valid_min"), profile_item.get("valid_max")
    if lo is None and hi is None:
        return []
    bad = []
    for i, v in enumerate(values):
        if v is None:
            continue
        try:
            x = float(v)
        except Exception:
            continue
        if (lo is not None and x < float(lo)) or (hi is not None and x > float(hi)):
            bad.append({"row": i + 1, "value": x})
    return bad


def write_csv(path, headers, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            w.writerow(r)


def rnd(x, n=6):
    try:
        return round(float(x), n)
    except Exception:
        return x


def analyze_table(table, rules, out_dir, rel_prefix):
    headers = table["headers"]
    rows = table["rows"]
    profile = infer_columns(table, rules)
    keep, exact_groups, near_groups = dedupe(rows, profile, headers, rules)

    flags = []
    cleaned_rows = []
    per_field = {}
    unit_map_global = {}
    for p in profile:
        j = p["index"]
        rec = {"field": p["name"], "type": p["declared_type"], "canonical_unit": p["canonical_unit"],
               "missing": 0, "below_lod": 0, "invalid": 0, "converted_units": 0,
               "out_of_range": 0, "issues": 0}
        col_vals = []
        for new_i, i in enumerate(keep):
            raw = rows[i][j]
            kind, num, unit = classify(raw)
            action = "kept_as_is"
            out = raw
            if kind == "missing":
                rec["missing"] += 1
                action = "left_empty_missing"
                out = ""
            elif kind == "below_lod":
                rec["below_lod"] += 1
                action = "left_empty_below_lod"
                out = ""
            elif kind == "invalid_sentinel":
                rec["invalid"] += 1
                action = "left_empty_invalid_sentinel"
                out = ""
            elif kind == "number":
                val = num
                if unit:
                    canon, factor = normalize_unit(unit)
                    if canon and factor is not None:
                        if canon != p["canonical_unit"] or abs(float(factor) - 1.0) > 1e-12:
                            val = num * float(factor)
                            rec["converted_units"] += 1
                            action = f"unit_converted:{unit}->{canon}"
                            unit_map_global.setdefault(p["name"], {})[unit] = {"to": canon, "factor": float(factor)}
                if p["canonical_unit"] and unit is None:
                    pass
                out = f"{val:.10g}" if isinstance(val, float) else str(val)
                out = out.rstrip("0").rstrip(".") if "." in out else out
            else:
                out = str(raw).strip()
            col_vals.append(None if out == "" else out)
            if action != "kept_as_is":
                flags.append({"row": new_i + 1, "source_row": i + 1, "field": p["name"],
                              "original": str(raw), "classification": kind, "action": action})
                rec["issues"] += 1
        oob = find_out_of_range([None if v is None else parse_number(v)[0] for v in col_vals], p)
        if oob:
            rec["out_of_range"] = len(oob)
            for item in oob[:50]:
                flags.append({"row": item["row"], "field": p["name"], "original": item["value"],
                              "classification": "out_of_range", "action": "flagged_left_unchanged"})
        per_field[p["name"]] = rec
        cleaned_rows.append(col_vals)

    # cleaned_rows currently holds one list per field (columns); transpose to rows
    cleaned_rows = [list(r) for r in zip(*cleaned_rows)] if cleaned_rows else []

    clean_path = os.path.join(out_dir, f"{rel_prefix}cleaned_{table['name']}.csv")
    write_csv(clean_path, headers, cleaned_rows)
    flags_path = os.path.join(out_dir, f"{rel_prefix}flags_{table['name']}.jsonl")
    with open(flags_path, "w", encoding="utf-8") as f:
        for fl in flags:
            f.write(json.dumps(fl, ensure_ascii=False) + "\n")

    return {
        "table": table["name"],
        "source_path": table.get("path"),
        "cleaned_path": clean_path,
        "flags_path": flags_path,
        "headers": headers,
        "rows_in": len(rows),
        "rows_out": len(cleaned_rows),
        "dropped_exact_duplicates": len(exact_groups),
        "dropped_near_duplicates": len(near_groups),
        "duplicate_groups": exact_groups,
        "near_duplicate_groups": near_groups,
        "fields": per_field,
        "unit_mappings": unit_map_global,
        "issue_count": len(flags),
        "source_encoding_note": table.get("note"),
        "source_sha256": sha256(table.get("path")) if table.get("path") else None,
    }


def verify_consistency(results, out_dir):
    """Re-read cleaned csv + flags and confirm report numbers."""
    problems = []
    for r in results:
        try:
            with open(r["cleaned_path"], "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
        except Exception as e:
            problems.append(f"{r['table']}: cleaned csv unreadable: {e}")
            continue
        if len(rows) != r["rows_out"]:
            problems.append(f"{r['table']}: rows_out={r['rows_out']} but csv has {len(rows)}")
        for field, rec in r["fields"].items():
            if field not in (r["headers"] or []):
                continue
            empties = sum(1 for row in rows if (row.get(field) or "").strip() == "")
            expected = rec["missing"] + rec["below_lod"] + rec["invalid"]
            if empties != expected:
                problems.append(f"{r['table']}.{field}: empty cells {empties} != reported sentinel {expected}")
        try:
            with open(r["flags_path"], "r", encoding="utf-8") as f:
                n_flags = sum(1 for _ in f)
            if n_flags != r["issue_count"]:
                problems.append(f"{r['table']}: flag lines {n_flags} != issue_count {r['issue_count']}")
        except Exception as e:
            problems.append(f"{r['table']}: flags unreadable: {e}")
    return problems


def adapt_contract_fields(contract_fields, payload):
    """Map artifact bundle to declared contract field names (best effort)."""
    out = {}
    lower = {k.lower(): v for k, v in payload.items()}
    aliases = {
        "cleaned": ["cleaned_tables", "cleaned_data", "clean_tables", "cleaned_files", "tables"],
        "quality": ["quality_report", "data_quality_report", "quality"],
        "rules": ["rules", "cleaning_rules", "rule_table", "field_rules"],
        "audit": ["audit", "audit_trail", "flags", "change_records"],
        "report": ["report", "summary", "data_quality_summary"],
        "evidence": ["evidence", "reproducibility", "verification"],
    }
    for f in contract_fields:
        fl = f.lower()
        hit = None
        for key, names in aliases.items():
            if any(n in fl for n in names):
                hit = key
                break
        if hit:
            out[f] = lower.get(hit)
        elif f in payload:
            out[f] = payload[f]
        else:
            out[f] = None
    return out


def build_result(case, case_path, source_files, results, consistency_problems, out_dir,
                 generic_payload, status, notes):
    contract_fields = []
    contract_raw = None
    if isinstance(case, dict):
        def find_contract(obj, d=0):
            if d > 6:
                return None
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if str(k).lower() in ("output_contract", "outputcontract", "result_contract"):
                        return v
                for v in obj.values():
                    if isinstance(v, (dict, list)):
                        r = find_contract(v, d + 1)
                        if r is not None:
                            return r
            elif isinstance(obj, list):
                for v in obj:
                    if isinstance(v, (dict, list)):
                        r = find_contract(v, d + 1)
                        if r is not None:
                            return r
            return None
        contract_raw = find_contract(case)
        if isinstance(contract_raw, dict):
            for k in ("required", "fields", "properties", "keys", "outputs"):
                if k in contract_raw and isinstance(contract_raw[k], list):
                    contract_fields.extend([x for x in contract_raw[k] if isinstance(x, str)])
            contract_fields.extend([k for k in contract_raw.keys()
                                    if k not in ("required", "fields", "properties", "keys", "outputs")])
        elif isinstance(contract_raw, list):
            contract_fields.extend([x for x in contract_raw if isinstance(x, str)])

    case_id = None
    if isinstance(case, dict):
        for k in ("case_id", "caseId", "id"):
            if k in case and isinstance(case[k], (str, int)):
                case_id = str(case[k])
                break
    payload = dict(generic_payload)
    result = {
        "case_id": case_id,
        "status": status,
        "summary": payload.get("summary", ""),
        "artifacts": payload.get("artifacts", []),
        "quality_report": payload.get("quality_report"),
        "rules": payload.get("rules"),
        "audit_trail": payload.get("audit"),
        "verification": payload.get("verification"),
        "evidence": {
            "case_file": os.path.abspath(case_path) if case_path else None,
            "case_sha256": sha256(case_path) if case_path else None,
            "source_files": source_files,
            "engine": "clean_tables.py",
            "consistency_checks": {
                "ok": not consistency_problems,
                "problems": consistency_problems,
            },
        },
        "uncertainty": payload.get("uncertainty", ""),
        "limitations": payload.get("limitations", ""),
        "change_records": payload.get("change_records", []),
        "notes": notes,
    }
    adapted = adapt_contract_fields([f for f in dict.fromkeys(contract_fields)], {
        "cleaned": payload.get("cleaned_paths"),
        "quality": payload.get("quality_report_path"),
        "rules": payload.get("rules_path"),
        "audit": payload.get("audit_path"),
        "report": payload.get("summary"),
        "evidence": result["evidence"],
    })
    result["contract_fields"] = adapted
    for k, v in adapted.items():
        if k not in result:
            result[k] = v
    return result


def run(case_path, out_dir, rules_path):
    os.makedirs(out_dir, exist_ok=True)
    case = None
    try:
        with open(case_path, "r", encoding="utf-8-sig") as f:
            case = json.load(f)
    except Exception:
        case = {}
    case_dir = os.path.dirname(os.path.abspath(case_path)) or "."
    rules = load_rules(rules_path)
    tables = []
    for p in discover_tables(case_dir):
        ext = os.path.splitext(p)[1].lower()
        if ext in SQLITE_EXT:
            tables.extend(read_sqlite_tables(p))
        elif ext in XLSX_EXT:
            t = read_xlsx_table(p)
            if t:
                tables.append(t)
        else:
            t = read_any_table(p)
            if t:
                tables.append(t)
    notes = []
    if not tables:
        notes.append("no table-like material discovered in case package")
        empty = {
            "case_id": None, "status": "failed", "summary": "No tabular input material was found.",
            "artifacts": [], "uncertainty": "Cannot clean tables that are not present in the case package.",
            "limitations": "This run produced no cleaned table.", "change_records": [],
        }
        with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
            json.dump(empty, f, ensure_ascii=False, indent=2)
        return 1

    import orders
    import measurements
    plan, fields, bindings, warnings = orders.load(case, case_dir, rules)
    declared = bool(plan.get("value_column") or plan.get("key") or
                    (len(plan.get("key_columns", [])) > 1 and not plan.get("fields")))
    results = []
    if declared:
        for table in tables:
            record = measurements.analyze(table, plan, out_dir, write_csv, warnings)
            if record:
                results.append(record)
        if not results:
            warnings.append("No matching measurement table")
            declared = False
        basis = plan.get("basis") or []
        for ref in ([basis] if isinstance(basis, str) else basis):
            if not os.path.isfile(os.path.join(case_dir, ref.split(":")[0])):
                warnings.append("Missing basis " + ref)
    if not results:
        results = [analyze_table(t, rules or plan, out_dir, "") for t in tables]
    notes.extend(warnings)
    consistency_problems = verify_consistency(results, out_dir)

    rules_out = []
    for r in results:
        rules_out.append({
            "table": r["table"],
            "fields": r["fields"],
            "unit_mappings": r["unit_mappings"],
            "key_columns": r.get("key_columns"),
            "dropped_exact_duplicates": r["dropped_exact_duplicates"],
            "dropped_near_duplicates": r["dropped_near_duplicates"],
        })
    rules_path_out = os.path.join(out_dir, "rules.json")
    with open(rules_path_out, "w", encoding="utf-8") as f:
        json.dump({"engine": "clean_tables.py", "policy": {
            "imputation": "none (by design; source values are never invented)",
            "missing": "classified as missing / below_lod / invalid then left empty",
            "duplicates": "exact + key-normalized near duplicates dropped, kept rows recorded",
            "units": "converted to canonical unit with reversible factor table",
            "out_of_range": "flagged, value retained unchanged",
        }, "tables": rules_out}, f, ensure_ascii=False, indent=2)

    quality = {
        "tables": [],
        "totals": {"rows_in": 0, "rows_out": 0, "issues": 0, "missing_cells": 0,
                   "below_lod_cells": 0, "invalid_cells": 0, "unit_conversions": 0,
                   "dropped_duplicates": 0, "out_of_range_cells": 0},
        "consistency": {"ok": not consistency_problems, "problems": consistency_problems},
    }
    for r in results:
        missing = sum(v["missing"] for v in r["fields"].values())
        below = sum(v["below_lod"] for v in r["fields"].values())
        invalid = sum(v["invalid"] for v in r["fields"].values())
        conv = sum(v["converted_units"] for v in r["fields"].values())
        oob = sum(v["out_of_range"] for v in r["fields"].values())
        quality["tables"].append({
            "table": r["table"],
            "source": r["source_path"],
            "rows_in": r["rows_in"],
            "rows_out": r["rows_out"],
            "dropped_duplicates": r["dropped_exact_duplicates"] + r["dropped_near_duplicates"],
            "missing_cells": missing,
            "below_lod_cells": below,
            "invalid_cells": invalid,
            "unit_conversions": conv,
            "out_of_range_cells": oob,
            "fields": r["fields"],
            "duplicate_groups": r["duplicate_groups"],
            "near_duplicate_groups": r["near_duplicate_groups"],
        })
        quality["totals"]["rows_in"] += r["rows_in"]
        quality["totals"]["rows_out"] += r["rows_out"]
        quality["totals"]["issues"] += r["issue_count"]
        quality["totals"]["missing_cells"] += missing
        quality["totals"]["below_lod_cells"] += below
        quality["totals"]["invalid_cells"] += invalid
        quality["totals"]["unit_conversions"] += conv
        quality["totals"]["out_of_range_cells"] += oob
        quality["totals"]["dropped_duplicates"] += r["dropped_exact_duplicates"] + r["dropped_near_duplicates"]
    if declared:
        for table, rec in zip(quality["tables"], results):
            for k in ("conflict_rows", "conflict_groups", "quarantined_rows", "states"):
                if k in rec:
                    table[k] = rec[k]
        for k in ("conflict_rows", "conflict_groups", "quarantined_rows"):
            quality["totals"][k] = sum(t.get(k, 0) for t in results)
    quality_path = os.path.join(out_dir, "quality_report.json")
    with open(quality_path, "w", encoding="utf-8") as f:
        json.dump(quality, f, ensure_ascii=False, indent=2)

    audit_path = os.path.join(out_dir, "audit_trail.json")
    with open(audit_path, "w", encoding="utf-8") as f:
        json.dump({"tables": [{"table": r["table"], "flags_file": r["flags_path"],
                               "duplicate_groups": r["duplicate_groups"],
                               "near_duplicate_groups": r["near_duplicate_groups"]} for r in results]},
                  f, ensure_ascii=False, indent=2)

    artifacts = []
    for r in results:
        artifacts.append({"path": os.path.relpath(r["cleaned_path"], out_dir), "kind": "cleaned_table",
                          "description": f"cleaned version of {r['table']}"})
        artifacts.append({"path": os.path.relpath(r["flags_path"], out_dir), "kind": "audit_flags",
                          "description": f"per-cell audit trail for {r['table']}"})
    artifacts += [
        {"path": "quality_report.json", "kind": "quality_report", "description": "field-level quality metrics"},
        {"path": "rules.json", "kind": "rules", "description": "explicit cleaning rules and unit mappings"},
        {"path": "audit_trail.json", "kind": "audit", "description": "duplicate groups and flag files"},
    ]

    status = "completed" if not consistency_problems else "partial"
    summary = (f"Cleaned {len(results)} table(s): {quality['totals']['rows_in']} rows in, "
               f"{quality['totals']['rows_out']} rows out; flagged {quality['totals']['issues']} cells; "
               f"dropped {quality['totals']['dropped_duplicates']} duplicate rows. No values were imputed.")
    payload = {
        "summary": summary,
        "artifacts": artifacts,
        "cleaned_paths": {r["table"]: os.path.relpath(r["cleaned_path"], out_dir) for r in results},
        "quality_report": quality,
        "quality_report_path": "quality_report.json",
        "rules": {"policy": "explicit", "tables": rules_out},
        "rules_path": "rules.json",
        "audit": {"tables": [{"table": r["table"], "flags": os.path.relpath(r["flags_path"], out_dir)} for r in results]},
        "audit_path": "audit_trail.json",
        "verification": {"consistency": quality["consistency"], "recount_from_cleaned_tables": "quality_report.json"},
        "uncertainty": ("Field-level rules were inferred from the data dictionary/workorder when present and from "
                        "observed value patterns otherwise; cells left empty mean missing/below-LOD/invalid and are "
                        "not imputed."),
        "limitations": ("No statistical imputation is performed by design; unit conversion only covers units "
                        "recognised in the case materials."),
        "change_records": [{"step": "discover", "detail": f"{len(tables)} table(s) discovered"},
                           {"step": "clean", "detail": summary},
                           {"step": "verify", "detail": "consistency checks " + ("passed" if not consistency_problems else "FAILED")}],
    }
    if declared:
        payload["summary"] = (f"Retained {quality['totals']['rows_out']} of {quality['totals']['rows_in']} "
                              f"measurement rows, including {quality['totals']['conflict_rows']} conflict rows. "
                              f"Removed {quality['totals']['dropped_duplicates']} equivalent duplicates. "
                              f"Left {quality['totals']['out_of_range_cells']} out-of-range values blank.")
        if not plan.get("value_column"):
            payload["summary"] = payload["summary"].replace("measurement rows", "rows")
        payload["change_records"][1]["detail"] = payload["summary"]
        payload["rules"].update(measurements=plan, policy={
            "units": "decimal conversion before bounds",
            "missing": "missing, censored, invalid and out-of-range values left blank",
            "duplicates": "equivalent rows per declared key policy, retain and flag conflicts"})
        for rec, audit in zip(results, payload["audit"]["tables"]):
            if "states" in rec:
                for kind in ("ledger", "quarantine"):
                    name = f"{kind}_{rec['table']}.jsonl"
                    artifacts.append(dict(path=name, kind=kind, description="source and cleaned observations"))
                    audit[kind] = name
                audit["duplicate_groups"] = rec["duplicate_groups"]
                audit["near_duplicate_groups"] = rec["near_duplicate_groups"]
        for path, data in ((rules_path_out, payload["rules"]), (audit_path, payload["audit"])):
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
    result = build_result(case, case_path, [
        {"path": t.get("path"), "sha256": sha256(t.get("path"))} for t in tables if t
    ], results, consistency_problems, out_dir, payload, status, notes)
    if declared or bindings or notes or fields:
        for name in result["contract_fields"]:
            if name not in payload and name not in ("case_id", "status", "notes", "contract_fields", "evidence", "audit_trail"):
                result.pop(name, None)
        orders.deliver(result, fields, bindings, notes)
        status = result["status"]
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(json.dumps({"ok": status == "completed", "status": status, "tables": len(results),
                      "rows_in": quality["totals"]["rows_in"], "rows_out": quality["totals"]["rows_out"],
                      "issues": quality["totals"]["issues"],
                      "consistency_problems": consistency_problems}, ensure_ascii=False, indent=2))
    return 0


def self_test():
    tmp = os.path.join(os.getcwd(), "_clean_selftest")
    case_dir = os.path.join(tmp, "case")
    out_dir = os.path.join(tmp, "out")
    for d in (tmp, case_dir, out_dir):
        os.makedirs(d, exist_ok=True)
    with open(os.path.join(case_dir, "case.json"), "w", encoding="utf-8") as f:
        json.dump({"case_id": "selftest-001",
                   "output_contract": {"required": ["cleaned_tables", "quality_report", "rules"]},
                   "materials": [{"path": "measurements.csv"}]}, f)
    with open(os.path.join(case_dir, "measurements.csv"), "w", encoding="utf-8", newline="") as f:
        f.write("sample_id,concentration,note\n")
        f.write("S001,1.0 mg/L,ok\n")
        f.write("S002,  ,missing reading\n")
        f.write("S003,-999,invalid sentinel\n")
        f.write("S004,2.5 ug/mL,unit spelling\n")
        f.write("s001,1.0 mg/L,duplicate of first row\n")
        f.write("S006,ND,below lod\n")
        f.write("S007,8.0 mg/L,ok\n")
    rc = run(os.path.join(case_dir, "case.json"), out_dir, None)
    print("self-test rc:", rc)
    result = os.path.join(out_dir, "result.json")
    ok = os.path.exists(result)
    if ok:
        with open(result, encoding="utf-8") as f:
            data = json.load(f)
        print("status:", data.get("status"), "case_id:", data.get("case_id"))
        print("contract fields:", list(data.get("contract_fields", {}).keys()))
    print("out_dir:", out_dir)
    return rc == 0 and ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--rules", default=None)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        try:
            sys.exit(0 if self_test() else 1)
        except Exception:
            traceback.print_exc()
            sys.exit(1)
    try:
        sys.exit(run(args.case, args.out, args.rules))
    except Exception as exc:
        traceback.print_exc()
        try:
            os.makedirs(args.out, exist_ok=True)
            with open(os.path.join(args.out, "result.json"), "w", encoding="utf-8") as f:
                json.dump({"case_id": None, "status": "failed",
                           "summary": "clean_tables.py crashed; see stderr",
                           "error": repr(exc), "uncertainty": "no artifact produced"}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        sys.exit(1)
