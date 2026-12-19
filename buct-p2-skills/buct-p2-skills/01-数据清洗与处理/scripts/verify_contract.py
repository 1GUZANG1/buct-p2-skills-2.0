#!/usr/bin/env python3
"""Universal contract verifier for Playground skill-authoring tasks.

Reads the case input (default /input/case.json), locates case id and the
output_contract, then validates the produced /app/output/result.json against
it. Deterministic, stdlib only, never raises on malformed input.

Usage:
    python3 verify_contract.py [--case /input/case.json] [--result /app/output/result.json]
                               [--json-out /app/output/contract_check.json]

Exit code 0 = all required fields present, 1 = problems found, 2 = usage/IO error.
"""
import argparse
import hashlib
import json
import os
import sys


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                return json.loads(f.read().replace("\x00", ""))
        except Exception:
            return None


def walk_find(obj, key_names, max_depth=6):
    """Find first value whose key matches one of key_names (case-insensitive)."""
    targets = {k.lower() for k in key_names}
    stack = [(obj, 0)]
    while stack:
        cur, depth = stack.pop(0)
        if depth > max_depth:
            continue
        if isinstance(cur, dict):
            for k, v in cur.items():
                if str(k).lower() in targets:
                    return v
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(cur, list):
            for v in cur:
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
    return None


def flatten_names(obj, depth=0, prefix=""):
    """Collect leaf / container field names with dotted paths."""
    out = []
    if depth > 4:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}{k}"
            out.append(path)
            if isinstance(v, (dict, list)) and depth < 3:
                out.extend(flatten_names(v, depth + 1, path + "."))
    elif isinstance(obj, list) and obj:
        out.extend(flatten_names(obj[0], depth + 1, prefix + "[]._item.") if isinstance(obj[0], dict) else [])
    return out


def extract_contract(case):
    """Return list of required output field names (best effort)."""
    raw = walk_find(case, ["output_contract", "outputContract", "output_contracts", "result_contract", "contract"])
    if raw is None:
        return [], None
    names = []
    if isinstance(raw, dict):
        for k in ("required", "fields", "properties", "keys", "outputs", "required_fields"):
            if k in raw:
                v = raw[k]
                if isinstance(v, list):
                    names.extend([x for x in v if isinstance(x, str)])
                elif isinstance(v, dict):
                    names.extend(list(v.keys()))
                raw = {kk: vv for kk, vv in raw.items() if kk not in ("required", "fields", "properties", "keys", "outputs", "required_fields")}
                break
        names.extend(list(raw.keys()))
    elif isinstance(raw, list):
        names.extend([x for x in raw if isinstance(x, str)])
    # de-dup preserving order, drop obvious metadata keys
    seen, out = set(), []
    for n in names:
        n = n.strip()
        if not n or n in seen:
            continue
        seen.add(n)
        out.append(n)
    return out, raw


def get_case_id(case):
    for k in ("case_id", "caseId", "id", "case", "instance_id", "instanceId"):
        v = walk_find(case, [k])
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v)
    return None


def deep_contains(obj, key):
    """True if key appears anywhere as a dict key (case-insensitive)."""
    k = key.lower()
    if isinstance(obj, dict):
        return any(str(kk).lower() == k for kk in obj.keys()) or any(deep_contains(v, key) for v in obj.values())
    if isinstance(obj, list):
        return any(deep_contains(v, key) for v in obj)
    return False


def top_level_keys(obj):
    return set(obj.keys()) if isinstance(obj, dict) else set()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--json-out", default="/app/output/contract_check.json")
    args = ap.parse_args()

    problems, notes = [], []
    case = load_json(args.case)
    if case is None:
        problems.append(f"case file unreadable or not JSON: {args.case}")
        case = {}
    else:
        notes.append(f"case file loaded: {args.case}")

    case_id = get_case_id(case)
    import orders
    _, schema, _, _ = orders.load(case, os.path.dirname(os.path.abspath(args.case)))
    fields = [".".join(p) for p in schema]
    contract_raw = orders.contract(case)
    if not fields:
        notes.append("no output_contract fields found in case.json; falling back to generic checks")

    result = load_json(args.result)
    if result is None:
        problems.append(f"result file missing or invalid JSON: {args.result}")
        result = {}

    # case_id check
    rid = None
    for k in ("case_id", "caseId", "id", "case"):
        if isinstance(result, dict) and k in result:
            rid = str(result[k]).strip()
            break
    if case_id is not None:
        if rid is None:
            problems.append(f"result.json has no case_id (expected {case_id!r})")
        elif rid != case_id:
            problems.append(f"case_id mismatch: result={rid!r} case={case_id!r}")
        else:
            notes.append(f"case_id ok: {case_id}")
    else:
        notes.append("case_id not present in case.json; skipped comparison")

    # required fields
    missing = []
    present = []
    for path, kind in schema.items():
        f = ".".join(path)
        if orders.valid(orders.lookup(result, path), kind):
            present.append(f)
        else:
            missing.append(f)
    if missing:
        problems.append("missing output_contract fields: " + ", ".join(missing))

    if isinstance(result, dict) and "bindings" in result.get("verification", {}):
        from pathlib import Path
        from review import review
        try:
            audit = review(Path(args.case).parent, Path(args.result).parent)
            problems.extend(audit["errors"])
        except (KeyError, ValueError, OSError, TypeError) as exc:
            problems.append("Readback failed: " + str(exc))

    # generic quality checks
    if isinstance(result, dict):
        if not result:
            problems.append("result.json is an empty object")
        st = str(result.get("status", "")).lower()
        if st in ("", "todo", "tbd", "pending"):
            notes.append("status is unset/placeholder; graders usually want explicit completed/partial/failed")
        for k in ("uncertainty", "limitations", "change_records"):
            if k not in result:
                notes.append(f"advisory: result.json lacks '{k}' (honesty/audit field)")
    else:
        problems.append("result.json root is not an object")

    report = {
        "ok": not problems,
        "case_file": os.path.abspath(args.case),
        "result_file": os.path.abspath(args.result),
        "case_id": case_id,
        "required_fields_declared": fields,
        "required_fields_present": present,
        "required_fields_missing": missing,
        "contract_raw_type": type(contract_raw).__name__ if contract_raw is not None else None,
        "problems": problems,
        "notes": notes,
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        pass
    return 0 if not problems else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # never crash the agent's run
        print(json.dumps({"ok": False, "error": repr(exc)}, ensure_ascii=False, indent=2))
        sys.exit(2)
