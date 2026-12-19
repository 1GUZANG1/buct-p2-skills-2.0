"""verify_contract.py - standalone contract conformance checker.

Usage:
    python3 -B scripts/verify_contract.py result.json --contract contract.json \
        [--case-id CASE] [--output-dir DIR] [--json]

The checker reads result.json from disk.  It accepts the five contract shapes
supported by core.normalize_contract (required list + properties, fields list,
bare list, output_fields mapping, nested JSON-schema properties).  Missing
required fields and wrong JSON types are failures; optional absent fields are
warnings.  A non-empty case_id must be preserved exactly.
"""

import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import normalize_contract, _type_name, _nested_values


def _type_ok(value, t):
    if value is None:
        return True
    t = str(t or "").lower()
    if t in ("", "any"):
        return True
    if t in ("string", "str", "text", "path", "file", "filename"):
        return isinstance(value, str)
    if t in ("integer", "int"):
        return isinstance(value, int) and not isinstance(value, bool)
    if t in ("number", "float"):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t in ("boolean", "bool"):
        return isinstance(value, bool)
    if t in ("array", "list"):
        return isinstance(value, list)
    if t in ("object", "dict"):
        return isinstance(value, dict)
    return True


def _nested(value, schema, path, failures, warnings):
    if not isinstance(schema, dict) or value is None:
        return
    t = _type_name(schema)
    if t in ("object", "dict") and isinstance(value, dict):
        for name, sub in (schema.get("properties") or {}).items():
            if name not in value:
                warnings.append("%s.%s: nested field absent" % (path, name))
            else:
                _nested(value[name], sub, path + "." + name, failures, warnings)
    elif t in ("array", "list") and isinstance(value, list):
        item_schema = schema.get("items") or {}
        if isinstance(item_schema, dict):
            for i, item in enumerate(value[:100]):
                _nested(item, item_schema, "%s[%d]" % (path, i), failures, warnings)


def check(result, contract, case_id=""):
    failures, warnings, fields = [], [], []
    if case_id:
        if str(result.get("case_id")) != str(case_id):
            failures.append("case_id: expected %r, found %r" % (case_id, result.get("case_id")))
        else:
            fields.append({"field": "case_id", "ok": True})
    specs = normalize_contract(contract) if contract is not None else []
    for spec in specs:
        name, path = spec["name"], spec["path"]
        if "." in path or "[]" in path:
            values, ok = _nested_values(result, path)
            present = bool(ok and values and all(v is not None for v in values))
            required = spec.get("required", True)
            fields.append({"field": path, "required": required, "present": present, "ok": present})
            if not present:
                (failures if required else warnings).append(
                    "%s: nested field missing" % path)
            continue
        present = name in result
        value = result.get(name)
        required = spec.get("required", True)
        if not present:
            item = {"field": name, "required": required, "present": False, "ok": not required}
            (failures if required else warnings).append(
                "%s: required field missing" % name if required else "%s: optional field absent" % name)
            fields.append(item)
            continue
        ok = _type_ok(value, spec.get("type"))
        item = {"field": name, "required": required, "present": True, "type": spec.get("type"),
                "value_type": type(value).__name__, "ok": ok}
        fields.append(item)
        if not ok:
            failures.append("%s: expected %s, found %s" % (name, spec.get("type"), type(value).__name__))
        if value is None and required:
            failures.append("%s: required field is null" % name)
        _nested(value, spec.get("schema") or {}, name, failures, warnings)
    return {
        "schema": "academic-slides/contract-check/1.0",
        "passed": not failures,
        "failures": failures,
        "warnings": warnings,
        "fields": fields,
        "spec_count": len(specs),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check result.json against an output contract")
    ap.add_argument("result")
    ap.add_argument("--contract", default="")
    ap.add_argument("--case-id", default="")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = json.loads(Path(args.result).read_text(encoding="utf-8"))
    contract = None
    if args.contract:
        contract = json.loads(Path(args.contract).read_text(encoding="utf-8"))
    report = check(result, contract, args.case_id)
    # optional artifact sanity: every string ending in .pptx must exist
    if args.output_dir:
        missing = []
        for item in result.get("artifacts") or []:
            if isinstance(item, dict) and item.get("path"):
                if not (Path(args.output_dir) / item["path"]).exists():
                    missing.append(item["path"])
        if missing:
            report["failures"].append("missing artifact(s): %s" % ", ".join(missing))
            report["passed"] = False
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("passed") else 3


if __name__ == "__main__":
    raise SystemExit(main())
