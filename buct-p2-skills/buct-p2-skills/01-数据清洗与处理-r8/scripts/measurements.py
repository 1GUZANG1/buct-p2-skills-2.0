"""Declared measurement tables only. Source indices count data rows from one."""
from collections import defaultdict, Counter
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path


def fold(x):
    return str(x).strip().casefold()


def number(x):
    n = Decimal(str(x))
    if not n.is_finite() or abs(n.adjusted()) > 1000:
        raise ValueError("invalid magnitude")
    return n


def canonical(spec):
    units = spec.get("units", {})
    return spec.get("canonical_unit") or spec.get("unit") or (
        units.get("canonical", "") if isinstance(units, dict) else "")


def convert(raw, unit, spec, separated):
    units = spec.get("units", {})
    target = canonical(spec)
    missing = {fold(k): v for k, v in spec.get("missing", {}).items()}
    if fold(raw) in missing or fold(raw) in ("", "na", "n/a", "null", "nd", "none"):
        return "missing", "", unit, None, missing.get(fold(raw), "missing")
    if raw.startswith(("<", ">", "≤", "≥")):
        return "censored", "", unit, None, raw
    try:
        value = number(raw)
    except (InvalidOperation, ValueError):
        return "invalid_number", "", unit, None, raw
    factors = {fold(target): Decimal(1)}
    for mapping in (units.get("factors", units), spec.get("factors", {})):
        for k, v in mapping.items():
            if k == "canonical":
                continue
            factor = number(v["factor"] if isinstance(v, dict) else v)
            if factor <= 0 or factors.setdefault(fold(k), factor) != factor:
                raise ValueError("ambiguous conversion")
    source = unit if separated else target
    if (separated and not (source and target)) or fold(source) not in factors:
        return "unknown_unit", "", unit, None, unit
    factor = factors[fold(source)]
    with localcontext() as ctx:
        ctx.prec = len(value.as_tuple().digits) + len(factor.as_tuple().digits)
        value *= factor
    bounds = spec.get("bounds", {})
    limits = {**spec, **bounds}
    low = limits.get("min", limits.get("valid_min"))
    high = limits.get("max", limits.get("valid_max"))
    if low is not None and high is not None and number(low) > number(high):
        raise ValueError("reversed bounds")
    outside = False
    for side, limit in (("min", low), ("max", high)):
        if limit is None:
            continue
        inclusive = limits.get(side + "_inclusive", limits.get("inclusive_" + side, True))
        if limits.get(side + "_exclusive") or limits.get("exclusive_" + side):
            inclusive = False
        if type(inclusive) is not bool:
            raise ValueError("expected boolean endpoint")
        bound = number(limit)
        outside |= (value < bound if side == "min" else value > bound) or (value == bound and not inclusive)
    state = "out_of_range" if outside else "converted" if separated and unit != target else "kept"
    return state, "" if outside else str(value), target, str(factor), str(value)


def analyze(table, plan, directory, write_csv, notes):
    headers = table["headers"]
    names = {fold(h): h for h in headers}
    def column(k):
        return names.get(fold(k)) if k else None

    value = column(plan.get("value_column"))
    metric = column(plan.get("metric_column"))
    if (plan.get("value_column") and not value) or (plan.get("metric_column") and not metric):
        return None
    keys = plan.get("key", plan.get("key_columns", []))
    keys = [column(k) for k in ([keys] if isinstance(keys, str) else keys)]
    if not value and None in keys:
        return None
    if None in keys or len(names) != len(headers):
        notes.append("Ambiguous headers or missing key in " + table["name"])
        keys = []
    supplied = plan.get("metrics", {"value": {}})
    specs = {fold(k): v for k, v in supplied.items()} if isinstance(supplied, dict) else {}
    if not specs or len(specs) != len(supplied):
        notes.append("Missing or ambiguous metric definitions")
        specs = {}
    groups = defaultdict(dict)
    exact, near, ledger, kept = [], [], [], []
    mappings = {}
    policy = plan.get("deduplicate", "first")
    if policy not in ("first", "none", False):
        notes.append("Unsupported duplicate policy, preserved rows")
    for i, cells in enumerate(table["rows"], 1):
        raw = dict(zip(headers, cells))
        row = {k: "" if v is None else str(v).strip() for k, v in raw.items()}
        label = fold(row[metric]) if metric else next(iter(specs)) if len(specs) == 1 else ""
        spec = specs.get(label)
        unit_col = None
        state, detail, factor = "unknown_metric", label, None
        if not value:
            state, detail = "kept", ""
        elif isinstance(spec, dict):
            spec = {**plan, **spec}
            uc = spec.get("unit_column")
            unit_col = column(uc)
            try:
                if uc and not unit_col:
                    raise ValueError("missing unit column")
                state, row[value], unit, factor, detail = convert(row[value], row.get(unit_col, ""), spec, bool(uc))
                if unit_col:
                    row[unit_col] = unit
                    if factor:
                        mappings.setdefault(label, {})[str(raw[unit_col])] = dict(to=unit, factor=factor)
            except (ValueError, InvalidOperation, TypeError, AttributeError, KeyError) as exc:
                state, detail = "invalid_rule", str(exc)
        if state in ("unknown_metric", "unknown_unit", "invalid_number", "invalid_rule"):
            row[value] = ""
            notes.append(f"{table['name']} row {i} {state} ({detail})")
        key = tuple(fold(row[k]) if plan.get("fold_key") else row[k] for k in keys)
        if keys and not all(key):
            notes.append(f"Incomplete key at row {i}")
        # Compare before blanking can collapse distinct invalid observations.
        signature = tuple((number(detail) if k == value and factor else (type(raw[k]).__name__, str(raw[k])))
                          if k != unit_col or not factor else row[k]
                          for k in headers if k not in keys)
        entry = dict(source_row=i, original=raw, cleaned=row, key=key, classification=state,
                     detail=detail, factor=factor, disposition="keep")
        ledger.append(entry)
        group = groups[key] if keys and all(key) else {}
        prior = group.get(signature)
        if prior and policy == "first":
            entry.update(disposition="duplicate", kept_source_row=prior["source_row"])
            (exact if prior["original"] == raw else near).append(
                dict(kept=prior["source_row"], dropped=i, key=key))
            continue
        group.setdefault(signature, entry)
        entry["row"] = len(kept) + 1
        kept.append(entry)

    conflicts = {k for k, group in groups.items() if len(group) > 1}
    if conflicts:
        notes.append(f"{len(conflicts)} conflicting keys in {table['name']}, review quarantine")
    flags, quarantine = [], []
    for e in kept:
        kinds = []
        if e["classification"] != "kept":
            kinds.append(e["classification"])
        if e["key"] in conflicts:
            e["disposition"] = "conflict"
            kinds.append("conflict")
        if e["disposition"] == "conflict" or e["classification"] in (
                "unknown_unit", "unknown_metric", "invalid_number", "invalid_rule"):
            quarantine.append(e)
        for kind in kinds:
            flags.append(dict(row=e["row"], source_row=e["source_row"], field=value,
                              original=e["original"].get(value), classification=kind,
                              action="review" if kind == "conflict" else "converted" if kind == "converted" else "left_empty",
                              detail=e["detail"], key=e["key"]))
    counts = Counter(e["classification"] for e in kept)
    fields = {}
    for h in headers:
        blanks = sum(not e["cleaned"][h] for e in kept)
        rec = dict(field=h, type="text", canonical_unit=None, missing=blanks, below_lod=0,
                   invalid=0, converted_units=0, out_of_range=0, issues=0)
        if h == value:
            targets = {canonical({**plan, **v}) or None
                       for v in specs.values() if isinstance(v, dict)}
            rec.update(type="numeric", canonical_unit=next(iter(targets)) if len(targets) == 1 else None, missing=counts["missing"], below_lod=counts["censored"],
                       invalid=blanks-counts["missing"]-counts["censored"],
                       converted_units=counts["converted"],
                       out_of_range=counts["out_of_range"], issues=len(flags))
        fields[h] = rec
    name = table["name"]
    path = Path(directory) / f"cleaned_{name}.csv"
    write_csv(str(path), headers, [[e["cleaned"][k] for k in headers] for e in kept])
    for prefix, data in (("flags", flags), ("ledger", ledger), ("quarantine", quarantine)):
        with (path.parent / f"{prefix}_{name}.jsonl").open("w", encoding="utf-8") as f:
            for item in data:
                print(json.dumps(item, ensure_ascii=False, default=str), file=f)
    return dict(table=name, source_path=table["path"], headers=headers, cleaned_path=str(path),
                flags_path=str(path.with_name(f"flags_{name}.jsonl")), issue_count=len(flags),
                rows_in=len(ledger), rows_out=len(kept), fields=fields, unit_mappings=mappings,
                key_columns=keys, duplicate_groups=exact, near_duplicate_groups=near,
                dropped_exact_duplicates=len(exact), dropped_near_duplicates=len(near),
                conflict_rows=sum(e["disposition"] == "conflict" for e in kept),
                conflict_groups=len(conflicts), quarantined_rows=len(quarantine), states=dict(counts))
