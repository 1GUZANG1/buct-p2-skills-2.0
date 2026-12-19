"""Read-only cross-check of v1 outputs and explicit row-count bindings."""
import argparse
import csv
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def review(source, output):
    result = read(output / "result.json")
    report = read(output / "quality_report.json")
    errors, warnings, counts = [], [], {}
    if report != result["quality_report"]:
        errors.append("Embedded and saved reports differ")
    for artifact in result["artifacts"]:
        if not (output / artifact["path"]).is_file():
            errors.append("Missing " + artifact["path"])
    tables = report["tables"]
    for table in tables:
        name = table["table"]
        with (output / ("cleaned_" + name + ".csv")).open(
                encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream)
            blanks = dict.fromkeys(table["fields"], 0)
            if rows.fieldnames != list(blanks) or name in counts:
                errors.append(name + ": ambiguous header or table name")
            n = 0
            for row in rows:
                n += 1
                if None in row or None in row.values():
                    errors.append(name + ": ragged row " + str(n))
                for key in blanks:
                    blanks[key] += row.get(key) == ""
        counts[name] = n
        if n != table["rows_out"] or table["rows_in"] - n != table["dropped_duplicates"]:
            errors.append(name + ": row totals differ")
        for key, field in table["fields"].items():
            if blanks[key] != sum(field[k] for k in ("missing", "below_lod", "invalid")):
                errors.append(name + "." + key + ": blank count differs")
    for key in ("rows_in", "rows_out", "dropped_duplicates"):
        if sum(t[key] for t in tables) != report["totals"][key]:
            errors.append("Incorrect total " + key)

    import orders
    from collections import Counter
    _, schema, bindings, _ = orders.load(read(source / "case.json"), source)
    unresolved = []
    measured = dict(report["totals"], output_rows=sum(counts.values()),
                    input_rows=sum(t["rows_in"] for t in tables), summary=result["summary"])
    if "conflict_rows" in report["totals"]:
        for key in ("conflict_rows", "conflict_groups", "quarantined_rows", "missing_cells",
                    "below_lod_cells", "invalid_cells", "out_of_range_cells", "unit_conversions"):
            measured[key] = sum(t.get(key, 0) for t in tables)
            if measured[key] != report["totals"][key]:
                errors.append("Incorrect total " + key)
        for key, filename in (("rules", "rules.json"), ("audit_trail", "audit_trail.json")):
            if read(output / filename) != result[key]:
                errors.append("Inconsistent " + key)
        issues = 0
        for t in tables:
            name = t["table"]
            def lines(prefix):
                path = output / f"{prefix}_{name}.jsonl"
                return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
            ledger, flags, quarantine = map(lines, ("ledger", "flags", "quarantine"))
            issues += len(flags)
            for field, total in (("missing", "missing_cells"), ("invalid", "invalid_cells"),
                                 ("below_lod", "below_lod_cells"), ("converted_units", "unit_conversions"),
                                 ("out_of_range", "out_of_range_cells")):
                if sum(f[field] for f in t["fields"].values()) != t[total]:
                    errors.append(name + ": inconsistent field totals for " + total)
            expected_quarantine = [e for e in ledger if e["disposition"] == "conflict" or
                                   (e["disposition"] == "keep" and e["classification"] in
                                    ("unknown_unit", "unknown_metric", "invalid_number", "invalid_rule"))]
            if quarantine != expected_quarantine:
                errors.append(name + ": inconsistent quarantine")
            kept = [e for e in ledger if e["disposition"] != "duplicate"]
            conflicts = [e for e in kept if e["disposition"] == "conflict"]
            states = Counter(e["classification"] for e in kept)
            with (output / f"cleaned_{name}.csv").open(encoding="utf-8-sig", newline="") as stream:
                if list(csv.DictReader(stream)) != [e["cleaned"] for e in kept]:
                    errors.append(name + ": cleaned values differ from ledger")
            if (len(ledger) != t["rows_in"] or states != t["states"]
                    or len(conflicts) != t["conflict_rows"] or len(quarantine) != t["quarantined_rows"]
                    or len({tuple(e["key"]) for e in conflicts}) != t["conflict_groups"]
                    or states["out_of_range"] != t["out_of_range_cells"]
                    or states["converted"] != t["unit_conversions"]
                    or states["censored"] != t["below_lod_cells"]
                    or states["missing"] != sum(f["missing"] for f in t["fields"].values() if f["type"] == "numeric")
                    or len(flags) != len(kept) - states["kept"] + len(conflicts)):
                errors.append(name + ": ledger totals differ")
        if issues != report["totals"]["issues"]:
            errors.append("Incorrect issue count")
    for path, kind in schema.items():
        key = ".".join(path)
        value = orders.lookup(result, path)
        if not orders.valid(value, kind):
            unresolved.append(key)
        mirror = orders.lookup(result["contract_fields"], path)
        if "bindings" in result["verification"] and (type(mirror) != type(value) or mirror != value):
            errors.append(key + ": inconsistent contract_fields")
        leaf = path[-1].casefold()
        binding = bindings.get(key.casefold(), bindings.get(leaf, result["verification"].get("bindings", {}).get(key)))
        if binding in measured and (value != measured[binding] or type(value) != type(measured[binding])):
            errors.append(key + ": inconsistent binding")
    return dict(rows=counts, errors=errors, warnings=warnings, bindings={}, unresolved=unresolved)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--output", type=Path, default=Path("/app/output"))
    args = parser.parse_args()
    audit = review(args.input, args.output)
    print(json.dumps(audit, indent=2))
    raise SystemExit(int(bool(audit["errors"] or audit["unresolved"])))
