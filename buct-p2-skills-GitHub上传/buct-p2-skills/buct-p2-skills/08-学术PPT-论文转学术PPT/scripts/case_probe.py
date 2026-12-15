#!/usr/bin/env python3
"""Case probe: inventory /input and summarize case.json before any work.

Usage:
    python3 case_probe.py [--case /input/case.json] [--input-dir /input]

Prints a compact JSON inventory: case ids, contract field names, materials
file list with sizes and detected encodings, and any text hints found in
case.json. Stdlib only; never raises on malformed input.
"""
import argparse
import json
import os
import sys

TEXT_EXT = {".md", ".txt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".tex", ".py", ".tsv", ".dat"}


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def sniff_encoding(path, nbytes=65536):
    try:
        with open(path, "rb") as f:
            b = f.read(nbytes)
    except Exception:
        return "unreadable"
    if b.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            b.decode(enc)
            return enc
        except Exception:
            continue
    return "unknown"


def walk_files(root, max_files=200):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "node_modules")]
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            try:
                st = os.stat(p)
            except Exception:
                continue
            out.append({
                "path": os.path.relpath(p, root),
                "bytes": st.st_size,
                "ext": os.path.splitext(fn)[1].lower(),
                "encoding": sniff_encoding(p) if os.path.splitext(fn)[1].lower() in TEXT_EXT or st.st_size < 200000 else "binary",
            })
            if len(out) >= max_files:
                return out
    return out


def find_contract(obj, depth=0):
    if depth > 6:
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in ("output_contract", "outputcontract", "output_contracts", "result_contract"):
                return v
        for v in obj.values():
            if isinstance(v, (dict, list)):
                r = find_contract(v, depth + 1)
                if r is not None:
                    return r
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, (dict, list)):
                r = find_contract(v, depth + 1)
                if r is not None:
                    return r
    return None


def find_case_id(obj, depth=0):
    if depth > 6:
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in ("case_id", "caseid") and isinstance(v, (str, int)):
                return str(v)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                r = find_case_id(v, depth + 1)
                if r is not None:
                    return r
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, (dict, list)):
                r = find_case_id(v, depth + 1)
                if r is not None:
                    return r
    return None


def top_keys(obj, depth=0):
    if depth > 2 or not isinstance(obj, dict):
        return []
    keys = list(obj.keys())
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input-dir", default="/input")
    args = ap.parse_args()

    case = load_json(args.case)
    files = walk_files(args.input_dir) if os.path.isdir(args.input_dir) else []
    contract = find_contract(case) if case is not None else None
    fields = []
    if isinstance(contract, dict):
        for k in ("required", "fields", "properties", "outputs"):
            if k in contract and isinstance(contract[k], list):
                fields.extend([x for x in contract[k] if isinstance(x, str)])
        fields.extend([k for k in contract.keys() if k not in ("required", "fields", "properties", "outputs")])
    elif isinstance(contract, list):
        fields = [x for x in contract if isinstance(x, str)]

    probe = {
        "case_path": os.path.abspath(args.case),
        "case_loaded": case is not None,
        "case_id": find_case_id(case) if case is not None else None,
        "case_top_keys": top_keys(case) if case is not None else [],
        "output_contract_found": contract is not None,
        "output_contract_fields": fields,
        "input_files": files,
        "input_file_count": len(files),
        "hint": "Read task.md and every text material before writing anything. "
                "Use the exact case_id from case.json. Produce /app/output/result.json "
                "with every output_contract field, plus honest status/uncertainty/change_records.",
    }
    print(json.dumps(probe, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({"ok": False, "error": repr(exc)}, ensure_ascii=False, indent=2))
        sys.exit(2)
