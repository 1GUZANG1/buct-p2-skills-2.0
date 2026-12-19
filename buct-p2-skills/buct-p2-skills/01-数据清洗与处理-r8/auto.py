"""Optional one-command entry point around the cleaning scripts."""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
from review import read, review


def invoke(script, *args):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / script), *args],
                          stdout=subprocess.PIPE, env=dict(os.environ, PYTHONUTF8="1"))


def signature(path):
    if path.exists():
        info = path.stat()
        return info.st_mtime_ns, info.st_size, info.st_ino


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    parser.add_argument("--input", "--in", "--input-dir", type=Path, default="/input")
    parser.add_argument("--output", "--out", "--output-dir", type=Path, default="/app/output")
    parser.add_argument("--work", "--work-dir", type=Path)
    parser.add_argument("--rules", "--plan", "--override", type=Path)
    args, _ = parser.parse_known_args()  # bare invocation, auto and run are equivalent
    source, output = args.input.resolve(), args.output.resolve()
    case = source / "case.json"
    target = output / "result.json"
    warnings = []
    options = []
    if args.work:
        try:
            args.work.mkdir(parents=True, exist_ok=True)
            probe = invoke("case_probe.py", "--case", case, "--input-dir", source)
            if probe.returncode == 0:
                (args.work / "case_probe.json").write_bytes(probe.stdout)
            else:
                warnings.append("Input probe failed")
        except OSError as exc:
            warnings.append("Unable to save work inventory: " + str(exc))
    if args.rules:
        try:
            plan = read(args.rules)
            if not isinstance(plan, dict) or not ("fields" in plan or "key_columns" in plan or "key" in plan or "value_column" in plan or "metrics" in plan or "cleaning_rules" in plan):
                raise ValueError("expected v1 fields or key_columns")
            fields, keys = plan.get("fields", {}), plan.get("key_columns", [])
            if not isinstance(fields, dict) or not all(isinstance(v, dict) for v in fields.values()):
                raise ValueError("invalid fields")
            if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
                raise ValueError("invalid key_columns")
            for field in fields.values():
                for name in ("valid_min", "valid_max", "unit_factor"):
                    if field.get(name) is not None:
                        float(field[name])
            options = ["--rules", args.rules]
        except (ValueError, TypeError, OverflowError, OSError) as exc:
            warnings.append("Plan skipped, used inference: " + str(exc))

    before = signature(target)
    engine = invoke("clean_tables.py", "--case", case, "--out", output, *options)
    if signature(target) in (None, before):
        print(json.dumps({"error": "No fresh result.json", "exit": engine.returncode}))
        return 1
    result = read(target)
    if result["status"] == "failed":
        try:
            result["case_id"] = read(case).get("case_id", result.get("case_id"))
        except (OSError, ValueError, AttributeError):
            pass
    else:
        try:
            audit = review(source, output)
            result["verification"]["readback"] = audit
            warnings.extend(audit["warnings"] + audit["errors"])
            for name, value in audit["bindings"].items():
                if result.get(name) is None:
                    result[name] = result["contract_fields"][name] = value
                    audit["unresolved"].remove(name)
                    result["change_records"].append(dict(step="bind", detail=name + " from CSV row count"))
            if audit["unresolved"]:
                warnings.append("Unresolved fields: " + ", ".join(audit["unresolved"]))
        except (csv.Error, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            warnings.append("Incomplete readback: " + str(exc))

    try:
        covered = {Path(item["path"]).resolve() for item in result.get("evidence", {}).get("source_files", [])}
        for path in source.rglob("*"):
            if path.suffix.lower() in (".xlsx", ".xlsm") and path.resolve() not in covered:
                warnings.append("Workbook skipped, check openpyxl and file format: " + path.name)
    except (OSError, TypeError) as exc:
        warnings.append("Could not check workbook coverage: " + str(exc))

    def save():
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    save()
    check = invoke("verify_contract.py", "--case", case, "--result", target,
                   "--json-out", output / "contract_check.json")
    if check.returncode:
        warnings.append("Contract verification failed. Inspect contract_check.json.")
    if warnings:
        if result["status"] == "completed":
            result["status"] = "partial"
        result["uncertainty"] = " ".join([result.get("uncertainty", ""), *warnings])
        save()
    print(json.dumps(dict(result=str(target), status=result["status"],
                          contract_ok=check.returncode == 0, warnings=warnings)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
